"""Memória de observações: reutiliza um resultado recente e repete a consulta quando já caducou.

Cada tipo de informação tem a sua validade. Dados estáticos duram horas; estado ao vivo, minutos.
Resultados devolvem sempre a data da observação e se vieram da memória.
"""
from datetime import timedelta

from .. import models
from ..clock import utc_now
from ..database import SessionLocal


def fresh_or_run(key: str, ttl_seconds: int, producer, force: bool = False) -> dict:
    db = SessionLocal()
    try:
        row = db.get(models.Observation, key)
        now = utc_now()
        if row is not None and not force and now - row.observed_at < timedelta(seconds=row.ttl_seconds):
            return {"value": row.value, "observed_at": row.observed_at.isoformat(), "from_memory": True}
    finally:
        db.close()
    value = producer()
    db = SessionLocal()
    try:
        row = db.get(models.Observation, key)
        if row is None:
            row = models.Observation(key=key)
            db.add(row)
        row.value = value
        row.observed_at = utc_now()
        row.ttl_seconds = ttl_seconds
        db.commit()
        return {"value": value, "observed_at": row.observed_at.isoformat(), "from_memory": False}
    finally:
        db.close()
