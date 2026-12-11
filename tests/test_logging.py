"""Testes para logging estruturado e auditoria."""
import logging
from core.logging_config import setup_logging, audit, RedactingFormatter


def test_setup_logging_configures_root_handler():
    setup_logging()
    root = logging.getLogger()
    assert root.handlers, "Devia haver pelo menos um handler configurado"
    assert root.level == logging.INFO


def test_audit_logger_records_event(caplog):
    with caplog.at_level(logging.INFO, logger="audit"):
        audit.event("test.action", actor="test", resource="item:1", status="ok", detail="unit test")
    assert any("audit_event" in record.message for record in caplog.records)
    assert any("test.action" in record.message for record in caplog.records)


def test_redacting_formatter_masks_sensitive_headers():
    formatter = RedactingFormatter("%(message)s")
    record = logging.LogRecord("test", logging.INFO, "", 0, "x-api-key=abc123", (), None)
    result = formatter.format(record)
    assert "abc123" not in result
    assert "***" in result
