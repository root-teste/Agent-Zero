"""Reviewable local changes, atomic claim and no retries after uncertain execution."""
import threading
import uuid
from datetime import timezone

from .. import models
from ..integrations import immich, calendar_bridge
from ..brain import canonical_notes
from ..guard import private_connections
from ..ops import sqlite_lab
from ..clock import utc_now

_lock = threading.RLock()


class ProposalConflict(Exception):
    pass


def propose(db, kind, payload):
    if kind == "note":
        diff = canonical_notes.preview(payload["path"], payload["content"], payload["expected_sha256"])
        payload = dict(payload, root_digest=immich.digest(str(canonical_notes.brain_notes._root())))
    elif kind == "calendar":
        calendar_bridge.validate_event(payload)
        # Bind proposal to the selected calendar identity, never a later account.
        payload = dict(payload, connection_id=private_connections.load("calendar")["connection_id"])
        diff = None
    elif kind == "sqlite_repair":
        diff = sqlite_lab.preview_repair(payload)
    elif kind == "photo_workflow":
        note, event = payload["note"], payload["event"]
        if not note.get("evidence") or note["evidence"] != event.get("evidence"):
            raise ProposalConflict("Selecione a mesma origem para a memória e o compromisso.")
        diff = canonical_notes.preview(note["path"], note["content"], note["expected_sha256"])
        calendar_bridge.validate_event(event)
        payload = dict(payload, evidence=note["evidence"],
                       root_digest=immich.digest(str(canonical_notes.brain_notes._root())),
                       connection_id=private_connections.load("calendar")["connection_id"])
    else:
        raise ProposalConflict("Tipo de proposta inválido.")
    immich.verify_evidence(db, payload.get("evidence", []))
    payload_digest = immich.digest(payload)
    existing = db.query(models.ChangeProposal).filter(
        models.ChangeProposal.kind == kind, models.ChangeProposal.digest == payload_digest,
        models.ChangeProposal.status.in_(["proposed", "applied", "applied_index_pending"])).first()
    if existing:
        return describe(db, existing, diff)
    row = models.ChangeProposal(id=str(uuid.uuid4()), kind=kind, payload=payload,
                                digest=payload_digest, status="proposed", created_at=utc_now())
    db.add(row)
    db.commit()
    return describe(db, row, diff)


def describe(db, row, diff=None):
    review_required = False
    try:
        immich.verify_evidence(db, row.payload.get("evidence", []))
    except (immich.ImmichUnavailable, private_connections.ConnectionUnavailable):
        review_required = True
    if row.kind in {"note", "photo_workflow"} and row.status == "proposed" and diff is None:
        try:
            note = row.payload if row.kind == "note" else row.payload["note"]
            diff = canonical_notes.preview(note["path"], note["content"], note["expected_sha256"])
        except (canonical_notes.NoteConflict, canonical_notes.brain_notes.BrainUnavailable, OSError):
            review_required = True
    return {"id": row.id, "kind": row.kind, "payload": row.payload, "digest": row.digest,
            "status": row.status, "result": row.result, "review_required": review_required,
            "diff": diff}


def approve(db, proposal_id, expected_digest):
    with _lock:
        row = db.get(models.ChangeProposal, proposal_id)
        if not row or row.digest != expected_digest or immich.digest(row.payload) != row.digest:
            raise ProposalConflict("Proposta inválida ou alterada.")
        if row.status in {"applied", "applied_index_pending"}:
            return describe(db, row)
        if row.status != "proposed":
            raise ProposalConflict("Proposta já decidida; revise o resultado antes de uma nova tentativa.")
        # Re-read the source before approval; stale cached evidence cannot authorize a write.
        immich.verify_evidence(db, row.payload.get("evidence", []), refresh=True)
        if row.kind in {"note", "photo_workflow"} and immich.digest(str(canonical_notes.brain_notes._root())) != row.payload["root_digest"]:
            raise ProposalConflict("A pasta do segundo cérebro mudou. Prepare uma nova proposta.")
        if row.kind in {"calendar", "photo_workflow"} and private_connections.load("calendar")["connection_id"] != row.payload["connection_id"]:
            raise ProposalConflict("A conexão da agenda mudou. Prepare uma nova proposta.")
        claimed = db.query(models.ChangeProposal).filter_by(id=row.id, status="proposed").update(
            {"status": "applying"}, synchronize_session=False)
        db.commit()
        if claimed != 1:
            raise ProposalConflict("Esta proposta já está em execução.")
        try:
            if row.kind == "note":
                result = canonical_notes.write(row.payload)
            elif row.kind == "calendar":
                created = row.created_at.replace(tzinfo=timezone.utc).isoformat()
                result = calendar_bridge.create(row.payload, row.id, created)
            elif row.kind == "sqlite_repair":
                result = sqlite_lab.repair(row.payload)
            else:
                note_result = canonical_notes.write(row.payload["note"])
                try:
                    created = row.created_at.replace(tzinfo=timezone.utc).isoformat()
                    event = dict(row.payload["event"], connection_id=row.payload["connection_id"])
                    calendar_result = calendar_bridge.create(event, row.id, created)
                    result = {"status": note_result["status"], "note": note_result, "calendar": calendar_result}
                except Exception:
                    # Calendar and Markdown cannot share a transaction. Preserve verified
                    # note result, expose the partial outcome, never retry either side.
                    result = {"status": "partial", "note": note_result,
                              "calendar": {"status": "uncertain", "reason": "Confira a agenda antes de preparar outro evento."}}
            status = result["status"]
        except canonical_notes.NoteConflict:
            result, status = {"reason": "Nota alterada ou indisponível; revise a comparação."}, "conflict"
        except Exception:
            result, status = {"reason": "Execução não confirmada. Confira o destino antes de repetir."}, "uncertain"
        db.query(models.ChangeProposal).filter_by(id=row.id, status="applying").update(
            {"status": status, "result": result}, synchronize_session=False)
        db.commit()
        db.refresh(row)
        return describe(db, row)


def reconcile(db):
    db.query(models.ChangeProposal).filter_by(status="applying").update(
        {"status": "uncertain", "result": {"reason": "Execução interrompida; confira o destino."}})
    db.commit()


def memory_review_status(relative, root):
    """Local source invalidation for retrieval; never contacts a remote service."""
    from ..database import SessionLocal
    from sqlalchemy import inspect
    from sqlalchemy import or_, and_
    with SessionLocal() as db:
        if not inspect(db.bind).has_table("change_proposals"):
            return False  # No integration registry in a legacy/uninitialized database.
        rows = db.query(models.ChangeProposal).filter(
            or_(and_(models.ChangeProposal.kind == "note", models.ChangeProposal.payload["path"].as_string() == relative),
                and_(models.ChangeProposal.kind == "photo_workflow", models.ChangeProposal.payload["note"]["path"].as_string() == relative)),
            models.ChangeProposal.status.in_(["applied", "applied_index_pending", "partial", "uncertain"]),
            models.ChangeProposal.payload["root_digest"].as_string() == immich.digest(str(root))
        ).order_by(models.ChangeProposal.created_at.desc()).first()
        if rows:
            return describe(db, rows)["review_required"]
    return False
