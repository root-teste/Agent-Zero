"""Medições locais sem prompts, respostas, hashes de conteúdo ou mensagens de erro."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from time import perf_counter
from threading import Lock
from sqlalchemy import select
from .. import models
from ..database import SessionLocal

_scope = ContextVar("inference_scope", default=(None, None))
_active = ContextVar("inference_measurement", default=None)
_failure_lock = Lock()
_persistence_failures = 0


def transport_started():
    active = _active.get()
    if active is not None:
        active["transport_attempts"] += 1


@contextmanager
def scope(objective_id=None, conversation_id=None):
    token = _scope.set((objective_id, conversation_id))
    try:
        yield
    finally:
        _scope.reset(token)


def observe(data):
    active = _active.get()
    if active is None or not isinstance(data, dict):
        return
    for source, target in (("prompt_eval_count", "prompt_tokens"), ("eval_count", "output_tokens"),
                           ("prompt_eval_duration", "prompt_eval_ns"), ("eval_duration", "eval_ns")):
        value = data.get(source)
        if type(value) is int and 0 <= value <= 10**15:
            active[target] = value
    if data.get("done_reason") == "length":
        active["outcome"] = "length"


@contextmanager
def measurement(model, streamed, bound_scope=None, activate=True):
    from ..config import settings
    model = model or settings.OLLAMA_MODEL
    # Identidade configurada, nunca o nome devolvido pelo servidor ou texto arbitrário.
    model = model if model in (settings.OLLAMA_MODEL, settings.OLLAMA_LAB_MODEL) else "unrecognized"
    objective_id, conversation_id = _scope.get() if bound_scope is None else bound_scope
    values = {"objective_id": objective_id, "conversation_id": conversation_id, "model": model[:120],
              "streamed": streamed, "outcome": "done", "transport_attempts": 0}
    token = _active.set(values) if activate else None
    started = perf_counter()
    try:
        yield values
    except BaseException as error:
        if values["outcome"] != "length":
            values["outcome"] = {"GenerationCancelled": "cancelled", "GeneratorExit": "cancelled",
                                 "GenerationBudgetExceeded": "budget"}.get(type(error).__name__, "failed")
        raise
    finally:
        if token is not None:
            _active.reset(token)
        values["wall_ms"] = max(0, int((perf_counter() - started) * 1000))
        try:
            with SessionLocal() as db:
                db.add(models.InferenceMeasurement(**values))
                db.commit()
        except Exception:
            # Telemetria não autoriza refazer inferência nem expõe erros privados.
            global _persistence_failures
            with _failure_lock:
                _persistence_failures += 1


def measured(function):
    @wraps(function)
    def wrapper(messages, model=None, *args, **kwargs):
        with measurement(model, False):
            return function(messages, model, *args, **kwargs)
    return wrapper


def measured_stream(function):
    @wraps(function)
    def wrapper(messages, model=None, *args, **kwargs):
        bound_scope = _scope.get()
        def stream():
            # StreamingResponse pode pedir cada fragmento noutro contexto de thread.
            # Nenhum token ContextVar atravessa um yield.
            with measurement(model, True, bound_scope, activate=False) as values:
                generator = function(messages, model, *args, **kwargs)
                try:
                    while True:
                        token = _active.set(values)
                        try:
                            item = next(generator)
                        except StopIteration:
                            return
                        finally:
                            _active.reset(token)
                        yield item
                finally:
                    generator.close()
        return stream()
    return wrapper


def summary(db, objective_id=None, conversation_id=None):
    query = select(models.InferenceMeasurement).order_by(models.InferenceMeasurement.id.desc()).limit(500)
    if objective_id is not None:
        query = query.where(models.InferenceMeasurement.objective_id == objective_id)
    if conversation_id is not None:
        query = query.where(models.InferenceMeasurement.conversation_id == conversation_id)
    rows = list(db.execute(query).scalars())
    totals = {}
    for key in ("prompt_tokens", "output_tokens", "prompt_eval_ns", "eval_ns"):
        known = [getattr(row, key) for row in rows if getattr(row, key) is not None]
        totals[key] = sum(known) if known else None
        totals[key + "_samples"] = len(known)
    return {"classification": "private", "external_delegation": False, "calls": len(rows),
            "transport_attempts": sum(row.transport_attempts for row in rows),
            "persistence_failures_since_start": _persistence_failures,
            "window": "latest_500_calls", "wall_ms": sum(row.wall_ms for row in rows),
            "failures": sum(row.outcome != "done" for row in rows), **totals,
            "cache_hit_rate": None, "gpu_energy_measured": False}
