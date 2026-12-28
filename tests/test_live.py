"""Janela ao vivo do Lab Hub (core/routers/live.py): interromper, concorrência e validade das permissões."""
import sys
import time

import pytest

from core.lab import node_ssh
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


# ---------------------------------------------------------------------------
# Atomicidade das decisões e do ciclo do pedido (P1)
# ---------------------------------------------------------------------------
def test_claim_expires_permissions_before_marking_running(client):
    live.LIVES.clear()
    lv = live._live(_conversation(client))
    lv.set_permissions("all")
    lv.last_used -= live.PERMISSION_IDLE_S + 1
    assert lv.claim() is True
    assert lv.session.all_unlocked is False and lv.session.changes_unlocked is False
    lv.cancel()
    lv.finish_run()


def test_confirmation_is_decided_only_once(client):
    import threading

    live.LIVES.clear()
    lv = live._live(_conversation(client))
    outcome = []
    worker = threading.Thread(target=lambda: outcome.append(
        lv._confirm({"kind": "exec", "tool": "node.exec"})))
    worker.start()
    for _ in range(200):
        if lv.confirms() and lv.pending:
            break
        time.sleep(0.01)
    key = next(iter(lv.pending))
    assert lv.decide(key, "yes") is True
    assert lv.decide(key, "no") is False          # segunda decisão não troca o veredicto
    worker.join(5)
    assert outcome == [True] and not lv.pending


def test_cancel_releases_a_waiting_confirmation(client):
    import threading

    live.LIVES.clear()
    lv = live._live(_conversation(client))
    outcome = []

    def ask():
        try:
            outcome.append(lv._confirm({"kind": "exec", "tool": "node.exec"}))
        except live.Stop:
            outcome.append("stop")

    worker = threading.Thread(target=ask)
    worker.start()
    for _ in range(200):
        if lv.pending:
            break
        time.sleep(0.01)
    lv.cancel()
    worker.join(5)
    assert outcome == ["stop"] and not lv.pending


def test_finish_run_publishes_end_and_clears_running(client):
    live.LIVES.clear()
    lv = live._live(_conversation(client))
    assert lv.claim()
    run = lv.begin_run()
    lv._put({"type": "answer", "content": "pronto"})
    lv.finish_run()
    assert lv.running is False and lv.active_run(run) is False
    events = lv.events_now(0)
    assert events[-1]["type"] == "end" and events[-1]["run"] == run


def test_async_stream_replays_events_and_ends(client):
    import asyncio

    live.LIVES.clear()
    lv = live._live(_conversation(client))
    assert lv.claim()
    run = lv.begin_run()
    lv._put({"type": "answer", "content": "pronto"})
    lv.finish_run()

    async def collect():
        response = live._stream(lv, 0, run)
        return [chunk async for chunk in response.body_iterator]

    text = "".join(asyncio.run(collect()))
    # O `end` interno é convertido no estado final (running=false) enviado à tela.
    assert '"type": "answer"' in text and text.count('"type": "state"') == 2


def test_async_stream_stops_when_client_disconnects(client):
    import asyncio

    live.LIVES.clear()
    lv = live._live(_conversation(client))
    assert lv.claim()
    run = lv.begin_run()                      # pedido continua "rodando"

    class Disconnected:
        async def is_disconnected(self):
            return True

    async def collect():
        response = live._stream(lv, 0, run, request=Disconnected())
        return [chunk async for chunk in response.body_iterator]

    try:
        chunks = asyncio.run(collect())
        assert len(chunks) == 1 and '"type": "state"' in chunks[0]
    finally:
        lv.cancel()
        lv.finish_run()
