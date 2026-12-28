"""Leitura somente de leitura das notas do segundo cérebro.

Regras: nada é escrito, nada sai do núcleo. Caminhos são resolvidos dentro da
raiz configurada; links simbólicos, junctions, pastas de sistema e segredos são
ignorados. A API expõe identificadores estáveis, não caminhos absolutos.
"""
import hashlib
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from ..config import settings

EXCLUDED_DIRS = {".obsidian", ".git", ".trash", "Backups", "node_modules", "__pycache__"}
EXCLUDED_NAME_PARTS = ("secret", "senha", "password", "token", "credential", "chave")
MAX_FILES = 5000
MAX_READ_BYTES = 512 * 1024
MAX_CONTENT_CHARS = 60_000
CACHE_SECONDS = 20
WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
FRONT = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)


class BrainUnavailable(Exception):
    pass


_cache = {"at": 0.0, "root": None, "notes": None, "truncated": False}
YEAR = re.compile(r"^(\d{4})-\d{2}")
ROOT_FOLDER = "(raiz)"


def _root() -> Path:
    if not settings.SECOND_BRAIN_ROOT:
        raise BrainUnavailable("Segundo cérebro não configurado.")
    root = Path(settings.SECOND_BRAIN_ROOT).resolve()
    if not root.is_dir():
        raise BrainUnavailable("Pasta do segundo cérebro indisponível.")
    return root


def _allowed(path: Path, root: Path) -> bool:
    if path.is_symlink():
        return False
    try:
        resolved = path.resolve()
    except OSError:
        return False
    if not resolved.is_relative_to(root):
        return False
    rel_parts = resolved.relative_to(root).parts
    if any(part in EXCLUDED_DIRS for part in rel_parts[:-1]):
        return False
    name = resolved.name.lower()
    return not any(part in name for part in EXCLUDED_NAME_PARTS)


def _frontmatter(text: str) -> dict:
    match = FRONT.match(text)
    if not match:
        return {}
    data = {}
    for line in match.group(1).splitlines():
        if ":" not in line or line.startswith((" ", "-")):
            continue
        key, _, value = line.partition(":")
        data[key.strip().lower()] = value.strip().strip('"').strip("'")
    return data


def _title(text: str, meta: dict, fallback: str) -> str:
    if meta.get("title"):
        return meta["title"][:200]
    heading = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
    return (heading.group(1).strip() if heading else fallback)[:200]


def _tags(meta: dict, text: str) -> list:
    raw = meta.get("tags", "")
    tags = set(re.findall(r"[\w\-/]+", raw.strip("[]"))) if raw else set()
    tags.update(t.lstrip("#") for t in re.findall(r"(?<!\w)#[\w\-/]{2,40}", text))
    return sorted(tags)[:20]


def _scan() -> list:
    now = time.monotonic()
    root = _root()
    if _cache["notes"] is not None and _cache["root"] == root and now - _cache["at"] < CACHE_SECONDS:
        return _cache["notes"]
    notes, raw_texts = [], {}
    truncated = False
    for path in root.rglob("*.md"):
        if not _allowed(path, root):
            continue
        # Conta só notas válidas: a ordem do rglob muda entre NTFS e ext4.
        if len(notes) >= MAX_FILES:
            truncated = True
            break
        try:
            stat = path.stat()
            if stat.st_size > MAX_READ_BYTES:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = path.relative_to(root).as_posix()
        parts = rel.split("/")
        meta = _frontmatter(text)
        note_id = hashlib.sha256(rel.encode()).hexdigest()[:16]
        notes.append({
            "id": note_id,
            "title": _title(text, meta, path.stem),
            "stem": path.stem.lower(),
            "category": parts[0] if len(parts) > 1 else "Raiz",
            "folder": "/".join(parts[1:-1]) if len(parts) > 2 else "",
            "path_rel": rel,
            "type": meta.get("type", "")[:60],
            "sensitivity": meta.get("sensitivity", "")[:60],
            "created": meta.get("created", "")[:20],
            "year": (YEAR.match(meta.get("created", "")) or [None, ""])[1],
            "modified": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
            "words": len(text.split()),
            "tags": _tags(meta, text),
            "classification": "private",
        })
        raw_texts[note_id] = text
    by_stem = {}
    for item in notes:
        by_stem.setdefault(item["stem"], item["id"])
    links = {}
    for item in notes:
        targets = []
        for target in WIKILINK.findall(raw_texts[item["id"]]):
            key = target.strip().split("/")[-1].lower().removesuffix(".md")
            dest = by_stem.get(key)
            if dest and dest != item["id"] and dest not in targets:
                targets.append(dest)
        links[item["id"]] = targets[:50]
    inbound = {}
    for src, dests in links.items():
        for dest in dests:
            inbound[dest] = inbound.get(dest, 0) + 1
    for item in notes:
        item["links_out"] = len(links[item["id"]])
        item["links_in"] = inbound.get(item["id"], 0)
    _cache.update(at=now, root=root, notes=notes, texts=raw_texts, links=links, truncated=truncated)
    return notes


