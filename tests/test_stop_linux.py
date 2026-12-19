"""Parada dos serviços no Linux: só processos que o launcher iniciou neste projeto."""
import json
import os
import subprocess
import sys

import pytest

from core import stop
from core.config import ROOT

pytestmark = pytest.mark.skipif(os.name == "nt" or not os.path.isdir("/proc"), reason="Linux /proc")


def _state(tmp_path, pids, project=ROOT):
    (tmp_path / "run-state.json").write_text(json.dumps({"project": str(project), "pids": pids}), encoding="utf-8")


def test_without_state_nothing_happens(tmp_path):
    assert stop.stop(data=tmp_path) == "Nenhum arranque registado."


def test_other_project_is_refused(tmp_path):
    _state(tmp_path, [os.getpid()], project=tmp_path)
    with pytest.raises(stop.StopRefused):
        stop.stop(data=tmp_path)
    assert (tmp_path / "run-state.json").exists()


def test_unrelated_process_is_preserved(tmp_path):
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], cwd=ROOT)
    try:
        _state(tmp_path, [other.pid])
        with pytest.raises(stop.StopRefused):
            stop.stop(data=tmp_path)
        assert other.poll() is None
        assert (tmp_path / "run-state.json").exists()
    finally:
        other.kill()
        other.wait()


def test_matching_service_is_stopped(tmp_path):
    venv_python = ROOT / ".venv" / "bin" / "python"
    if not venv_python.exists():
        pytest.skip("sem .venv")
    # Mesmo argv do launcher, mas sem abrir porta: o módulo falso só dorme.
    fake = tmp_path / "fake"
    (fake / "uvicorn").mkdir(parents=True)
    (fake / "uvicorn" / "__main__.py").write_text("import time\ntime.sleep(30)\n")
    env = dict(os.environ, PYTHONPATH=str(fake))
    service = subprocess.Popen([str(venv_python), "-m", "uvicorn", "core.main:app"], cwd=ROOT, env=env)
    try:
        _state(tmp_path, [service.pid])
        assert stop.stop(data=tmp_path, timeout=5) == "Serviços locais do Agente Zero parados."
        assert service.wait(timeout=5) is not None
        assert not (tmp_path / "run-state.json").exists()
    finally:
        if service.poll() is None:
            service.kill()
            service.wait()
