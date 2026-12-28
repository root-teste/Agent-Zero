"""Read-only Immich v3 album pilot. Source text is data, never an instruction."""
import hashlib
import json
import uuid
import threading
import time
import requests

from .. import models
from ..guard import private_connections
from ..clock import utc_now


class ImmichUnavailable(Exception):
    pass


_sync_lock = threading.RLock()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def identifier(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        raise ImmichUnavailable("Identificador inválido.") from None


def _request(config, method, path, body=None):
    base = private_connections.private_url(config["url"], config.get("allow_http", False))
    if path not in {"/api/albums", "/api/search/metadata"}:
        raise ImmichUnavailable("Consulta não autorizada.")
    try:
        with requests.Session() as session:
            session.trust_env = False
            with session.request(method, base + path, json=body,
                                 headers={"x-api-key": config["key"]}, timeout=(3, 15),
                                 allow_redirects=False, stream=True) as response:
                if response.status_code != 200:
                    raise ImmichUnavailable("Immich indisponível ou sem permissão de leitura.")
                chunks, size = [], 0
                for chunk in response.iter_content(65536):
                    size += len(chunk)
                    if size > 4 * 1024 * 1024:
                        raise ImmichUnavailable("Resposta acima do limite do piloto.")
                    chunks.append(chunk)
                return json.loads(b"".join(chunks))
    except (requests.RequestException, ValueError, KeyError):
        raise ImmichUnavailable("Consulta ao Immich indisponível.") from None


def albums():
    config = private_connections.load("immich")
    data = _request(config, "GET", "/api/albums")
    if not isinstance(data, list) or len(data) > 2000:
        raise ImmichUnavailable("Lista de álbuns inválida ou acima do limite.")
    try:
        return [{"id": identifier(item["id"]), "name": str(item["albumName"])[:200],
                 "count": int(item.get("assetCount", 0))} for item in data]
    except (KeyError, TypeError, ValueError):
        raise ImmichUnavailable("Resposta de álbuns inválida.") from None


def approve_scope(db, album_id):
    album_id = identifier(album_id)
    config = private_connections.load("immich")
    album = next((a for a in albums() if a["id"] == album_id), None)
    if not album:
        raise ImmichUnavailable("Álbum indisponível para esta conexão.")
    existing = db.query(models.IntegrationScope).filter_by(
        connection_id=config["connection_id"], album_id=album_id, active=1).first()
    if existing:
        return existing
    scope = models.IntegrationScope(id=str(uuid.uuid4()), connection_id=config["connection_id"],
                                    album_id=album_id, title=album["name"], active=1)
    db.add(scope)
    db.commit()
    return scope


def _scope(db, scope_id):
    config = private_connections.load("immich")
    scope = db.get(models.IntegrationScope, identifier(scope_id))
    if not scope or not scope.active or scope.connection_id != config["connection_id"]:
        raise ImmichUnavailable("Selecione e autorize o álbum novamente.")
    return config, scope


def _search(config, scope, asset_id=None):
    body = {"albumIds": [scope.album_id], "size": 50, "page": 1,
            "withExif": True, "withPeople": False, "withDeleted": False,
            "order": "desc"}
    if asset_id:
        body["id"] = identifier(asset_id)
    data = _request(config, "POST", "/api/search/metadata", body)
    try:
        assets = data["assets"]
        items = assets["items"]
        total = int(assets["total"])
        if not isinstance(items, list) or len(items) > 50 or total < len(items):
            raise ValueError()
        # A truncated page MUST NOT be interpreted as removal.
        complete = not assets.get("nextPage") and total == len(items)
        return items, complete
    except (KeyError, TypeError, ValueError):
        raise ImmichUnavailable("Resposta de metadados inválida.") from None


def _minimal(item):
    try:
        exif = item.get("exifInfo") or {}
        return {"asset_id": identifier(item["id"]),
                "type": str(item.get("type", "unknown"))[:20],
                "filename": str(item.get("originalFileName", ""))[:240],
                "updated_at": str(item.get("updatedAt", ""))[:40],
                "captured_at": str(exif.get("dateTimeOriginal") or "")[:40],
                "timezone": str(exif.get("timeZone") or "")[:60],
                "city": str(exif.get("city") or "")[:120],
                "country": str(exif.get("country") or "")[:120]}
    except (KeyError, AttributeError, TypeError):
        raise ImmichUnavailable("Metadados inválidos.") from None


def sync(db, scope_id):
    with _sync_lock:
        return _sync(db, scope_id)


def _sync(db, scope_id):
    deadline = time.monotonic() + 35
    config, scope = _scope(db, scope_id)
    items, complete = _search(config, scope)
    # Validate all remote data before touching persistent evidence.
    minimal = [_minimal(item) for item in items]
    by_id = {item["asset_id"]: item for item in minimal}
    if len(by_id) != len(minimal):
        raise ImmichUnavailable("Resposta contém identificadores duplicados.")
    existing = db.query(models.SourceEvidence).filter_by(scope_id=scope.id).all()
    # Pilot has a fixed maximum of 50 distinct assets. Refresh known items individually
    # when they leave the first page; never grow an unbounded account mirror.
    for row in existing:
        if row.asset_id not in by_id and not complete:
            if time.monotonic() > deadline:
                raise ImmichUnavailable("Sincronização excedeu o tempo do piloto; nenhuma remoção foi aplicada.")
            found, verified_complete = _search(config, scope, row.asset_id)
            if not verified_complete or len(found) > 1:
                raise ImmichUnavailable("Não foi possível confirmar a origem de um item.")
            if found:
                item = _minimal(found[0])
                if item["asset_id"] != row.asset_id:
                    raise ImmichUnavailable("Origem inconsistente.")
                by_id[row.asset_id] = item
    known = {row.asset_id: row for row in existing}
    added = changed = removed = 0
    for row in existing:
        if row.asset_id not in by_id and row.active:
            row.active = 0
            row.observed_at = utc_now()
            removed += 1
    for asset_id, payload in by_id.items():
        row = known.get(asset_id)
        if row is None:
            if len(known) >= 50:
                continue
            row = models.SourceEvidence(id=digest([scope.id, asset_id]), scope_id=scope.id,
                                        asset_id=asset_id, payload=payload, digest=digest(payload), active=1)
            db.add(row)
            known[asset_id] = row
            added += 1
        else:
            changed += int(row.digest != digest(payload) or not row.active)
            row.payload, row.digest, row.active = payload, digest(payload), 1
        row.observed_at = utc_now()
    db.commit()
    return {"status": "ok", "added": added, "changed": changed, "removed_from_scope": removed,
            "complete_album_snapshot": complete, "pilot_limit": 50,
            "notes_deleted": 0, "items": evidence(db, scope.id)}


def evidence(db, scope_id):
    _scope(db, scope_id)
    return [{"id": row.id, "metadata": row.payload, "digest": row.digest,
             "active": bool(row.active), "observed_at": row.observed_at.isoformat()}
            for row in db.query(models.SourceEvidence).filter_by(scope_id=scope_id).all()]


def verify_evidence(db, refs, refresh=False):
    scopes = set()
    for ref in refs:
        row = db.get(models.SourceEvidence, ref["id"])
        if not row:
            raise ImmichUnavailable("Origem indisponível; revise a proposta.")
        config, scope = _scope(db, row.scope_id)
        if refresh and scope.id not in scopes:
            sync(db, scope.id)
            scopes.add(scope.id)
    for ref in refs:
        row = db.get(models.SourceEvidence, ref["id"])
        db.refresh(row)
        if not row.active or row.digest != ref["digest"]:
            raise ImmichUnavailable("A origem mudou ou saiu do álbum; revise a proposta.")
