"""Sessão AO VIVO para a web (janela do Lab Hub): o mesmo motor do `az chat` (session_agent.Session).

- Eventos em tempo real (SSE): ferramenta chamada + argumentos, cada linha de saída dos comandos, resultado,
  negações e progresso — igual à tela da CLI.
- Confirmações INTERATIVAS: quando uma ação pede aprovação, o pedido fica parado esperando a sua decisão
  na janela (sim / não / tudo nesta conversa) e CONTINUA sozinho com o resultado.
- Permissões por janela de chat: /liberar (mudanças) e /liberar tudo valem para ESTA conversa enquanto a API
  roda e voltam a travar após 2 h sem uso; reiniciar a API volta a perguntar tudo (seguro por padrão).
- Interromper mata o comando em andamento (não espera a próxima linha de saída).
A conversa é gravada no próprio Agente Zero (ChatMessage), a mesma vista no painel e na CLI.
"""
from __future__ import annotations

import asyncio
import json
import logging
import queue
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import models
from ..session import session_agent
from ..database import SessionLocal
from ..logging_config import audit
from ..guard.rate_limiter import require_chat_rate, require_general_rate

router = APIRouter(prefix="/chat/live", tags=["chat-live"])
logger = logging.getLogger(__name__)
CONFIRM_TIMEOUT_S = 1800         # o pedido espera a sua decisão por até 30 min (mesmo com a página fechada)
PERMISSION_IDLE_S = 2 * 3600     # /liberar e /liberar tudo voltam a travar após 2 h sem uso da conversa
MAX_LIVES = 32                   # sessões ao vivo em memória (as paradas mais antigas saem primeiro)
MAX_LOG = 3000                   # eventos guardados do pedido atual (para reconectar a tela)
WEB_NOTE = (
    "JANELA WEB (Lab Hub): o operador acompanha AO VIVO cada ferramenta e cada linha de saída. Para fazer algo, "
    "CHAME a ferramenta (ex.: node.exec com os argumentos exatos): se precisar de aprovação, a PRÓPRIA JANELA "
    "pergunta a ele e a chamada continua sozinha com o resultado. NUNCA escreva que 'registrou uma proposta', que "
    "algo 'aguarda aprovação no painel' ou que há 'cartões' — isso não existe nesta janela; ou você chama a "
    "ferramenta, ou diz claramente que não vai chamar. Windows deste PC: pasta do usuário " + str(Path.home()) + "; "
    "a Área de Trabalho pode estar dentro do OneDrive (confira antes de supor Desktop). Antes de abrir uma pasta, "
    "confirme que o caminho existe (Test-Path ou Get-ChildItem). Para ABRIR uma pasta ou arquivo no Windows use "
    "node.exec com host 'local' e argv ['explorer.exe', '<caminho completo>'] — não use mouse/teclado (tela) "
    "para isso; controle de tela só quando ele pedir explicitamente."
)
# Respostas antigas do modo "cartões" (painel) ensinavam o modelo a só AFIRMAR que propôs uma ação.
_PANEL_STYLE = re.compile(r"proposta no painel|cart(?:ão|ões|ao|oes) abaixo do chat|Aguardando sua aprovação", re.I)
# Resposta que diz ter pedido aprovação/proposto ação sem ter chamado ferramenta nenhuma no pedido.
_CLAIM = re.compile(r"propost[ao].{0,60}(?:painel|aprova)|aguard\w*.{0,40}aprova|cart(?:ão|ões|ao|oes)\b"
                    r"|registrad[ao].{0,60}(?:aprova|propost)", re.I | re.S)
CORRECTION = ("[sistema da janela] Você disse que registrou/propôs uma ação para aprovação, mas não chamou nenhuma "
              "ferramenta — nada foi executado nem ficou pendente. Chame AGORA a ferramenta necessária com os "
              "argumentos exatos (a janela pede a aprovação ao operador, se precisar) e conclua o pedido anterior.")


class Stop(BaseException):
    """Pedido interrompido pelo usuário (BaseException: o laço de ferramentas não pode engolir com except Exception)."""


