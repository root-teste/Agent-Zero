"""Leitura de arquivos e pastas para a sessão local (só leitura, só raízes permitidas).

Raízes: AGENT_FILE_ROOTS (separadas por ';') ou, por padrão, a pasta "Projetos Code" e o
segundo cérebro. Arquivos com cara de segredo nunca são lidos; o texto sai redigido.
`learn()` transforma arquivos em memória de longo prazo usando o modelo local.
"""
from __future__ import annotations

import fnmatch
import os
from pathlib import Path, PureWindowsPath

from ..brain import brain_study, decisions, knowledge
from ..guard import command_policy
from ..llm import local_model
from ..config import settings

LEARN_CHUNK = 5_000
LEARN_MAX_CHUNKS = 4            # até 20 mil caracteres por arquivo
MAX_READ_CHARS = 12_000
MAX_FILE_BYTES = 400_000
MAX_LIST = 200
MAX_LEARN_FILES = 8
TEXT_EXT = {".md", ".txt", ".yml", ".yaml", ".json", ".toml", ".ini", ".conf", ".cfg", ".py", ".ps1",
            ".sh", ".csv", ".log", ".xml", ".html", ".service", ".sql", ""}
LEARN_EXT = {".md", ".txt", ".yml", ".yaml"}
DENY_NAMES = ("*secret*", ".env*", "*.env", "*.key", "*.pem", "*.pfx", "*.p12", "*.kdbx", "id_rsa*",
              "id_ed25519*", "*credential*", "*credencia*", "*senha*", "*password*", "*token*", "*.sqlite",
              "*.db", "*.lock")
DENY_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".ssh", ".gnupg", "secrets"}


class FileBlocked(ValueError):
    pass


def roots() -> list[Path]:
    raw = os.getenv("AGENT_FILE_ROOTS", "")
    if raw.strip():
        cand = [Path(p.strip()) for p in raw.split(";") if p.strip()]
    else:
        cand = [Path(__file__).resolve().parents[4]]            # .../Projetos Code
        if settings.SECOND_BRAIN_ROOT:
            cand.append(Path(settings.SECOND_BRAIN_ROOT))
    from ..runtime_paths import data_directory
    cand.append(data_directory() / "inbox")                     # onde o sentinela espera arquivos
    return [p.resolve() for p in cand if p.exists()]


def _denied(path: Path) -> bool:
    name = path.name.lower()
    return any(fnmatch.fnmatch(name, pat) for pat in DENY_NAMES) or \
        any(part.lower() in DENY_DIRS for part in path.parts)


def foreign_path(text: str) -> bool:
    """Caminho no formato do Windows (C:\\..., \\\\servidor) num sistema que não é Windows."""
    return os.name != "nt" and (bool(PureWindowsPath(text).drive) or "\\" in text)


def _resolve(raw: str) -> Path:
    text = (raw or "").strip().strip('"').strip("'")
    if not text or "\x00" in text:
        raise FileBlocked("Caminho vazio ou inválido.")
    if foreign_path(text):
        raise FileBlocked("Caminho no formato do Windows; neste sistema use caminhos como /home/...")
    allowed = roots()
    p = Path(text)
    candidates = [p] if p.is_absolute() else [r / p for r in allowed]
    for c in candidates:
        try:
            real = c.resolve()
        except OSError:
            continue
        if real.exists() and any(real == r or r in real.parents for r in allowed):
            if _denied(real):
                raise FileBlocked("Arquivo/pasta com cara de segredo: não leio.")
            return real
    raise FileBlocked("Caminho fora das pastas permitidas ou inexistente. Pastas permitidas: "
                      + "; ".join(str(r) for r in allowed))


def list_dir(path: str) -> dict:
    d = _resolve(path)
    if d.is_file():
        return {"path": str(d), "file": True, "size": d.stat().st_size}
    entries, skipped = [], 0
    for child in sorted(d.iterdir(), key=lambda c: (c.is_file(), c.name.lower())):
        if _denied(child):
            skipped += 1
            continue
        entry = {"name": child.name + ("/" if child.is_dir() else "")}
        if child.is_file():
            entry["size"] = child.stat().st_size
        entries.append(entry)
        if len(entries) >= MAX_LIST:
            break
    return {"path": str(d), "entries": entries, "hidden_sensitive": skipped}


