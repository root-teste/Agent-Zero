"""Regras do estudo de notas do segundo cérebro (usadas por file_tools.learn).

- A fonte de cada item é sempre o caminho relativo à raiz do vault (SECOND_BRAIN_ROOT), com '/'.
- Uma nota já estudada com o mesmo conteúdo (hash) não é estudada de novo.
- Notas datadas (data no nome ou "date:"/"data:" no frontmatter) geram itens com "Em AAAA-MM-DD:" no texto,
  para que uma pendência de um dia não vire um fato permanente.
- Tags são normalizadas: minúsculas, sem acento, sem tags que são só hash/UUID.
- E-mails e IDs (UUID, IDs do Notion, link_...) são trocados por marcadores antes de gravar.
- O texto vai para o modelo em pedaços que acabam no fim de uma linha e dizem em que secção estão, com as
  caixas "[ ]"/"[x]" e o texto riscado por extenso. Passo de plano por fazer nunca vira fato consumado.
- Pastas configuráveis: BRAIN_STUDY_EXCLUDE (não estuda) e BRAIN_STUDY_DEMOTE (estuda com
  importância mínima). Valores: trechos de caminho separados por vírgula.
"""
from __future__ import annotations

import hashlib
import os
import re
import unicodedata
from pathlib import Path

from sqlalchemy import text

from ..config import settings

DEFAULT_DEMOTE = "HiDock-Notes,Social/Pessoas,Gemini-Antigo"
DEMOTED_IMPORTANCE = 1

_DATE_RE = re.compile(r"(20\d{2})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])")
_FM_DATE_RE = re.compile(r"^(?:date|data)\s*:\s*[\"']?(20\d{2}-\d{2}-\d{2})", re.I | re.M)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
_HEX32_RE = re.compile(r"\b[0-9a-f]{32}\b", re.I)
_LINK_RE = re.compile(r"\blink_[0-9a-f]{16,}\b", re.I)
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*$")
_PLAN_HEADING_RE = re.compile(r"^\W*(?:\d+[.)]\s*)?(?:plano|roteiro|passos|próxim|por fazer|a fazer|pendent|pendência|"
                              r"falta|fase\s+\w+\b|etapa\s+\w+\b|to-?do)", re.I)
_DONE_RE = re.compile(r"\b(?:feit[oa]s?|concluíd[oa]s?|aplicad[oa]s?|terminad[oa]s?|resolvid[oa]s?)\b|✅|✔", re.I)
_HASH_TAG_RE = re.compile(r"^[0-9a-f-]{8,}$")


def vault_root() -> Path | None:
    raw = settings.SECOND_BRAIN_ROOT or os.getenv("SECOND_BRAIN_ROOT")
    if not raw:
        return None
    path = Path(raw.strip().strip('"')).expanduser()
    return path.resolve() if path.exists() else None


def vault_path(f: Path) -> str | None:
    """Caminho relativo à raiz do vault ('/'), ou None se o arquivo não está no vault."""
    root = vault_root()
    if root is None:
        return None
    try:
        return f.resolve().relative_to(root).as_posix()
    except ValueError:
        return None