def _safe(data, limit: int = 20_000):
    """Evento serializável e limitado (resultados grandes não travam a tela)."""
    try:
        text = json.dumps(data, ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001
        text = json.dumps(str(data), ensure_ascii=False)
    if len(text) > limit:
        return {"truncated": True, "preview": text[:limit]}
    return json.loads(text)


class Live:
    def __init__(self, conversation_id: int):
        self.cid = conversation_id
        # Registro do pedido atual: a tela pode cair/recarregar e reconectar sem o pedido parar.
        self.log: list[dict] = []
        self.seq = 0
        self.run_id = 0
        # Condition com lock reentrante: protege log, seq, run_id, pending, turn_confirms,
        # running/stop e last_used. Eventos nunca são publicados fora deste lock.
        self.cond = threading.Condition(threading.RLock())
        self.turn_confirms = 0
        self.pending: dict[str, dict] = {}
        self.stop = False
        self.running = False
        self.last_used = time.monotonic()
        self.session = session_agent.Session(confirm=self._confirm, on_event=self._event,
                                             conversation_id=conversation_id, system_note=WEB_NOTE,
                                             cancel_check=self._check)
        self.load_history()

    def load_history(self) -> None:
        """Continua a conversa existente, relida a cada pedido (inclui o que veio do painel ou da CLI)."""
        with SessionLocal() as db:
            rows = (db.query(models.ChatMessage).filter_by(conversation_id=self.cid)
                    .order_by(models.ChatMessage.id.desc()).limit(30).all())
        def clean(r):
            text = str(r.content)[:4000]
            if r.role == "assistant" and _PANEL_STYLE.search(text):
                return "(resposta antiga do modo cartões: aquela ação NÃO foi executada e NÃO está pendente)"
            return text
        self.session.history = [{"role": r.role, "content": clean(r)}
                                for r in reversed(rows) if r.role in ("user", "assistant")][-12:]

    def claim(self) -> bool:
        """Marca a conversa como rodando, de forma atômica (dois cliques não rodam dois pedidos)."""
        with self.cond:
            if self.running:
                return False
            # Permissões expiram pelo último uso ANTES de o novo pedido atualizar last_used.
            self._expire_permissions()
            self.running, self.stop = True, False
            self.last_used = time.monotonic()
            return True

    def _expire_permissions(self) -> None:
        """Expira /liberar e /liberar tudo após inatividade (chamar com self.cond)."""
        s = self.session
        if (s.changes_unlocked or s.all_unlocked) and time.monotonic() - self.last_used > PERMISSION_IDLE_S:
            s.changes_unlocked = s.all_unlocked = False
            audit.event("live.permissions", resource=f"conv:{self.cid}/expired", actor="system")

    def set_permissions(self, level: str) -> None:
        with self.cond:
            self.last_used = time.monotonic()
            self.session.changes_unlocked = level in ("changes", "all")
            self.session.all_unlocked = level == "all"

    def idle_for_eviction(self) -> bool:
        with self.cond:
            return not self.running and not self.pending

    # -- ponte com o motor ---------------------------------------------------
    def _put_locked(self, item) -> None:
        self.seq += 1
        self.log.append({**item, "seq": self.seq, "run": self.run_id})
        if len(self.log) > MAX_LOG:
            del self.log[: len(self.log) - MAX_LOG]
        self.cond.notify_all()

    def _put(self, item) -> None:
        with self.cond:
            self._put_locked(item)

    def begin_run(self) -> int:
        with self.cond:
            self.run_id += 1
            self.log, self.turn_confirms = [], 0
            self.cond.notify_all()
            return self.run_id

    def finish_run(self) -> None:
        """Encerra o pedido e publica o evento final atomicamente (outro claim não pode intercalar)."""
        with self.cond:
            self._put_locked({"type": "end"})
            self.running = False
            self.last_used = time.monotonic()
            self.cond.notify_all()

    def events_after(self, after: int, timeout: float) -> list[dict]:
        with self.cond:
            if not any(e["seq"] > after for e in self.log) and self.running:
                self.cond.wait(timeout)
            return [e for e in self.log if e["seq"] > after]

    def events_now(self, after: int) -> list[dict]:
        """Instantâneo sem bloquear, para o SSE assíncrono."""
        with self.cond:
            return [e for e in self.log if e["seq"] > after]

    def active_run(self, run: int) -> bool:
        with self.cond:
            return self.running and self.run_id == run

    def current_run(self) -> int:
        with self.cond:
            return self.run_id

    def _check(self) -> None:
        with self.cond:
            stopped = self.stop
        if stopped:
            raise Stop()

    def _event(self, kind: str, data: dict) -> None:
        self._check()
        self._put({"type": "event", "kind": kind, "data": _safe(data)})

    def _confirm(self, request: dict):
        if self._check_stop():
            raise Stop()
        key = uuid.uuid4().hex[:12]
        done = threading.Event()
        entry = {"done": done, "verdict": None, "request": _safe(request, 8000)}
        with self.cond:
            if self.stop:
                raise Stop()
            self.turn_confirms += 1
            self.pending[key] = entry
            self._put_locked({"type": "confirm", "id": key, "request": entry["request"]})
        answered = done.wait(CONFIRM_TIMEOUT_S)
        with self.cond:
            self.pending.pop(key, None)
            verdict = entry["verdict"]
            stopped = self.stop
            timed_out = not answered
        self._put({"type": "decided", "id": key, "verdict": verdict if not timed_out else "timeout"})
        if stopped:
            raise Stop()
        if timed_out:
            self._put({"type": "event", "kind": "progress", "data": {"text": "sem decisão em 30 min: ação não executada"}})
            return False
        audit.event("live.confirm", resource=f"conv:{self.cid}/{request.get('tool')}/{verdict}", actor="user")
        return "session" if verdict == "session" else verdict == "yes"

    def _check_stop(self) -> bool:
        with self.cond:
            return self.stop

    def confirms(self) -> int:
        with self.cond:
            return self.turn_confirms

    def decide(self, key: str, verdict: str) -> bool:
        """Decide uma confirmação pendente uma única vez, de forma atômica."""
        with self.cond:
            item = self.pending.get(key)
            if not item or item["done"].is_set():
                return False
            item["verdict"] = verdict
            item["done"].set()
            self.cond.notify_all()
            return True

    def cancel(self) -> None:
        with self.cond:
            self.stop = True
            for item in list(self.pending.values()):
                if not item["done"].is_set():
                    item["verdict"] = "no"
                    item["done"].set()
            self.cond.notify_all()

    def state(self) -> dict:
        with self.cond:
            if not self.running:
                self._expire_permissions()
            s = self.session
            return {"running": self.running, "seq": self.seq, "run": self.run_id,
                    "changes_unlocked": s.changes_unlocked, "all_unlocked": s.all_unlocked,
                    "osint_unlocked": s.osint_unlocked, "screen_unlocked": bool(getattr(s.controller, "unlocked", False)),
                    "mode": s.mode,
                    "pending": [{"id": k, "request": v["request"]} for k, v in self.pending.items()]}


LIVES: dict[int, Live] = {}
_registry = threading.Lock()


def _live(conversation_id: int) -> Live:
    with SessionLocal() as db:
        if not db.get(models.Conversation, conversation_id):
            raise HTTPException(404, "Conversa não encontrada")
        profile = db.get(models.ConversationProfile, conversation_id)
        if profile and profile.profile == "lab":
            raise HTTPException(422, "O perfil Laboratório não usa o agente com ferramentas.")
    with _registry:
        if conversation_id not in LIVES:
            idle = sorted((v.last_used, k) for k, v in LIVES.items() if v.idle_for_eviction())
            while len(LIVES) >= MAX_LIVES and idle:
                LIVES.pop(idle.pop(0)[1], None)
            LIVES[conversation_id] = Live(conversation_id)
        return LIVES[conversation_id]


class Ask(BaseModel):
    content: str = Field(min_length=1, max_length=6000)


class Decision(BaseModel):
    id: str = Field(min_length=1, max_length=40)
    verdict: Literal["yes", "no", "session"]


class Permissions(BaseModel):
    level: Literal["lock", "changes", "all"]


def _sse(item: dict) -> str:
    return f"data: {json.dumps(item, ensure_ascii=False)}\n\n"


@router.get("/{conversation_id}/state")
def state(request: Request, conversation_id: int):
    require_general_rate(request)
    return _live(conversation_id).state()


@router.post("/{conversation_id}/ask")
def ask(request: Request, conversation_id: int, body: Ask):
    require_chat_rate(request)
    live = _live(conversation_id)
    if not live.claim():
        raise HTTPException(409, "Esta conversa já está rodando um pedido. Aguarde ou interrompa.")
    try:
        live.load_history()
    except Exception:  # noqa: BLE001 — sem o histórico novo, segue com o que já tinha
        logger.warning("live: histórico não recarregado (conv %s)", conversation_id)
    run_id = live.begin_run()

    def work():
        try:
            answer = live.session.ask(body.content)
            # O modelo disse que "propôs/pediu aprovação" sem chamar ferramenta: cobra a chamada uma vez.
            if live.confirms() == 0 and _CLAIM.search(answer or ""):
                live._put({"type": "event", "kind": "progress",
                           "data": {"text": "o modelo disse que pediu aprovação sem chamar a ferramenta — cobrei a chamada"}})
                answer = live.session.ask(CORRECTION)
            live._put({"type": "answer", "content": answer})
        except Stop:
            live._put({"type": "cancelled"})
        except Exception as exc:  # noqa: BLE001
            logger.exception("live: pedido falhou (conv %s)", conversation_id)
            live._put({"type": "error", "error": f"falha na sessão ({type(exc).__name__})"})
        finally:
            live.finish_run()

    threading.Thread(target=work, name=f"live-{conversation_id}", daemon=True).start()
    audit.event("live.ask", resource=f"conv:{conversation_id}", actor="user")
    return _stream(live, after=0, run=run_id, request=request)


def _stream(live: Live, after: int, run: int, request: Request | None = None):
    """Transmite o registro do pedido a partir de `after`. Fechar a página NÃO interrompe o pedido:
    ele segue rodando (e esperando a sua decisão) e a tela reconecta por /stream.

    Gerador assíncrono com polling curto: não prende uma thread do servidor esperando o pedido
    nem bloqueia o event loop (cada evento é enviado assim que aparece no registro)."""
    async def gen():
        yield _sse({"type": "state", **live.state()})
        last = after
        while True:
            items = [e for e in live.events_now(last) if e.get("run") == run]
            if items:
                for item in items:
                    last = item["seq"]
                    if item["type"] == "end":
                        yield _sse({"type": "state", **live.state()})
                        return
                    yield _sse(item)
                continue
            if not live.active_run(run):
                # Uma última leitura evita perder o `end` publicado entre as duas verificações.
                tail = [e for e in live.events_now(last) if e.get("run") == run]
                if tail:
                    for item in tail:
                        last = item["seq"]
                        if item["type"] == "end":
                            yield _sse({"type": "state", **live.state()})
                            return
                        yield _sse(item)
                    continue
                yield _sse({"type": "state", **live.state()})
                return
            if request is not None and await request.is_disconnected():
                return
            await asyncio.sleep(0.2)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@router.get("/{conversation_id}/stream")
def reattach(request: Request, conversation_id: int, after: int = 0):
    """Reconecta a tela ao pedido em andamento (ou ao último), reenviando os eventos desde `after`."""
    require_general_rate(request)
    live = _live(conversation_id)
    return _stream(live, after=max(0, after), run=live.current_run(), request=request)


@router.post("/{conversation_id}/decide")
def decide(request: Request, conversation_id: int, body: Decision):
    require_general_rate(request)
    if not _live(conversation_id).decide(body.id, body.verdict):
        raise HTTPException(404, "Confirmação não encontrada (já decidida ou expirada).")
    return {"ok": True}


@router.post("/{conversation_id}/permissions")
def permissions(request: Request, conversation_id: int, body: Permissions):
    require_general_rate(request)
    live = _live(conversation_id)
    live.set_permissions(body.level)
    audit.event("live.permissions", resource=f"conv:{conversation_id}/{body.level}", actor="user")
    return live.state()


@router.post("/{conversation_id}/cancel")
def cancel(request: Request, conversation_id: int):
    require_general_rate(request)
    live = _live(conversation_id)
    if not live.running:
        raise HTTPException(404, "Nada rodando nesta conversa.")
    live.cancel()
    return {"cancelled": True}
