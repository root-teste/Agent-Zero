"""SSRF/DNS rebinding e validação de alvos das sondas de rede."""
import ipaddress
import socket

import pytest

from core.integrations import net_client
from core.lab import net_probe


def test_request_resolves_dns_once_and_pins_the_validated_ip(monkeypatch):
    calls = []

    def fake_getaddrinfo(host, port, *args, **kwargs):
        calls.append((host, port))
        if len(calls) > 1:
            raise AssertionError("o host não pode ser resolvido duas vezes (DNS rebinding)")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.20.0.109", port))]

    class Raw:
        def read(self, amount, decode_content=True):
            return b"ok"

    class Response:
        status_code = 200
        headers = {"Content-Type": "text/plain"}
        encoding = "utf-8"
        raw = Raw()

    seen = {}

    def fake_request(session, method, url, **kwargs):
        seen["adapters"] = dict(session.adapters)
        seen["url"] = url
        return Response()

    monkeypatch.setattr(net_client.socket, "getaddrinfo", fake_getaddrinfo)
    monkeypatch.setattr(net_client.requests.Session, "request", fake_request)
    result = net_client.request("GET", "http://grafana.local:8080/x")
    assert result["body"] == "ok" and calls == [("grafana.local", 8080)]
    adapter = seen["adapters"]["http://"]
    assert adapter.poolmanager.pool_classes_by_scheme["http"].ConnectionCls._pinned_ip == "10.20.0.109"
    assert seen["url"] == "http://grafana.local:8080/x"


def test_pinned_connection_uses_the_ip_and_keeps_the_original_host(monkeypatch):
    adapter = net_client._pinned_adapter("10.20.0.109")
    connection_class = adapter.poolmanager.pool_classes_by_scheme["http"].ConnectionCls
    routed = {}

    class FakeSocket:
        def __init__(self, family, kind):
            routed["family"] = family

        def settimeout(self, value):
            pass

        def bind(self, address):
            routed["bind"] = address

        def connect(self, address):
            routed["address"] = address

        def setsockopt(self, *args):
            pass

        def close(self):
            pass

    monkeypatch.setattr(net_client.socket, "socket", lambda family, kind: FakeSocket(family, kind))
    connection = connection_class(host="grafana.local", port=8080)
    assert isinstance(connection._new_conn(), FakeSocket)
    assert routed["address"] == ("10.20.0.109", 8080)
    assert connection.host == "grafana.local"


def test_ipv4_mapped_ipv6_is_classified_as_private():
    assert net_client._private_ip(ipaddress.ip_address("::ffff:10.20.0.109"))
    assert not net_client._private_ip(ipaddress.ip_address("::ffff:8.8.8.8"))


def test_net_probe_rejects_invalid_ports_before_connecting(client):
    for port in (0, 65536, "abc", None):
        with pytest.raises(net_probe.ProbeBlocked):
            net_probe.tls("10.20.0.109", port)


def test_net_probe_normalizes_ipv4_mapped_addresses(client):
    label, address = net_probe._target("::ffff:10.20.0.109")
    assert label == "::ffff:10.20.0.109" and address == "10.20.0.109"
    with pytest.raises(net_probe.ProbeBlocked):
        net_probe._target("8.8.8.8")
