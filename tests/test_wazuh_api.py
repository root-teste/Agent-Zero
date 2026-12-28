"""Cliente Wazuh (API de leitura): só GET, TLS exigido, mapeamento de agentes e sem vazamento de credenciais."""
import pytest

from core.recon import wazuh, wazuh_api
from core.config import settings


class FakeResponse:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


class RecordingSession:
    methods = []

    def __init__(self):
        self.trust_env = True

    def post(self, url, **kwargs):
        RecordingSession.methods.append(("POST", url))
        return FakeResponse(200, {"data": {"token": "tok-sintetico"}})

    def get(self, url, **kwargs):
        RecordingSession.methods.append(("GET", url))
        if url.endswith("/agents/summary/status"):
            return FakeResponse(200, {"data": {"active": 2, "disconnected": 1, "never_connected": 0, "pending": 0}})
        if url.endswith("/agents"):
            return FakeResponse(200, {"data": {"affected_items": [
                {"id": "000", "name": "manager", "status": "active"},
                {"id": "001", "name": "host-a", "status": "active", "lastKeepAlive": "2026-11-01T00:00:00Z"},
                {"id": "002", "name": "host-b", "status": "disconnected"}]}})
        if url.endswith("/manager/status"):
            running = {name: "running" for name in wazuh_api.CORE_COMPONENTS}
            return FakeResponse(200, {"data": {"affected_items": [running]}})
        if url.endswith("/manager/info"):
            return FakeResponse(200, {"data": {"affected_items": [{"version": "v4.14.7"}]}})
        return FakeResponse(404, {})

    def close(self):
        pass


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(settings, "WAZUH_ENABLED", True)
    monkeypatch.setattr(settings, "WAZUH_API_URL", "https://10.20.0.109:55000")
    monkeypatch.setattr(settings, "WAZUH_API_USER", "leitor-sintetico")
    monkeypatch.setattr(settings, "WAZUH_API_PASSWORD", "nao-real")
    monkeypatch.setattr(settings, "WAZUH_API_CA", "C:/certs/ca-sintetica.pem")
    monkeypatch.setattr(wazuh_api, "_session", lambda: RecordingSession())
    wazuh_api._token.update(value=None, at=0.0)
    RecordingSession.methods = []
    return monkeypatch


def test_snapshot_maps_agents_and_core_components(configured):
    data = wazuh.snapshot()
    assert data["agent_counts"]["active"] == 2
    assert [a["name"] for a in data["agents"]] == ["host-a", "host-b"]
    assert data["manager"]["core_running"] is True
    assert data["manager"]["version"] == "v4.14.7"
    assert data["external_delegation"] is False


def test_only_read_requests_are_made(configured):
    wazuh.snapshot()
    methods = {method for method, _ in RecordingSession.methods}
    assert methods == {"GET", "POST"}
    assert all(method == "GET" for method, url in RecordingSession.methods if "authenticate" not in url)


def test_tls_without_ca_is_refused_before_any_request(monkeypatch):
    monkeypatch.setattr(settings, "WAZUH_API_URL", "https://10.20.0.109:55000")
    monkeypatch.setattr(settings, "WAZUH_API_USER", "u")
    monkeypatch.setattr(settings, "WAZUH_API_PASSWORD", "p")
    monkeypatch.setattr(settings, "WAZUH_API_CA", "")
    monkeypatch.setattr(settings, "WAZUH_API_INSECURE_TLS", False)
    monkeypatch.setattr(wazuh_api, "_session", lambda: pytest.fail("não deve abrir ligação"))
    wazuh_api._token.update(value=None, at=0.0)
    with pytest.raises(wazuh_api.WazuhApiUnavailable):
        wazuh_api.snapshot()


def test_plain_http_url_is_refused(monkeypatch):
    monkeypatch.setattr(settings, "WAZUH_API_URL", "http://10.20.0.109:55000")
    monkeypatch.setattr(settings, "WAZUH_API_USER", "u")
    monkeypatch.setattr(settings, "WAZUH_API_PASSWORD", "p")
    monkeypatch.setattr(settings, "WAZUH_API_CA", "C:/certs/ca.pem")
    with pytest.raises(wazuh_api.WazuhApiUnavailable):
        wazuh_api.snapshot()


def test_config_endpoint_exposes_no_credentials(client, configured):
    body = client.get("/wazuh/config").json()
    text = str(body)
    assert "nao-real" not in text and "leitor-sintetico" not in text and "tok-sintetico" not in text
    assert body["api_configured"] is True


def test_status_endpoint_is_generic_when_unavailable(client, monkeypatch):
    monkeypatch.setattr(settings, "WAZUH_API_URL", "")
    monkeypatch.setattr(settings, "WAZUH_ENABLED", False)
    response = client.get("/wazuh/status")
    assert response.status_code == 503
    assert "C:" not in response.text
