"""screen.shot: o agente tira o print e SALVA o arquivo ele mesmo (sem abrir programa de captura)."""
import os

import pytest

from core.media import desktop
from core.session import session_agent


class _FakeImage:
    width, height = 800, 600

    def save(self, path, format="PNG"):
        with open(path, "wb") as fh:
            fh.write(b"\x89PNG\r\n\x1a\n" + b"0" * 2048)


@pytest.fixture
def _fake_grab(monkeypatch):
    monkeypatch.setattr(desktop, "_grab", lambda monitor=1: (_FakeImage(), {"left": 0, "top": 0}))


def test_screen_shot_is_registered_as_a_change(monkeypatch):
    monkeypatch.setenv("AZ_TOOL_MODE", "json")
    tools = session_agent.build_tools()
    assert "screen.shot" in tools
    import core.guard.command_policy as cp
    assert tools["screen.shot"].risk == cp.CHANGE          # escreve em disco: pede aprovação


def test_screen_shot_is_offered_for_a_print_request():
    s = session_agent.Session(confirm=lambda r: False)
    s.topic = "tira um print e salva na pasta downloads"
    assert "screen.shot" in [t.name for t in s.visible_tools()]


def test_save_shot_defaults_to_downloads(_fake_grab, tmp_path, monkeypatch):
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(tmp_path))
    (tmp_path / "Downloads").mkdir()
    out = desktop.save_shot("", 1)
    assert out["ok"] and out["path"].endswith(".png")
    assert os.path.dirname(out["path"]) == str((tmp_path / "Downloads").resolve())
    assert os.path.exists(out["path"])


def test_save_shot_accepts_a_named_png(_fake_grab, tmp_path, monkeypatch):
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(tmp_path))
    (tmp_path / "Downloads").mkdir()
    out = desktop.save_shot(str(tmp_path / "Downloads" / "lab.png"), 1)
    assert out["path"].endswith("lab.png") and os.path.exists(out["path"])


def test_save_shot_refuses_path_outside_allowed(_fake_grab, tmp_path, monkeypatch):
    monkeypatch.setattr(os.path, "expanduser", lambda p: str(tmp_path))
    (tmp_path / "Downloads").mkdir()
    with pytest.raises(desktop.DesktopUnavailable):
        desktop.save_shot(str(tmp_path / "fora" / "x.png"), 1)
