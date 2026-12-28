"""Offline public contract preview. No Paperclip transport or private-source access."""
from uuid import NAMESPACE_URL, uuid5

from ..session.delegation import verify_packet


def preview(item):
    if not verify_packet(item.packet, item.packet_digest):
        raise ValueError("Pacote inválido")
    # O identificador local nunca entra no envelope partilhável.
    key = str(uuid5(NAMESPACE_URL, f"agent-zero:public:{item.id}:{item.packet_digest}"))
    return {
        "connected": False, "sent": False, "preview_only": True,
        "envelope": {
            "contract_version": 1, "task_key": key,
            "packet_digest": item.packet_digest, "packet": item.packet,
            "role": "public_specialist", "execution_authority": "none",
            "review_required": True,
        },
    }
