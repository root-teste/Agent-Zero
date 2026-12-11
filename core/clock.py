"""UTC sem offset para compatibilidade com os DateTime SQLite já existentes."""
from datetime import datetime, timezone


def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)
