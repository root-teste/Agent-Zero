"""Transporte SSH (push) para nós sem daemon. Mesma política de risco do daemon.

Usa o `ssh`/`scp` do sistema com as chaves que já existem no usuário (BatchMode: nunca
pede senha). Só alvos Linux/Unix; nós Windows usam o daemon.
"""
from __future__ import annotations

import shlex
import shutil
import subprocess
from pathlib import Path

from ..guard import command_policy

DAEMON_SOURCE = Path(__file__).resolve().parents[2] / "agent" / "daemon.py"
REMOTE_DIR = ".az-node"


class SSHUnavailable(Exception):
    pass


def _base(target: str, new_host: bool = False, connect_timeout: int = 8) -> list[str]:
    if not shutil.which("ssh"):
        raise SSHUnavailable("ssh não encontrado no PATH.")
    if not target or any(c in target for c in " ;|&`$\n"):
        raise SSHUnavailable("Destino SSH inválido.")
    # Host novo: aceita a chave na primeira vez (TOFU) — só no bootstrap, que é sempre aprovado.
    hostkey = "accept-new" if new_host else "yes"
    return ["ssh", "-o", "BatchMode=yes", "-o", f"StrictHostKeyChecking={hostkey}",
            "-o", f"ConnectTimeout={connect_timeout}", target]


def probe(target: str, timeout: int = 10) -> bool:
    """`ssh true`: alcança e autentica sem senha?"""
    try:
        r = subprocess.run(_base(target) + ["--", "true"], capture_output=True, text=True,
                           timeout=timeout, shell=False)
        return r.returncode == 0
    except (SSHUnavailable, subprocess.TimeoutExpired, OSError):
        return False


def stream(cmd: list[str], timeout: int, on_line, stdin: str | None = None) -> dict:
    """Roda `cmd` (lista, sem shell) entregando cada linha de saída a `on_line` assim que aparece."""
    import threading
    import time
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
                            stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                            shell=False, errors="replace")
    out: list[str] = []
    err: list[str] = []
    aborted: list[BaseException] = []        # interrupção pedida (ex.: "Interromper" na janela web)
    poll = getattr(on_line, "poll", None)    # opcional: chamado a cada 0,1 s; se levantar, mata o processo

    def pump(pipe, sink, live):
        for line in pipe:
            sink.append(line)
            if live and not aborted:
                try:
                    on_line(line.rstrip("\r\n"))
                except Exception:  # noqa: BLE001 — a exibição nunca derruba o comando
                    pass
                except BaseException as exc:  # noqa: BLE001 — interrupção: segue drenando; o laço mata
                    aborted.append(exc)
        pipe.close()

    threads = [threading.Thread(target=pump, args=(proc.stdout, out, True), daemon=True),
               threading.Thread(target=pump, args=(proc.stderr, err, False), daemon=True)]
    for t in threads:
        t.start()
    if stdin is not None:
        try:
            proc.stdin.write(stdin)
            proc.stdin.close()
        except OSError:
            pass
    deadline = time.monotonic() + max(1, min(timeout, 600))
    timed_out = False
    while proc.poll() is None:
        if not aborted and poll is not None:
            try:
                poll()
            except BaseException as exc:  # noqa: BLE001
                aborted.append(exc)
        if aborted:
            proc.kill()
            break
        if time.monotonic() > deadline:
            proc.kill()
            timed_out = True
            break
        time.sleep(0.1)
    for t in threads:
        t.join(timeout=3)
    if aborted:
        raise aborted[0]
    if timed_out:
        return {"exit_code": None, "stdout": "".join(out), "stderr": "tempo esgotado", "status": "timeout"}
    return {"exit_code": proc.returncode, "stdout": "".join(out), "stderr": "".join(err),
            "status": "done" if proc.returncode == 0 else "failed"}


def run(target: str, argv: list[str], timeout: int = 60, stdin: str | None = None,
        new_host: bool = False, on_line=None) -> dict:
    """Executa argv no destino. O argv é re-quotado (shlex.join) — o shell remoto não interpreta
    metacaracteres dos argumentos."""
    argv = command_policy.normalize(argv)
    remote = shlex.join(argv)
    try:
        if on_line is not None:
            return stream(_base(target, new_host) + ["--", remote], timeout, on_line, stdin)
        r = subprocess.run(_base(target, new_host) + ["--", remote], capture_output=True, text=True,
                           input=stdin, timeout=max(1, min(timeout, 600)), shell=False)
        return {"exit_code": r.returncode, "stdout": r.stdout, "stderr": r.stderr,
                "status": "done" if r.returncode == 0 else "failed"}
    except subprocess.TimeoutExpired:
        return {"exit_code": None, "stdout": "", "stderr": "tempo esgotado", "status": "timeout"}
    except SSHUnavailable as exc:
        return {"exit_code": None, "stdout": "", "stderr": str(exc)[:200], "status": "failed"}
    except OSError as exc:
        return {"exit_code": None, "stdout": "", "stderr": f"falha ao executar ssh ({type(exc).__name__})", "status": "failed"}


def copy_daemon(target: str, new_host: bool = False) -> dict:
    """Copia o az-node para ~/.az-node/az-node.py no destino."""
    if not shutil.which("scp"):
        return {"status": "failed", "stderr": "scp não encontrado"}
    mk = run(target, ["mkdir", "-p", REMOTE_DIR], timeout=20, new_host=new_host)
    if mk["status"] != "done":
        return mk
    hostkey = "accept-new" if new_host else "yes"
    try:
        r = subprocess.run(["scp", "-q", "-o", "BatchMode=yes", "-o", f"StrictHostKeyChecking={hostkey}",
                            str(DAEMON_SOURCE), f"{target}:{REMOTE_DIR}/az-node.py"],
                           capture_output=True, text=True, timeout=60, shell=False)
        return {"status": "done" if r.returncode == 0 else "failed", "stderr": r.stderr[:500]}
    except subprocess.TimeoutExpired:
        return {"status": "failed", "stderr": "tempo esgotado"}
    except OSError as exc:
        return {"status": "failed", "stderr": f"falha ao copiar o daemon ({type(exc).__name__})"}


def bootstrap(target: str, hub_url: str, node_id: str, code: str, new_host: bool = False) -> dict:
    """Instala o daemon: copia, inscreve (código via stdin, não aparece em `ps`) e instala o serviço.
    SEMPRE exige aprovação de quem chama (instala serviço persistente no aparelho)."""
    steps = {}
    steps["copy"] = copy_daemon(target, new_host)
    if steps["copy"]["status"] != "done":
        return {"ok": False, "steps": steps}
    py = ["python3", f"{REMOTE_DIR}/az-node.py"]
    steps["enroll"] = run(target, py + ["enroll", "--hub", hub_url, "--node", node_id, "--code-stdin"],
                          timeout=40, stdin=code + "\n")
    if steps["enroll"]["status"] != "done":
        return {"ok": False, "steps": _clean(steps)}
    steps["install"] = run(target, py + ["install"], timeout=60)
    return {"ok": steps["install"]["status"] == "done", "steps": _clean(steps)}


def _clean(steps: dict) -> dict:
    return {k: {"status": v.get("status"), "stderr": command_policy.redact(v.get("stderr", ""), 500),
                "stdout": command_policy.redact(v.get("stdout", ""), 1500)} for k, v in steps.items()}
