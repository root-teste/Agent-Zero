"""Testes para ferramentas expandidas e streaming/cancelamento."""
import pytest
from core.toolbox import tools
from core.llm import local_model
from threading import Event


def test_catalog_has_new_tools():
    catalog = tools.catalog()
    ids = [item["id"] for item in catalog]
    assert "system.snapshot" in ids
    assert "process.status" in ids
    assert "network.status" in ids
    assert "time.status" in ids
    assert "config.status" in ids
    assert "backup.status" in ids


def test_process_status_has_uptime():
    result = tools.process_status()
    assert "uptime_seconds" in result
    assert "pid" in result
    assert result["uptime_seconds"] >= 0


def test_network_status_reports_loopback():
    result = tools.network_status()
    assert "loopback_only" in result
    assert "script_execution_enabled" in result


def test_time_status_has_utc():
    result = tools.time_status()
    assert "utc" in result
    assert "local_timezone" in result


def test_config_status_masks_secrets():
    result = tools.config_status()
    assert "api_key_configured" in result
    assert "script_execution_enabled" in result
    # Não deve devolver a chave real.
    assert "API_KEY" not in str(result) or "***" in str(result)


def test_plan_accepts_up_to_five_tools():
    request = tools.PlanRequest(tools=["system.snapshot", "time.status", "config.status"])
    result = tools.plan(request)
    assert result["status"] == "ready"
    assert len(result["steps"]) == 3


def test_register_and_cancel_generation():
    event = local_model.register_generation(999)
    assert isinstance(event, Event)
    assert not event.is_set()
    cancelled = local_model.cancel_generation(999)
    assert cancelled
    assert event.is_set()


def test_cancel_nonexistent_returns_false():
    cancelled = local_model.cancel_generation(888888)
    assert not cancelled
