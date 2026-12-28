"""Worker legado opt-in de scripts (fila /agent/jobs); não constitui isolamento de scripts.

Antes vivia em agent/daemon.py — que agora é o daemon de nós `az-node`.
Rodar: python -m agent.script_worker   (exige AGENT_ZERO_ENABLE_SCRIPT_EXECUTION=true)
"""
import logging
import time
import threading
from core.clock import utc_now

from agent.executor import execute_script_logic
from core.integrations import http_client as requests
from core.config import settings

logger = logging.getLogger(__name__)


def report_result(job_id, payload):
    # Repetir apenas o report, nunca o script, após erro de comunicação.
    # http_client já injeta x-api-key do núcleo.
    for attempt in range(3):
        try:
            response = requests.post(f"{settings.API_URL}/agent/jobs/{job_id}/report", json=payload, timeout=5)
            response.raise_for_status()
            return True
        except requests.exceptions.RequestException:
            if attempt < 2:
                time.sleep(2 ** attempt)
    logger.error("Report não confirmado para job %s; reconciliar manualmente", job_id)
    return False


def keep_lease(job_id, credentials, stop):
    while not stop.wait(20):
        try:
            response = requests.post(f"{settings.API_URL}/agent/jobs/{job_id}/heartbeat", json=credentials, timeout=5)
            response.raise_for_status()
        except requests.exceptions.RequestException:
            logger.warning("Heartbeat não confirmado para job %s; não será reexecutado", job_id)
            return


def run_once():
    response = requests.post(f"{settings.API_URL}/agent/jobs/claim", json={"worker_id": settings.WORKER_ID},
                             timeout=15)
    if response.status_code == 404:
        return False
    response.raise_for_status()
    job = response.json()
    if not isinstance(job.get("job_id"), int) or not isinstance(job.get("script_content"), str):
        raise ValueError("Resposta de claim inválida")
    credentials = {"worker_id": job["worker_id"], "execution_token": job["execution_token"]}
    stop = threading.Event()
    thread = threading.Thread(target=keep_lease, args=(job["job_id"], credentials, stop), daemon=True)
    thread.start()
    try:
        result = execute_script_logic({"content": job["script_content"]}, job.get("run_args", {}))
        report_result(job["job_id"], {
            **credentials, "status": result["status"], "stdout": result["stdout"][:100_000],
            "stderr": result["stderr"][:100_000], "finished_at": utc_now().isoformat(),
        })
    finally:
        stop.set()
        thread.join(timeout=6)
    return True


def run_worker():
    settings.validate()
    if not settings.EXECUTION_ENABLED:
        raise RuntimeError("Execução de scripts desativada. O worker legado exige opt-in explícito.")
    while True:
        try:
            if not run_once():
                time.sleep(2)
        except (requests.exceptions.RequestException, ValueError, KeyError):
            logger.error("Worker sem resposta válida; nova consulta após espera")
            time.sleep(5)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_worker()