def _text(f: Path) -> str:
    if f.suffix.lower() not in TEXT_EXT:
        raise FileBlocked("Só leio arquivos de texto (md, txt, yml, json, conf, py, sh, log...).")
    if f.stat().st_size > MAX_FILE_BYTES:
        raise FileBlocked("Arquivo grande demais (> 400 KB).")
    return f.read_text(encoding="utf-8", errors="replace")


def read(path: str, offset: int = 0) -> dict:
    f = _resolve(path)
    if f.is_dir():
        return list_dir(path)
    body = _text(f)
    part = body[offset:offset + MAX_READ_CHARS]
    return {"path": str(f), "chars_total": len(body), "offset": offset,
            "more": offset + MAX_READ_CHARS < len(body),
            "text": command_policy.redact(part, MAX_READ_CHARS)}


def _learnable(d: Path) -> list[Path]:
    if d.is_file():
        return [d]
    out = []
    for f in d.rglob("*"):
        if f.is_file() and not _denied(f) and f.suffix.lower() in LEARN_EXT \
                and 200 <= f.stat().st_size <= MAX_FILE_BYTES:
            out.append(f)
    # documentação primeiro: menos profundo, .md antes, ordem alfabética
    return sorted(out, key=lambda f: (len(f.relative_to(d).parts), f.suffix.lower() != ".md", f.name.lower()))


