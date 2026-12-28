import json
from unittest.mock import patch

import pytest

from core.lab import service_monitors as monitors
from core.guard import private_connections
from core.toolbox import tools
from core.recon import wazuh_api


@pytest.fixture
def store(monkeypatch):
    content = {}
    def load(name):
        if name not in content:
            raise private_connections.ConnectionUnavailable()
        return content[name]
    monkeypatch.setattr(private_connections, "load", load)
    monkeypatch.setattr(private_connections, "save", lambda name, value: content.update({name: value}) or {"configured": True})
    monkeypatch.setattr(private_connections, "configured", lambda name: name in content)
    return content


def configure(client, **kwargs):
    return client.post("/integrations/service-monitors", json={"service": "grafana", "origin": "https://10.20.50.2:3000", "consent": True, **kwargs})


def test_configuration_never_contacts_network_and_enables_only_selected_service(client, store):
    with patch("requests.Session", side_effect=AssertionError("No network on configuration")):
        assert configure(client).status_code == 200
        data = client.get("/integrations/service-monitors").json()
    assert data["grafana"]["configured"] is True and data["n8n"]["configured"] is False
    assert "192.168" not in json.dumps(data)
    catalog = {row["id"]: row for row in client.get("/tools").json()}
    assert catalog["homelab.grafana"]["available"] and not catalog["automation.n8n"]["available"]
    assert "sem estatísticas" in catalog["homelab.grafana"]["title"]
    assert client.post("/integrations/service-monitors/revoke", json={"service": "grafana", "consent": True}).status_code == 200
    assert not tools.metadata("homelab.grafana")["available"]


@pytest.mark.parametrize("origin", ["https://example.com", "https://8.8.8.8", "https://10.20.0.1/private", "https://user:secret@10.20.0.1", "https://10.20.0.1?token=x", "http://10.20.0.1", "file:///private"])
def test_invalid_origins_fail_before_transport(client, store, origin):
    with patch("requests.Session", side_effect=AssertionError("No network")):
        assert configure(client, origin=origin).status_code == 503
    assert not monitors.status()["grafana"]["configured"]


def test_explicit_http_consent_and_authentication(client, store):
    assert configure(client, origin="http://10.20.50.2", allow_http=True).status_code == 200
    assert configure(client, consent="true").status_code == 422
    assert configure(client, consent=1).status_code == 422
    assert configure(client, allow_http="false").status_code == 422
    assert configure(client, secret="must-not-accept").status_code == 422
    client.headers.clear()
    assert client.get("/integrations/service-monitors").status_code == 401
    assert configure(client).status_code == 401


@pytest.mark.parametrize("http_code,state", [(200, "reachable"), (302, "redirect_not_followed"), (401, "authentication_required"), (503, "http_error")])
def test_monitor_never_reads_body_or_sends_credentials(client, store, monkeypatch, http_code, state):
    configure(client)
    recorded = []
    class Response:
        status_code = http_code
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def json(self): pytest.fail("No body read")
        def iter_content(self, *args): pytest.fail("No body read")
    class Session:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def get(self, url, **kwargs):
            assert self.trust_env is False
            recorded.append((url, kwargs))
            return Response()
    monkeypatch.setattr(monitors.requests, "Session", Session)
    result = client.post("/tools/homelab.grafana/run", json={}).json()["result"]
    assert result["state"] == state and result["statistics_available"] is False and result["health_confirmed"] is False
    assert result["credentials_sent"] is False and result["response_body_read"] is False
    assert "192.168" not in json.dumps(result)
    assert recorded[0][1]["verify"] is True and recorded[0][1]["allow_redirects"] is False
    assert recorded[0][1]["stream"] is True and "auth" not in recorded[0][1]
    assert set(recorded[0][1]["headers"]) == {"Accept"}


def test_tls_failure_never_downgrades_to_http_or_insecure_tls(client, store, monkeypatch):
    configure(client)
    class Session:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def get(self, url, **kwargs):
            assert kwargs["verify"] is True
            raise monitors.requests.exceptions.SSLError("PRIVATE_TLS_DETAIL")
    monkeypatch.setattr(monitors.requests, "Session", Session)
    result = client.post("/tools/homelab.grafana/run", json={})
    assert result.json()["result"]["state"] == "tls_untrusted_or_invalid"
    assert "PRIVATE_TLS_DETAIL" not in result.text


def test_corrupt_vault_cannot_be_overwritten(client, store):
    store["service_monitors"] = {"profiles": {"grafana": {"secret": "PRIVATE_MARKER"}}}
    assert configure(client).status_code == 503
    assert store["service_monitors"]["profiles"]["grafana"] == {"secret": "PRIVATE_MARKER"}


def test_private_key_cannot_be_used_as_ca(client, store, tmp_path):
    path = tmp_path / "key.pem"
    path.write_text("-----BEGIN PRIVATE KEY-----\nPRIVATE_MARKER\n")
    response = configure(client, ca_file=str(path))
    assert response.status_code == 503 and "PRIVATE_MARKER" not in response.text


def test_overview_is_configuration_only(client, store):
    configure(client)
    with patch("requests.Session", side_effect=AssertionError("No fanout")):
        result = client.post("/tools/homelab.overview/run", json={}).json()["result"]
    assert result["configured_count"] == 1 and result["live_queries_executed"] is False
    assert result["health_confirmed"] is False and "192.168" not in json.dumps(result)


def test_wazuh_tls_error_is_not_misreported_as_bad_credentials(monkeypatch):
    monkeypatch.setattr(wazuh_api, "_verify", lambda: True)
    monkeypatch.setattr(wazuh_api, "_base", lambda: "https://10.20.50.2")
    monkeypatch.setattr(wazuh_api, "_token", {"value": None, "at": 0.0})
    class Session:
        def post(self, *a, **kw):
            raise wazuh_api.requests.exceptions.SSLError("PRIVATE_MARKER")
    with pytest.raises(wazuh_api.WazuhApiUnavailable, match="Certificado TLS") as error:
        wazuh_api._authenticate(Session())
    assert "PRIVATE_MARKER" not in str(error.value)


def test_certificate_metadata_accepts_utf8_pem_comments_but_not_private_keys(monkeypatch, tmp_path):
    from core.toolbox import reviewed_tools
    from core.config import settings
    path = tmp_path / "ca.pem"
    path.write_text("# Certificado público\n-----BEGIN CERTIFICATE-----\nsynthetic\n", encoding="utf-8")
    monkeypatch.setattr(settings, "WAZUH_API_CA", str(path))
    monkeypatch.setattr(reviewed_tools, "settings", settings)
    import ssl
    monkeypatch.setattr(ssl._ssl, "_test_decode_cert", lambda name: {"notAfter": "Jan  1 00:00:00 2030 GMT"})
    assert reviewed_tools.certificates()["available"] is True
    path.write_text("-----BEGIN PRIVATE KEY-----\nsynthetic\n")
    assert reviewed_tools.certificates()["available"] is False
