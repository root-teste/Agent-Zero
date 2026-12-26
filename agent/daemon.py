#!/usr/bin/env python3
"""az-node — daemon do Agente Zero para aparelhos do lab (arquivo único, só biblioteca padrão).

O aparelho CONECTA DE SAÍDA no Node Hub (sem portas abertas aqui), puxa comandos já
aprovados no núcleo, executa com shell=False e devolve a saída.

  python3 agent/daemon.py enroll --hub https://hub.exemplo:8078 --node vm-sv1 --code azn-...
  python3 agent/daemon.py enroll --hub ... --node ... --code-stdin   (código pela entrada padrão)
  python3 agent/daemon.py run                                        (laço; Ctrl+C para)
  python3 agent/daemon.py install                                    (systemd do utilizador; Windows: instruções)
  python3 agent/daemon.py status

Defesa em profundidade (local, independe do núcleo): ~/.az-node/policy.json
  {"allow_destructive": false, "deny_programs": ["mkfs", "dd"], "max_timeout": 600}
O hub deve usar HTTPS (ou loopback para testes locais); HTTP em LAN é recusado.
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
import urllib.parse
import urllib.request
from pathlib import Path

VERSION = "1.1"
HOME = Path(os.environ.get("AZ_NODE_HOME", Path.home() / ".az-node"))
CONFIG = HOME / "config.json"
POLICY = HOME / "policy.json"
LOG = HOME / "az-node.log"
MAX_OUT = 100_000
DEFAULT_DENY_PROGRAMS = (
    "rm", "dd", "mkfs", "shutdown", "reboot", "poweroff", "halt", "systemctl",
    "chmod", "chown", "chattr", "wipefs", "shred", "fdisk", "parted", "mount",
    "umount", "kill", "pkill", "killall",
)
DEFAULT_POLICY = {"allow_destructive": False, "deny_programs": list(DEFAULT_DENY_PROGRAMS), "max_timeout": 600}
_SENSITIVE_FLAGS = ("password", "passwd", "token", "secret", "api-key", "apikey", "authorization", "credential")
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Não reenvia credenciais do nó para outro destino após um redirecionamento."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect())


def _private_dir() -> None:
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        try:
            if HOME.stat().st_mode & 0o077:
                os.chmod(HOME, 0o700)
        except OSError:
            pass


# ---------------------------------------------------------------------------
def log(msg: str) -> None:
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    try:
        _private_dir()
        fd = os.open(LOG, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        if os.name != "nt":
            try:
                os.chmod(LOG, 0o600)
            except OSError:
                pass
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass
    if sys.stdout is not None:
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass


def _write_private(path: Path, data: dict) -> None:
    _private_dir()
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(data, indent=2))
    if os.name != "nt":
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
    os.replace(tmp, path)


def _sensitive_key(key: str) -> bool:
    normalized = key.lower().strip().lstrip("-").replace("_", "-")
    return any(flag in normalized for flag in _SENSITIVE_FLAGS)


def _redact_argv(argv) -> list[str]:
    """Redige valores sensíveis antes de registrar argv em log."""
    if not isinstance(argv, list):
        return []
    safe = []
    mask_next = False
    for item in argv:
        text = str(item)
        if mask_next:
            safe.append("***")
            mask_next = False
            continue
        if "=" in text and text.startswith("-"):
            key, _value = text.split("=", 1)
            if _sensitive_key(key):
                safe.append(key + "=***")
                continue
        if ":" in text and _sensitive_key(text.split(":", 1)[0]):
            key, _value = text.split(":", 1)
            safe.append(key + ": ***")
            continue
        if "bearer " in text.lower():
            prefix = text[:text.lower().index("bearer ") + 7]
            safe.append(prefix + "***")
            continue
        if text.startswith("-") and _sensitive_key(text):
            safe.append(text)
            mask_next = True
            continue
        safe.append(text)
    return safe


def _validate_hub_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or not host:
        raise ValueError("URL do hub inválida.")
    if parts.scheme != "https" and host not in _LOOPBACK_HOSTS:
        raise ValueError("Hub deve usar HTTPS (ou loopback em testes locais).")
    return url


def load_config() -> dict:
    if not CONFIG.is_file():
        raise SystemExit("Nó não inscrito. Rode: python3 agent/daemon.py enroll --hub URL --node ID --code CÓDIGO")
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def load_policy() -> dict:
    policy = {**DEFAULT_POLICY, "deny_programs": list(DEFAULT_POLICY["deny_programs"])}
    if POLICY.is_file():
        try:
            custom = json.loads(POLICY.read_text(encoding="utf-8"))
            if not isinstance(custom, dict):
                raise ValueError("policy.json não é um objeto")
        except (ValueError, OSError):
            log("policy.json inválido; usando o padrão restritivo (sem destrutivo)")
            return {**policy, "allow_destructive": False}
        raw_deny = custom.get("deny_programs", [])
        deny = [p.lower() for p in raw_deny if isinstance(p, str) and p.strip()] if isinstance(raw_deny, list) else []
        custom["deny_programs"] = sorted(set(policy["deny_programs"]) | set(deny))
        policy.update(custom)
        policy["allow_destructive"] = bool(custom.get("allow_destructive", False))
        try:
            policy["max_timeout"] = max(1, min(int(custom.get("max_timeout", policy["max_timeout"])), 3600))
        except (TypeError, ValueError):
            policy["max_timeout"] = DEFAULT_POLICY["max_timeout"]
    return policy


def _program_denied(program: str, deny_programs) -> bool:
    for entry in deny_programs:
        denied = str(entry).lower()
        if not denied:
            continue
        if program == denied or program.startswith(denied + "."):
            return True
    return False


def capabilities() -> dict:
    gui = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")) or platform.system() == "Windows"
    return {"os": platform.system().lower(), "hostname": socket.gethostname()[:60],
            "python": platform.python_version(), "user": getpass.getuser()[:40],
            "arch": platform.machine()[:20], "gui": str(gui).lower(), "version": VERSION}


def _request(cfg: dict, method: str, path: str, body: dict | None = None, timeout: float = 15):
    data = json.dumps(body).encode() if body is not None else None
    hub = _validate_hub_url(cfg["hub"].rstrip("/"))
    req = urllib.request.Request(hub + path, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if cfg.get("token"):
        req.add_header("Authorization", "Bearer " + cfg["token"])
        req.add_header("X-Node-Id", cfg["node_id"])
    with _OPENER.open(req, timeout=timeout) as resp:  # noqa: S310 — URL validada e fixada na config local
        return json.loads(resp.read().decode() or "{}")


# ---------------------------------------------------------------------------
def execute(command: dict, policy: dict) -> dict:
    argv = command.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
        return {"exit_code": None, "stdout": "", "stderr": "argv inválido", "status": "failed"}
    program = os.path.basename(argv[0].replace("\\", "/")).lower()
    if _program_denied(program, policy.get("deny_programs", [])):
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
    except OSError:
        return {"exit_code": None, "stdout": "", "stderr": "erro ao executar comando", "status": "failed"}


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
            log(f"comando {command.get('id')} ({command.get('risk')}): {' '.join(_redact_argv(command.get('argv', [])))[:200]}")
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
    try:
        hub = _validate_hub_url(args.hub.rstrip("/"))
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    cfg = {"hub": hub, "node_id": args.node}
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
    if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() == 0:
        raise SystemExit("Não instale o az-node como root. Rode como utilizador normal; "
                         "para segundo plano use `loginctl enable-linger`.")
    unit = ("[Unit]\nDescription=Agente Zero az-node\nAfter=network-online.target\nWants=network-online.target\n\n"
            f"[Service]\nExecStart={sys.executable} {script} run\nRestart=always\nRestartSec=10\n"
            "NoNewPrivileges=true\nUMask=0077\n"
            f"Environment=AZ_NODE_HOME={HOME}\n\n[Install]\nWantedBy={{target}}\n")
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
