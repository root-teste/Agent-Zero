"""Pacotes públicos construídos sem acesso à conversa, memória, arquivos ou ferramentas."""
from enum import Enum
import hashlib
import json

from pydantic import BaseModel, ConfigDict


class Topic(str, Enum):
    QUEUE = "queue_design"
    CONNECTOR = "connector_contract"
    REPORT = "security_report"


class Language(str, Enum):
    PORTUGUESE = "pt"
    ENGLISH = "en"


class PublicTask(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=False)
    topic: Topic
    language: Language = Language.PORTUGUESE


# Textos genéricos revistos no código. Não se aceitam prompts livres, anexos,
# caminhos, IDs de notas/conversas ou rótulos de privacidade enviados pelo cliente.
TEMPLATES = {
    Topic.QUEUE: {
        "title": "Desenhar uma fila de trabalhos fiável",
        "objective": "Propose a generic Python/SQLite job queue with atomic claims, bounded retries and reconciliation after interruption. Use only invented examples.",
        "references": ["https://docs.python.org/3/library/sqlite3.html"],
    },
    Topic.CONNECTOR: {
        "title": "Definir um contrato de conector",
        "objective": "Propose a generic read-only security-service connector contract: schemas, health, permissions, timeouts, compatibility and failure handling. Use only invented examples.",
        "references": ["https://documentation.wazuh.com/current/user-manual/api/rbac/index.html"],
    },
    Topic.REPORT: {
        "title": "Estruturar um relatório de segurança",
        "objective": "Propose a generic evidence-based security report schema for parsing Nmap XML. Distinguish observations, hypotheses and confirmed findings. Do not run tools or contact targets. Use invented examples only.",
        "references": ["https://nmap.org/book/output-formats-xml-output.html"],
    },
}


def build_packet(task: PublicTask) -> dict:
    template = TEMPLATES[task.topic]
    return {
        "contract_version": 1,
        "topic": task.topic.value,
        "language": task.language.value,
        "objective": template["objective"],
        "public_references": list(template["references"]),
        "constraints": ["Public information and invented examples only", "No tools or subdelegation", "Return JSON with answer (text) and limits (list of text)"],
        "budget": {"calls": 1, "max_output_tokens": 1200},
        "classification": "public",
    }


def digest(packet: dict) -> str:
    return hashlib.sha256(json.dumps(packet, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def verify_packet(packet: dict, expected_digest: str) -> bool:
    """Reconstroi a partir do catálogo, sem confiar em classificação ou hash fornecidos."""
    try:
        task = PublicTask.model_validate({"topic": packet["topic"], "language": packet["language"]})
        canonical = build_packet(task)
        return packet == canonical and digest(canonical) == expected_digest
    except (ValueError, KeyError, TypeError):
        return False
