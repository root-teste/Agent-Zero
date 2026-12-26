import json
import stat

import pytest

from agent import daemon


@pytest.fixture
def isolated_home(tmp_path, monkeypatch):
    home = tmp_path / "az-node"
    monkeypatch.setattr(daemon, "HOME", home)
    monkeypatch.setattr(daemon, "CONFIG", home / "config.json")
    monkeypatch.setattr(daemon, "POLICY", home / "policy.json")
    monkeypatch.setattr(daemon, "LOG", home / "az-node.log")
    return home


def test_default_policy_blocks_destructive_and_dangerous_programs(isolated_home):
    policy = daemon.load_policy()
    assert policy["allow_destructive"] is False
    for program in ("rm", "dd", "mkfs", "shutdown", "reboot", "systemctl", "chmod", "chown"):
        assert program in policy["deny_programs"]

    destructive = daemon.execute({"argv": ["rm", "-rf", "/tmp/x"], "risk": "destructive"}, policy)
    assert destructive["status"] == "failed"
    assert "bloqueado" in destructive["stderr"]

    mkfs = daemon.execute({"argv": ["mkfs.ext4", "/dev/sdb1"], "risk": "read"}, policy)
    assert mkfs["status"] == "failed"


def test_invalid_or_custom_policy_keeps_default_denies(isolated_home, monkeypatch):
    isolated_home.mkdir(parents=True, exist_ok=True)
    daemon.POLICY.write_text("{invalido", encoding="utf-8")
    policy = daemon.load_policy()
    assert policy["allow_destructive"] is False
    assert "rm" in policy["deny_programs"]

    daemon.POLICY.write_text(json.dumps({
        "allow_destructive": True,
        "deny_programs": ["curl"],
        "max_timeout": 30,
    }), encoding="utf-8")
    policy = daemon.load_policy()
    assert policy["allow_destructive"] is True
    assert "curl" in policy["deny_programs"]
    assert "rm" in policy["deny_programs"]
    assert policy["max_timeout"] == 30


def test_redacts_sensitive_arguments_before_logging():
    redacted = daemon._redact_argv([
        "curl", "--token", "segredo-1", "--api-key=segredo-2",
        "-H", "Authorization: Bearer segredo-3", "arquivo.txt",
    ])
    joined = " ".join(redacted)
    assert "segredo-1" not in joined
    assert "segredo-2" not in joined
    assert "segredo-3" not in joined
    assert "arquivo.txt" in joined
    assert redacted[2] == "***"


def test_log_and_private_config_use_restricted_permissions(isolated_home):
    daemon.log("teste")
    mode = stat.S_IMODE(daemon.LOG.stat().st_mode)
    assert mode == 0o600
    assert stat.S_IMODE(isolated_home.stat().st_mode) == 0o700

    daemon._write_private(daemon.CONFIG, {"hub": "https://exemplo", "token": "x"})
    assert stat.S_IMODE(daemon.CONFIG.stat().st_mode) == 0o600


def test_hub_requires_https_except_loopback():
    with pytest.raises(ValueError):
        daemon._validate_hub_url("http://10.20.0.104:8078")
    assert daemon._validate_hub_url("https://hub.exemplo:8078") == "https://hub.exemplo:8078"
    assert daemon._validate_hub_url("http://127.0.0.1:8078") == "http://127.0.0.1:8078"
    assert daemon._validate_hub_url("http://localhost:8078") == "http://localhost:8078"


def test_redirects_are_not_followed_with_credentials():
    assert daemon._NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://outro") is None


def test_install_refuses_root_and_never_writes_system_unit(monkeypatch, tmp_path):
    monkeypatch.setattr(daemon.os, "name", "posix")
    monkeypatch.setattr(daemon.os, "geteuid", lambda: 0, raising=False)
    with pytest.raises(SystemExit):
        daemon.cmd_install(None)