def learn(db, path: str, skip: int = 0, progress=None) -> dict:
    """Lê até MAX_LEARN_FILES arquivos (a partir de `skip`) e guarda fatos/procedimentos na memória."""
    base = _resolve(path)
    files = _learnable(base)
    batch = files[skip:skip + MAX_LEARN_FILES]
    saved = dup = raw_chars = kept_chars = 0
    done, skipped = [], []
    say = progress or (lambda text: None)
    say(f"{len(files)} arquivos na pasta; lendo {len(batch)} agora (do {skip + 1} ao {skip + len(batch)})")
    for index, f in enumerate(batch, 1):
        # No segundo cérebro a fonte é sempre o caminho a partir da raiz do vault, seja qual
        # for a subpasta pedida; assim a mesma nota não é estudada duas vezes sob nomes diferentes.
        in_vault = brain_study.vault_path(f)
        try:
            where = in_vault or (f.relative_to(base).as_posix() if base.is_dir() else f.name)
        except ValueError:
            where = f.name
        if in_vault and brain_study.excluded(in_vault):
            skipped.append({"file": where, "reason": "excluída do estudo"})
            continue
        try:
            body = _text(f)
        except (FileBlocked, OSError):
            continue
        sha = brain_study.content_sha(body) if in_vault else None
        if in_vault and brain_study.already_studied(db, where, sha):
            skipped.append({"file": where, "reason": "já estudada"})
            say(f"[{index}/{len(batch)}] {where}: já estudada, pulando")
            continue
        date = brain_study.note_date(where, body) if in_vault else None
        low = bool(in_vault) and brain_study.demoted(in_vault)
        source = {"file": where}
        if sha:
            source["sha"] = sha
        if date:
            source["date"] = date
        raw_chars += len(body)
        # Pedaços pequenos: o modelo local estoura o limite de geração com textos longos.
        chunks = brain_study.chunks(body, LEARN_CHUNK)
        parts = min(len(chunks), LEARN_MAX_CHUNKS)
        say(f"[{index}/{len(batch)}] lendo {where} ({len(body) // 1000 or 1} mil caracteres, {parts} parte(s))")
        # Transcrições e outras pastas rebaixadas têm muitos "decidimos" que não são decisões do operador.
        decided = decisions.find(where, body) if in_vault and not low else []
        steps = brain_study.pending_steps(body)
        items, failed = [], 0
        for chunk in chunks[:LEARN_MAX_CHUNKS]:
            try:
                data = knowledge._extract(f"Arquivo: {f.name}\n\n{chunk}")
                items.extend(data.get("items", []))
            except local_model.ModelUnavailable:
                failed += 1
        n = 0
        for item in items[:knowledge.MAX_ITEMS_PER_COMPACT * 2]:
            raw_tags = [t for t in (item.get("tags") or []) if isinstance(t, str)][:5] + [f.stem[:30]]
            body_text = str(item.get("text", ""))
            importance = item.get("importance", 3)
            if any(decisions.restates(body_text, d.body) for d in decided):
                continue      # a decisão entra abaixo, inteira e com data
            if item.get("status") == "planned" or any(decisions.restates(body_text, s) for s in steps):
                body_text = knowledge.as_planned(body_text)
            if in_vault:
                raw_tags = brain_study.normalize_tags(raw_tags)
                body_text = brain_study.dated(brain_study.scrub(body_text), date)
                if low:
                    importance = brain_study.DEMOTED_IMPORTANCE
            r = knowledge.remember(db, body_text, item.get("kind", "fact"), raw_tags, importance,
                                   source=dict(source))
            if r.get("saved"):
                saved += 1
                n += 1
                kept_chars += r["chars"]
            elif r.get("reason") == "já estava guardado":
                dup += 1
        # Depois dos itens do modelo, para também marcar os que descrevem uma decisão antiga.
        outcome = decisions.learn(db, where, decided, source, brain_study.normalize_tags([f.stem[:30]]), say)
        saved += outcome["saved"]
        n += outcome["saved"]
        say(f"[{index}/{len(batch)}] {where}: {n} itens guardados"
            + (f", {failed} parte(s) falharam" if failed else ""))
        entry = {"file": where, "items": n}
        if failed:
            entry["chunks_failed"] = failed
        if decided:
            entry["decisions"] = len(decided)
            entry["superseded"] = len(outcome["superseded"])
        if outcome["unchecked"]:
            entry["decisions_unchecked"] = outcome["unchecked"]
        if len(chunks) > LEARN_MAX_CHUNKS:
            entry["truncated"] = True
        done.append(entry)
    remaining = max(0, len(files) - skip - len(batch))
    return {"path": str(base), "files_total": len(files), "files_read": done, "items_saved": saved,
            "duplicates": dup, "skipped": skipped, "raw_chars": raw_chars, "kept_chars": kept_chars,
            "compression": round(raw_chars / kept_chars, 1) if kept_chars else None,
            "remaining_files": remaining,
            "next": f"Chame memory.learn de novo com skip={skip + len(batch)}." if remaining else None}


MAX_MATCHES = 40
MAX_SEARCH_FILES = 3000


def search(path: str, text: str) -> dict:
    """Procura um texto (sem diferenciar maiúsculas) nos arquivos de texto de uma pasta permitida."""
    needle = (text or "").strip().lower()
    if len(needle) < 3:
        raise FileBlocked("Texto de busca curto demais (mínimo 3 caracteres).")
    base = _resolve(path)
    files = [base] if base.is_file() else base.rglob("*")
    matches, scanned = [], 0
    for f in files:
        if len(matches) >= MAX_MATCHES or scanned >= MAX_SEARCH_FILES:
            break
        try:
            if not f.is_file() or _denied(f) or f.suffix.lower() not in TEXT_EXT \
                    or f.stat().st_size > MAX_FILE_BYTES:
                continue
            scanned += 1
            for number, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if needle in line.lower():
                    where = str(f.relative_to(base)) if base.is_dir() else f.name
                    matches.append({"file": where, "line": number,
                                    "text": command_policy.redact(line.strip(), 220)})
                    if len(matches) >= MAX_MATCHES:
                        break
        except OSError:
            continue
    return {"path": str(base), "query": text, "files_scanned": scanned, "matches": matches,
            "truncated": len(matches) >= MAX_MATCHES}
