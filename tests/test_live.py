"""Janela ao vivo do Lab Hub (core/routers/live.py): interromper, concorrência e validade das permissões."""
import sys
import time

import pytest

from core import node_ssh
from core.routers import live


class _Halt(BaseException):
    pass


SLEEPER = [sys.executable, "-c", "import time, sys; print('oi', flush=True); time.sleep(30)"]


def test_stream_poll_kills_a_silent_command():
    calls = []

    def on_line(line):
        calls.append(line)
    stop_at = time.monotonic() + 1.0

    def poll():
        if time.monotonic() > stop_at:
            raise _Halt()
    on_line.poll = poll
    started = time.monotonic()
    with pytest.raises(_Halt):
        node_ssh.stream(SLEEPER, 60, on_line)
    assert time.monotonic() - started < 10            # não esperou os 30 s do comando


def test_stream_interrupt_raised_by_output_kills_the_command():
    def on_line(line):
        raise _Halt()
    started = time.monotonic()
    with pytest.raises(_Halt):
        node_ssh.stream(SLEEPER, 60, on_line)
    assert time.monotonic() - started < 10


def test_stream_display_errors_never_break_the_command():
    def on_line(line):
        raise ValueError("tela")
    r = node_ssh.stream([sys.executable, "-c", "print('a'); print('b')"], 30, on_line)
    assert r["status"] == "done" and "a" in r["stdout"]


def _conversation(client):
    return client.post("/chat/conversations", json={"title": "ao vivo"}).json()["id"]


def test_live_claim_is_exclusive_and_history_reloads(client):
    cid = _conversation(client)
    live.LIVES.clear()
    lv = live._live(cid)
    assert lv.claim() and not lv.claim()              # o segundo pedido simultâneo é recusado
    lv.running = False
    from core import models
    from core.database import SessionLocal
    with SessionLocal() as db:
        db.add(models.ChatMessage(conversation_id=cid, role="user", content="veio do painel", sources=[]))
        db.commit()
    lv.load_history()
    assert lv.session.history[-1]["content"] == "veio do painel"


def test_live_cancel_check_raises_stop(client):
    live.LIVES.clear()
    lv = live._live(_conversation(client))
    lv.session.cancel_check()                          # parado: não faz nada
    lv.cancel()
    with pytest.raises(live.Stop):
        lv.session.cancel_check()


def test_live_permissions_expire_after_idle(client, monkeypatch):
    cid = _conversation(client)
    live.LIVES.clear()
    assert client.post(f"/chat/live/{cid}/permissions", json={"level": "all"}).json()["all_unlocked"] is True
    lv = live.LIVES[cid]
    lv.last_used -= live.PERMISSION_IDLE_S + 1
    state = client.get(f"/chat/live/{cid}/state").json()
    assert state["all_unlocked"] is False and state["changes_unlocked"] is False


def test_live_registry_evicts_idle_sessions(client, monkeypatch):
    monkeypatch.setattr(live, "MAX_LIVES", 2)
    live.LIVES.clear()
    ids = [_conversation(client) for _ in range(3)]
    for i in ids:
        live._live(i)
    assert len(live.LIVES) == 2 and ids[0] not in live.LIVES
