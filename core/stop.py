"""Para os serviços que `core.launch` iniciou, no Linux (equivalente a Parar.ps1).

Valida a lista inteira antes de parar qualquer coisa: projeto, Python da venv, comando
`-m uvicorn core.main:app`, pasta de trabalho e hora de início (contra reuso de PID).
Processos que não batem são preservados e nada é parado.
"""
import json
import os
from pathlib import Path
import signal
import sys
import time

from .config import ROOT
from .runtime_paths import data_directory

COMPONENT = ["-m", "uvicorn", "core.main:app"]


class StopRefused(RuntimeError):
    pass


def _proc(pid):
    return Path("/proc") / str(int(pid))


def _start_time(pid):
    """Campo 22 de /proc/<pid>/stat (após o nome entre parênteses, que pode ter espaços)."""
    raw = (_proc(pid) / "stat").read_text()
    return raw[raw.rindex(")") + 2:].split()[19]


def _running(pid, started):
    """Mesmo processo ainda vivo (zumbi conta como terminado)."""
    try:
        raw = (_proc(pid) / "stat").read_text()
    except FileNotFoundError:
        return False
    rest = raw[raw.rindex(")") + 2:].split()
    return rest[0] != "Z" and rest[19] == started


def _identity(pid, project):
    """(hora de início) se o PID for o serviço esperado; None se já não existe; StopRefused se for outro."""
    base = _proc(pid)
    try:
        argv = (base / "cmdline").read_bytes().split(b"\0")
        cwd = Path(os.readlink(base / "cwd"))
        started = _start_time(pid)
    except FileNotFoundError:
        return None
    except (PermissionError, ProcessLookupError, ValueError, OSError):
        raise StopRefused(f"O processo {pid} não pôde ser verificado; foi preservado.") from None
    args = [a.decode(errors="replace") for a in argv if a]
    expected_python = str(project / ".venv" / "bin" / "python")
    is_python = bool(args) and args[0] in {expected_python, expected_python + "3"}
    has_component = any(args[i:i + len(COMPONENT)] == COMPONENT for i in range(len(args)))
    if not is_python or not has_component or cwd.resolve() != project:
        raise StopRefused(f"O processo {pid} não corresponde ao serviço esperado; foi preservado.")
    return started


def stop(data=None, project=ROOT, timeout=10.0):
    if os.name == "nt":
        raise StopRefused("No Windows use Parar.ps1.")
    data = Path(data) if data else data_directory()
    project = Path(project).resolve()
    state_file = data / "run-state.json"
    if not state_file.is_file():
        return "Nenhum arranque registado."
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
        pids = [int(p) for p in state["pids"]]
        recorded = Path(state["project"]).resolve()
    except (OSError, ValueError, KeyError, TypeError):
        raise StopRefused("Registo de arranque inválido; nenhum processo foi alterado.") from None
    if recorded != project:
        raise StopRefused("O registo pertence a outro projeto; nenhum processo foi alterado.")
    targets = [(pid, started) for pid in pids if (started := _identity(pid, project)) is not None]
    for pid, started in targets:
        try:
            if _start_time(pid) != started:
                raise StopRefused("O processo mudou desde a verificação; foi preservado.")
            os.kill(pid, signal.SIGTERM)
        except (FileNotFoundError, ProcessLookupError):
            continue
    deadline = time.monotonic() + timeout
    for pid, started in targets:
        while time.monotonic() < deadline and _running(pid, started):
            time.sleep(0.1)
        if _running(pid, started):
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    state_file.unlink()
    return "Serviços locais do Agente Zero parados."


def main():
    try:
        print(stop())
    except StopRefused as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
