"""Lock de manutenção do banco: serviços mantêm lock compartilhado; a restauração exige exclusivo.

Assim `maintenance_restore` recusa substituir o SQLite enquanto API, MCP, Node Hub ou
sentinela estiverem ativos, e os serviços não arrancam durante a troca do arquivo.
"""
from __future__ import annotations

import os
from contextlib import contextmanager

from ..runtime_paths import data_directory, ensure_private

try:
    import fcntl
except ImportError:  # Windows: sem flock; a restauração ainda valida portas conhecidas.
    fcntl = None


class MaintenanceBusy(Exception):
    pass


def lock_path():
    return data_directory() / "maintenance.lock"


@contextmanager
def hold_service_lock():
    """Mantém lock compartilhado enquanto o processo escreve no banco."""
    if fcntl is None:
        yield
        return
    path = lock_path()
    ensure_private(path.parent)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if os.name != "nt":
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
        fcntl.flock(fd, fcntl.LOCK_SH)
        yield fd
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


@contextmanager
def ensure_no_writers():
    """Exclusivo não bloqueante: falha se qualquer serviço estiver com o lock compartilhado."""
    if fcntl is None:
        yield
        return
    path = lock_path()
    ensure_private(path.parent)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise MaintenanceBusy("Há serviços ativos usando o banco.") from None
        try:
            yield fd
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