def _in_folder(note: dict, folder: str) -> bool:
    if folder == ROOT_FOLDER:
        return note["folder"] == ""
    return note["folder"] == folder or note["folder"].startswith(folder + "/")


def list_notes(category: str | None = None, query: str | None = None, limit: int = 500,
               folder: str | None = None) -> dict:
    notes = _scan()
    if category:
        notes = [n for n in notes if n["category"] == category]
    if folder:
        notes = [n for n in notes if _in_folder(n, folder)]
    if query:
        needle = query.lower()[:120]
        notes = [n for n in notes if needle in n["title"].lower() or any(needle in t for t in n["tags"])]
    notes = sorted(notes, key=lambda n: n["modified"], reverse=True)
    public = [{k: v for k, v in n.items() if k not in ("stem", "path_rel")} for n in notes[:limit]]
    return {"total": len(notes), "notes": public, "classification": "private", "external_delegation": False}


def read_note(note_id: str) -> dict:
    notes = _scan()
    match = next((n for n in notes if n["id"] == note_id), None)
    if match is None:
        raise KeyError(note_id)
    text = _cache["texts"][note_id]
    body = text[:MAX_CONTENT_CHARS]
    meta = {k: v for k, v in match.items() if k not in ("stem", "path_rel")}
    return {"note": meta, "content": body, "truncated": len(text) > MAX_CONTENT_CHARS,
            "classification": "private", "external_delegation": False}


def stats() -> dict:
    notes = _scan()
    categories = {}
    for note in notes:
        categories[note["category"]] = categories.get(note["category"], 0) + 1
    recent = sorted(notes, key=lambda n: n["modified"], reverse=True)[:8]
    return {
        "truncated": bool(_cache.get("truncated")),
        "scan_limit": MAX_FILES,
        "total_notes": len(notes),
        "total_words": sum(n["words"] for n in notes),
        "total_links": sum(n["links_out"] for n in notes),
        "orphans": sum(1 for n in notes if n["links_in"] == 0 and n["links_out"] == 0),
        "categories": dict(sorted(categories.items(), key=lambda kv: -kv[1])),
        "recent": [{"id": n["id"], "title": n["title"], "category": n["category"], "modified": n["modified"]} for n in recent],
        "classification": "private",
    }


def graph(limit: int = 300) -> dict:
    notes = sorted(_scan(), key=lambda n: n["links_in"] + n["links_out"], reverse=True)[:limit]
    keep = {n["id"] for n in notes}
    edges = [{"source": src, "target": dest}
             for src in keep for dest in _cache["links"].get(src, []) if dest in keep]
    nodes = [{"id": n["id"], "title": n["title"], "category": n["category"], "folder": n["folder"],
              "tags": n["tags"], "words": n["words"], "modified": n["modified"], "type": n["type"],
              "links_in": n["links_in"], "links_out": n["links_out"],
              "degree": n["links_in"] + n["links_out"]} for n in notes]
    return {"nodes": nodes, "edges": edges, "classification": "private", "external_delegation": False}


def organization() -> dict:
    """Árvore área → pasta → ano, só de leitura. Ano vem de `created` no frontmatter
    (data registada na exportação, não data original presumida)."""
    notes = _scan()
    tree = {}
    for note in notes:
        area = tree.setdefault(note["category"], {"total": 0, "folders": {}})
        area["total"] += 1
        folder = area["folders"].setdefault(note["folder"] or ROOT_FOLDER, {"total": 0, "years": {}})
        folder["total"] += 1
        year = note["year"] or "sem data"
        folder["years"][year] = folder["years"].get(year, 0) + 1
    areas = []
    for name, data in sorted(tree.items(), key=lambda kv: -kv[1]["total"]):
        folders = [{"folder": f, "total": v["total"],
                    "years": dict(sorted(v["years"].items(), key=lambda kv: kv[0]))}
                   for f, v in sorted(data["folders"].items(), key=lambda kv: -kv[1]["total"])]
        areas.append({"area": name, "total": data["total"], "folders": folders[:40]})
    return {"areas": areas, "truncated": bool(_cache.get("truncated")), "scan_limit": MAX_FILES,
            "classification": "private", "external_delegation": False}
