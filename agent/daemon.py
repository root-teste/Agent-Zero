#!/usr/bin/env python3
"""az-node — daemon do Agente Zero para aparelhos do lab (arquivo único, só biblioteca padrão).

O aparelho CONECTA DE SAÍDA no Node Hub (sem portas abertas aqui), puxa comandos já
aprovados no núcleo, executa com shell=False e devolve a saída.

  python3 az-node.py enroll --hub http://10.20.0.104:8078 --node vm-sv1 --code azn-...
  python3 az-node.py enroll --hub ... --node ... --code-stdin       (código pela entrada padrão)
  python3 az-node.py run                                            (laço; Ctrl+C para)
  python3 az-node.py install                                        (systemd; Windows: instruções)
  python3 az-node.py status

Defesa em profundidade (local, independe do núcleo): ~/.az-node/policy.json
  {"allow_destructive": true, "deny_programs": ["mkfs", "dd"], "max_timeout": 600}
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import platform
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

VERSION = "1.0"
HOME = Path(os.environ.get("AZ_NODE_HOME", Path.home() / ".az-node"))
CONFIG = HOME / "config.json"
POLICY = HOME / "policy.json"
LOG = HOME / "az-node.log"
MAX_OUT = 100_000
DEFAULT_POLICY = {"allow_destructive": True, "deny_programs": [], "max_timeout": 600}


# ---------------------------------------------------------------------------
def log(msg: str) -> None:
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass
    if sys.stdout is not None:
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass


def _write_private(path: Path, data: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def load_config() -> dict:
    if not CONFIG.is_file():
        raise SystemExit("Nó não inscrito. Rode: az-node.py enroll --hub URL --node ID --code CÓDIGO")
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def load_policy() -> dict:
    if POLICY.is_file():
        try:
            return {**DEFAULT_POLICY, **json.loads(POLICY.read_text(encoding="utf-8"))}
        except ValueError:
            log("policy.json inválido; usando o padrão restritivo (sem destrutivo)")
            return {**DEFAULT_POLICY, "allow_destructive": False}
    return dict(DEFAULT_POLICY)


def capabilities() -> dict:
    gui = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) or platform.system() == "Windows"
    return {"os": platform.system().lower(), "hostname": socket.gethostname()[:60],
            "python": platform.python_version(), "user": getpass.getuser()[:40],
            "arch": platform.machine()[:20], "gui": str(gui).lower(), "version": VERSION}


def _request(cfg: dict, method: str, path: str, body: dict | None = None, timeout: float = 15):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(cfg["hub"].rstrip("/") + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if cfg.get("token"):
        req.add_header("Authorization", "Bearer " + cfg["token"])
        req.add_header("X-Node-Id", cfg["node_id"])
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 — URL vem da config local
        return json.loads(resp.read().decode() or "{}")


# ---------------------------------------------------------------------------
def execute(command: dict, policy: dict) -> dict:
    argv = command.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        return {"exit_code": None, "stdout": "", "stderr": "argv inválido", "status": "failed"}
    program = os.path.basename(argv[0].replace("\\", "/")).lower()
    if program in {p.lower() for p in policy.get("deny_programs", [])}:
        return {"exit_code": None, "stdout": "", "stderr": "bloqueado pela política local do nó", "status": "failed"}
    if command.get("risk") == "destructive" and not policy.get("allow_destructive", False):
        return {"exit_code": None, "stdout": "", "stderr": "destrutivo bloqueado pela política local", "status": "failed"}
    timeout = max(1, min(int(command.get("timeout_s") or 60), int(policy.get("max_timeout", 600))))
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, shell=False,
                           creationflags=0x08000000 if os.name == "nt" else 0,   # Windows: sem janela de console
                           stdin=subprocess.DEVNULL, errors="replace")
        return {"exit_code": r.returncode, "stdout": r.stdout[-MAX_OUT:], "stderr": r.stderr[-MAX_OUT:],
                "status": "done" if r.returncode == 0 else "failed"}
    except subprocess.TimeoutExpired:
        return {"exit_code": None, "stdout": "", "stderr": f"tempo esgotado ({timeout}s)", "status": "timeout"}
    except FileNotFoundError:
        return {"exit_code": 127, "stdout": "", "stderr": "programa não encontrado", "status": "failed"}
    except OSError as exc:
        return {"exit_code": None, "stdout": "", "stderr": str(exc)[:300], "status": "failed"}


def run_loop() -> None:
    cfg = load_config()
    log(f"az-node {VERSION} conectando em {cfg['hub']} como {cfg['node_id']}")
    try:
        _request(cfg, "POST", "/heartbeat", {"capabilities": capabilities()})
    except (urllib.error.URLError, OSError, ValueError) as exc:
        log(f"heartbeat inicial falhou: {exc}")
    backoff = 2
    while True:
        try:
            resp = _request(cfg, "GET", "/poll?wait=25", timeout=40)
            backoff = 2
            command = resp.get("command")
            if not command:
                continue
            log(f"comando {command.get('id')} ({command.get('risk')}): {' '.join(command.get('argv', []))[:200]}")
            out = execute(command, load_policy())
            _request(cfg, "POST", "/result", {"id": command["id"], **out}, timeout=30)
            log(f"comando {command.get('id')} -> {out['status']} (exit {out['exit_code']})")
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                log("credencial recusada pelo hub (revogada?). Reinscreva o nó.")
                time.sleep(300)
            else:
                log(f"hub respondeu {exc.code}")
                time.sleep(backoff)
                backoff = min(backoff * 2, 60)
        except (urllib.error.URLError, OSError, ValueError) as exc:
            log(f"hub inacessível ({exc.__class__.__name__}); nova tentativa em {backoff}s")
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)


# ---------------------------------------------------------------------------
def cmd_enroll(args) -> None:
    code = sys.stdin.readline().strip() if args.code_stdin else (args.code or "")
    if not code:
        raise SystemExit("Informe o código (--code ou --code-stdin).")
    cfg = {"hub": args.hub.rstrip("/"), "node_id": args.node}
    resp = _request(cfg, "POST", "/enroll", {"node_id": args.node, "code": code, "capabilities": capabilities()})
    cfg["token"] = resp["token"]
    _write_private(CONFIG, cfg)
    if not POLICY.exists():
        _write_private(POLICY, DEFAULT_POLICY)
    print(f"inscrito: {args.node} -> {cfg['hub']} (credencial em {CONFIG})")


def cmd_install(_args) -> None:
    script = Path(__file__).resolve()
    if platform.system() == "Windows":
        print("Windows: crie um atalho/.vbs em shell:startup rodando:\n"
              f'  pythonw "{script}" run\n(salve .vbs em UTF-16 se o caminho tiver acentos)')
        return
    unit = ("[Unit]\nDescription=Agente Zero az-node\nAfter=network-online.target\nWants=network-online.target\n\n"
            f"[Service]\nExecStart={sys.executable} {script} run\nRestart=always\nRestartSec=10\n"
            f"Environment=AZ_NODE_HOME={HOME}\n\n[Install]\nWantedBy={{target}}\n")
    if os.geteuid() == 0:
        path = Path("/etc/systemd/system/az-node.service")
        path.write_text(unit.format(target="multi-user.target"), encoding="utf-8")
        cmds = [["systemctl", "daemon-reload"], ["systemctl", "enable", "--now", "az-node.service"]]
    else:
        path = Path.home() / ".config/systemd/user/az-node.service"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(unit.format(target="default.target"), encoding="utf-8")
        cmds = [["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", "--now", "az-node.service"]]
        print("Dica: para rodar sem sessão aberta: sudo loginctl enable-linger " + getpass.getuser())
    for c in cmds:
        subprocess.run(c, check=True, shell=False)
    print(f"serviço instalado: {path}")


def cmd_status(_args) -> None:
    if not CONFIG.is_file():
        print("não inscrito")
        return
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    print(json.dumps({"hub": cfg.get("hub"), "node_id": cfg.get("node_id"), "token": "***",
                      "policy": load_policy(), "capabilities": capabilities()}, indent=2))


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="az-node")
    sub = p.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("enroll")
    e.add_argument("--hub", required=True)
    e.add_argument("--node", required=True)
    e.add_argument("--code")
    e.add_argument("--code-stdin", action="store_true")
    e.set_defaults(func=cmd_enroll)
    sub.add_parser("run").set_defaults(func=lambda a: run_loop())
    sub.add_parser("install").set_defaults(func=cmd_install)
    sub.add_parser("status").set_defaults(func=cmd_status)
    args = p.parse_args(argv)
    try:
        args.func(args)
    except KeyboardInterrupt:
        log("parado pelo usuário")


if __name__ == "__main__":
    main()
