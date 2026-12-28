"""Testes da memória de rede (WS-B) e dos guardrails do MCP (WS-A)."""
import json

import pytest

from core.lab import network_memory as nm


FIXTURE = {
    "version": 2,
    "updated": "2026-11-08",
    "rede": {"cidr": "10.20.0.0/24", "gateway": "10.20.0.1 (Huawei)"},
    "ativos": [
        {"id": "vm-sv1", "nome": "VM102", "categoria": "compute", "so": "Debian",
         "ip": "10.20.0.109", "estado": "verificado_ssh",
         "servicos": ["Vaultwarden:8082", "Nextcloud 34:8080", "9Router 0.5.112 (127.0.0.1:20128)"]},
        {"id": "srv-proxmox", "nome": "Proxmox", "categoria": "compute",
         "so": "Proxmox VE 9.2.24", "ip": "10.20.0.103", "estado": "verificado_ssh"},
        {"id": "vm-parrot", "nome": "ParrotOS", "categoria": "compute", "so": "ParrotOS",
         "ip": None, "estado": "parada"},
        {"id": "mob-xiaomi", "nome": "Xiaomi", "categoria": "mobile_edge", "so": "Android 14",
         "ip": "10.20.0.189", "ssh_porta": 8022, "tailscale_ip": "100.64.10.12", "estado": "laboratorio"},
    ],
}


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    brain = tmp_path / "brain"
    (brain / "90-Config").mkdir(parents=True)
    (brain / "90-Config" / "ativos.json").write_text(
        json.dumps(FIXTURE, ensure_ascii=False), encoding="utf-8"
    )
    monkeypatch.setattr(nm.settings, "SECOND_BRAIN_ROOT", str(brain))
    monkeypatch.setenv("AGENT_ZERO_DATA_DIR", str(tmp_path / "data"))
    nm.seed_from_inventory(force=True)
    return brain


def test_seed_counts_and_meta(seeded):
    inv = nm.inventory()
    assert inv["available"] is True
    assert inv["count"] == 4
    assert inv["cidr"] == "10.20.0.0/24"


def test_seed_idempotent(seeded):
    second = nm.seed_from_inventory()
    assert second["seeded"] is False  # hash inalterado


def test_route_by_ip_has_service_urls(seeded):
    r = nm.route("10.20.0.109")
    assert r["found"] is True
    hints = " ".join(r["access_hints"])
    # porta correta vem DEPOIS dos dois-pontos (8080), não a versão (34)
    assert "http://10.20.0.109:8080" in hints
    assert "http://10.20.0.109:34" not in hints
    assert "http://10.20.0.109:8082" in hints
    assert "http://10.20.0.109:20128" in hints  # não a versão 112


def test_route_by_partial_name(seeded):
    r = nm.route("proxmox")
    assert r["found"] is True
    assert "https://10.20.0.103:8006" in " ".join(r["access_hints"])


def test_route_parada_flags_state(seeded):
    r = nm.route("parrot")
    assert any("parada" in h.lower() for h in r["access_hints"])


def test_route_android_uses_ssh_port_and_tailscale(seeded):
    r = nm.route("xiaomi")
    hints = " ".join(r["access_hints"])
    assert "8022" in hints
    assert "100.64.10.12" in hints


def test_route_not_found(seeded):
    r = nm.route("inexistente-xyz")
    assert r["available"] is True and r["found"] is False


def test_render_skill_has_hosts(seeded):
    body = nm.render_access_skill()
    assert "# Acesso ao home-lab" in body
    assert "## VM102" in body
    assert "http://10.20.0.109:8082" in body  # serviço vira dica de acesso no corpo


def test_parse_service_prefers_port_after_colon():
    assert nm._parse_service("Nextcloud 34:8080")["ports"] == ["8080"]
    assert nm._parse_service("Vaultwarden:8082")["ports"] == ["8082"]
    assert nm._parse_service("9Router 0.5.112 (127.0.0.1:20128)")["ports"] == ["20128"]
    assert nm._parse_service("Nginx Proxy Manager:80/81/443")["ports"] == ["80", "81", "443"]
    # número solto (versão/modelo) não vira porta:
    assert nm._parse_service("Faster-Whisper (RTX 3060) para HiDock")["ports"] == []
    assert nm._parse_service("Wazuh 4.14.7 (dashboard 8443)")["ports"] == []


@pytest.mark.parametrize("target,ok", [
    ("10.20.0.0/24", True), ("10.20.0.109", True), ("10.0.0.5", True),
    ("172.16.0.1", True), ("8.8.8.8", False), ("1.1.1.0/24", False),
    ("example.com", False), ("", False),
])
def test_private_target_guard(target, ok):
    from core import mcp_server
    assert mcp_server._is_private_target(target) is ok