def content_sha(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8", "replace")).hexdigest()


def note_date(rel: str, body: str) -> str | None:
    """Data da nota: a do nome do arquivo ou, se não houver, a do frontmatter."""
    m = _DATE_RE.search(Path(rel).stem)
    if m:
        return m.group(0)
    if body.startswith("---"):
        end = body.find("\n---", 3)
        m = _FM_DATE_RE.search(body[: end if end > 0 else 2000])
        if m:
            return m.group(1)
    return None


def dated(text_: str, date: str | None) -> str:
    if not date or text_.startswith(f"Em {date}"):
        return text_
    return f"Em {date}: {text_}"


def normalize_tag(tag) -> str | None:
    if not isinstance(tag, (str, int)):
        return None
    t = unicodedata.normalize("NFKD", str(tag)).encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")[:30]
    if len(t) < 2 or _HASH_TAG_RE.match(t):
        return None
    return t


def normalize_tags(tags) -> list[str]:
    out: list[str] = []
    for tag in tags or []:
        t = normalize_tag(tag)
        if t and t not in out:
            out.append(t)
    return out


def scrub(text_: str) -> str:
    """Troca e-mails e IDs de conexão/workspace por marcadores (não são fatos úteis)."""
    text_ = _EMAIL_RE.sub("[e-mail]", text_)
    text_ = _UUID_RE.sub("[id]", text_)
    text_ = _LINK_RE.sub("[id]", text_)
    return _HEX32_RE.sub("[id]", text_)


def _spell_out(line: str) -> str:
    """Escreve por extenso o que a formatação diz e o modelo costuma ignorar."""
    line = re.sub(r"^(\s*[-*+]\s*)\[ \]", r"\1POR FAZER:", line)
    line = re.sub(r"^(\s*[-*+]\s*)\[[xX]\]", r"\1FEITO:", line)
    return re.sub(r"~~(.+?)~~", r"[RISCADO, já não vale: \1]", line)


def chunks(body: str, size: int) -> list[str]:
    """Pedaços até `size` caracteres; cada um começa pelos títulos da secção onde o anterior parou."""
    out, current, path = [], "", []
    for raw in body.splitlines():
        line = _spell_out(raw)
        for start in range(0, max(1, len(line)), size):
            piece = line[start:start + size]
            if current and len(current) + len(piece) + 1 > size:
                out.append(current)
                current = "Secção: " + " > ".join(t for _, t in path) + "\n" if path else ""
            current += piece + "\n"
        heading = _HEADING_RE.match(raw)
        if heading:
            level = len(heading.group(1))
            path = [p for p in path if p[0] < level] + [(level, heading.group(2)[:120])]
    if current.strip():
        out.append(current)
    return out or [""]


def pending_steps(body: str) -> list[str]:
    """Passos por fazer: caixas vazias e listas dentro de secções de plano, sem sinal de conclusão."""
    out, path = [], []
    for line in body.splitlines():
        heading = _HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            path = [p for p in path if p[0] < level] + [(level, heading.group(2))]
            continue
        todo = re.match(r"\s*[-*+]\s*\[ \]", line)
        step = re.match(r"\s*(?:[-*+]|\d+[.)])\s+(?!\[[xX]\])", line)
        planned = any(_PLAN_HEADING_RE.match(t) for _, t in path) and not any(_DONE_RE.search(t) for _, t in path)
        if todo or (step and planned and not _DONE_RE.search(line)):
            out.append(line.strip())
    return out


def _patterns(var: str, default: str) -> list[str]:
    raw = os.getenv(var, default)
    return [p.strip().strip("/").lower() for p in raw.split(",") if p.strip().strip("/")]


def _matches(rel: str, patterns: list[str]) -> bool:
    path = "/" + rel.lower().strip("/") + "/"
    return any(f"/{p}/" in path for p in patterns)


def excluded(rel: str) -> bool:
    return _matches(rel, _patterns("BRAIN_STUDY_EXCLUDE", ""))


def demoted(rel: str) -> bool:
    return _matches(rel, _patterns("BRAIN_STUDY_DEMOTE", DEFAULT_DEMOTE))


def already_studied(db, rel: str, sha: str) -> bool:
    """Já há itens desta nota com o mesmo conteúdo (ou de um estudo antigo, sem hash gravado)."""
    row = db.execute(text(
        "SELECT 1 FROM knowledge_items k, json_each(k.source_refs) j "
        "WHERE json_extract(j.value, '$.file') = :f "
        "AND (json_extract(j.value, '$.sha') = :h OR json_extract(j.value, '$.sha') IS NULL) LIMIT 1"),
        {"f": rel, "h": sha}).first()
    return row is not None
