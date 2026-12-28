"""Escopo de rede, memória de observações, ações ativas com confirmação e Shodan (sem rede real)."""
import pytest

from core import database, migrations
from core.session import observations
from core.recon import osint_shodan, pentest_tools
from core.guard import scope
from core.toolbox import tools
from core.config import settings


@pytest.fixture
def lab_scope(monkeypatch):
    monkeypatch.setattr(settings, "SCAN_ALLOWED_NETWORKS", "10.20.0.0/24,127.0.0.1/32")
    migrations.initialize_schema(database.engine)


@pytest.mark.parametrize("target", ["8.8.8.8", "10.0.0.1", "192.168.2.1", "192.168.0.0/16", "0.0.0.0/0"])
def test_targets_outside_scope_are_refused(lab_scope, target):
    with pytest.raises(scope.ScopeDenied):
        scope.validate_target(target)


@pytest.mark.parametrize("target", ["-oX /tmp/x", "--script=vuln", "10.20.0.1;rm", "", "a" * 300])
def test_option_like_or_malformed_targets_are_refused(lab_scope, target):
    with pytest.raises(scope.ScopeDenied):
        scope.validate_target(target)


def test_in_scope_address_and_network_are_accepted(lab_scope):
    assert scope.validate_target("10.20.0.103") == ["10.20.0.103"]
    hosts = scope.validate_target("10.20.0.0/24")
    assert len(hosts) == 254 and "10.20.0.1" in hosts


def test_network_larger_than_limit_is_refused(lab_scope, monkeypatch):
    monkeypatch.setattr(settings, "SCAN_ALLOWED_NETWORKS", "10.0.0.0/8")
    with pytest.raises(scope.ScopeDenied):
        scope.validate_target("10.0.0.0/16")


def test_hostname_resolving_outside_scope_is_refused(lab_scope, monkeypatch):
    import ipaddress
    monkeypatch.setattr(scope, "_resolve", lambda name: [ipaddress.ip_address("8.8.8.8")])
    with pytest.raises(scope.ScopeDenied):
        scope.validate_target("servico.exemplo.org")


def test_empty_allowlist_refuses_everything(monkeypatch):
    monkeypatch.setattr(settings, "SCAN_ALLOWED_NETWORKS", "")
    with pytest.raises(scope.ScopeDenied):
        scope.validate_target("10.20.0.1")


def test_memory_reuses_fresh_result_and_reruns_when_forced(lab_scope):
    calls = []

    def producer():
        calls.append(1)
        return {"n": len(calls)}

    key = "test.memory:unico"
    first = observations.fresh_or_run(key, 600, producer)
    second = observations.fresh_or_run(key, 600, producer)
    assert first["from_memory"] is False and second["from_memory"] is True
    assert len(calls) == 1
    third = observations.fresh_or_run(key, 600, producer, force=True)
    assert third["from_memory"] is False and len(calls) == 2


def test_memory_expires_after_ttl(lab_scope):
    calls = []
    key = "test.memory:expira"
    observations.fresh_or_run(key, 0, lambda: calls.append(1) or {"ok": True})
    observations.fresh_or_run(key, 0, lambda: calls.append(1) or {"ok": True})
    assert len(calls) == 2


def test_port_check_only_probes_in_scope_and_reports_state(lab_scope, monkeypatch):
    probed = []

    class FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_connect(address, timeout=2):
        probed.append(address)
        if address[1] == 22:
            return FakeConn()
        raise OSError("fechada")

    monkeypatch.setattr(pentest_tools.socket, "create_connection", fake_connect)
    result = pentest_tools.pentest_port_check("127.0.0.1", [22, 80], force=True)
    assert result["available"] is True
    assert result["open"] == 1
    assert {item["port"]: item["state"] for item in result["checks"]} == {22: "open", 80: "closed_or_filtered"}
    assert probed == [("127.0.0.1", 22), ("127.0.0.1", 80)]


def test_port_check_refuses_out_of_scope_without_probing(lab_scope, monkeypatch):
    monkeypatch.setattr(pentest_tools.socket, "create_connection",
                        lambda *a, **k: pytest.fail("não deve sondar alvo fora do escopo"))
    result = pentest_tools.pentest_port_check("8.8.8.8", [22])
    assert result["available"] is False


def test_port_check_limits_addresses_and_ports(lab_scope):
    assert pentest_tools.pentest_port_check("10.20.0.0/24", [22])["available"] is False
    assert pentest_tools.pentest_port_check("127.0.0.1", list(range(1, 40)))["available"] is False
    assert pentest_tools.pentest_port_check("127.0.0.1", [0])["available"] is False


def test_active_route_requires_explicit_confirmation(client, lab_scope):
    response = client.post("/security/port-check", json={"target": "127.0.0.1", "ports": [22]})
    assert response.status_code == 422
    response = client.post("/security/port-check", json={"target": "127.0.0.1", "ports": [22], "confirm": False})
    assert response.status_code == 422


def test_active_route_refuses_out_of_scope_target(client, lab_scope):
    response = client.post("/security/port-check", json={"target": "8.8.8.8", "ports": [22], "confirm": True})
    assert response.status_code == 422
    assert "8.8.8.8" not in response.text or "escopo" in response.text


def test_model_cannot_reach_active_or_external_tools(lab_scope):
    reads = set(tools.AGENT_READ_TOOLS)
    for tool_id in ("pentest.scan", "pentest.port_check", "pentest.report", "osint.shodan", "comm.notifications"):
        assert tool_id not in reads
    assert "pentest.exploit_check" not in tools.available_registry()


def test_generic_run_keeps_active_tool_unavailable(lab_scope):
    outcome = tools.run("pentest.port_check", {})
    assert outcome["result"]["available"] is False
    assert outcome["read_only"] is False


def test_shodan_without_key_is_unavailable(monkeypatch, lab_scope):
    monkeypatch.setattr(settings, "SHODAN_API_KEY", "")
    result = osint_shodan.lookup("127.0.0.1")
    assert result["available"] is False and "SHODAN_API_KEY" in result["error"]


def test_shodan_out_of_scope_is_refused_before_network(monkeypatch, lab_scope):
    monkeypatch.setattr(settings, "SHODAN_API_KEY", "chave-sintetica")
    monkeypatch.setattr(osint_shodan.requests, "get", lambda *a, **k: pytest.fail("sem rede para fora do escopo"))
    result = osint_shodan.lookup("8.8.8.8")
    assert result["available"] is False


def test_shodan_result_is_sanitised_and_key_never_returned(monkeypatch, lab_scope):
    monkeypatch.setattr(settings, "SHODAN_API_KEY", "chave-sintetica-123")

    class Reply:
        status_code = 200

        def json(self):
            return {"ports": [443, 22], "org": "Org Sintetica", "hostnames": ["h.exemplo"],
                    "vulns": ["CVE-0000-0001"], "last_update": "2026-11-01", "extra": "ignorar"}

    seen = {}

    def fake_get(url, params=None, **kwargs):
        seen["url"] = url
        return Reply()

    monkeypatch.setattr(osint_shodan.requests, "get", fake_get)
    result = osint_shodan.lookup("127.0.0.1", force=True)
    assert result["available"] is True
    assert result["ports"] == [22, 443]
    assert "extra" not in result
    assert "chave-sintetica-123" not in str(result)
    assert "chave-sintetica-123" not in seen["url"]
