"""Política de risco para comandos em nós do lab (daemon ou SSH).

Níveis:
  read         -> só observa (status, logs, listagens). Roda sem pedir.
  change       -> altera algo. Mostra o argv exato e pede confirmação.
  destructive  -> pode apagar/derrubar. Pede SEMPRE, mesmo com sessão liberada.
  denied       -> recusado (vazio, inválido, tentativa de shell aninhado oculto).

Regras: argv em lista, nunca shell=True. Qualquer metacaractere de shell num argumento
sobe para pelo menos `change` (no SSH o argv é re-quotado; o risco é o que o modelo pretende).
O desconhecido é `change` por omissão: na dúvida, perguntar.
"""
from __future__ import annotations

import os
import re

READ, CHANGE, DESTRUCTIVE, DENIED = "read", "change", "destructive", "denied"
ORDER = {READ: 0, CHANGE: 1, DESTRUCTIVE: 2, DENIED: 3}
MAX_ARGS = 64
MAX_ARG_CHARS = 2000

_SHELL_META = re.compile(r"[;&|`$<>\n\r]|\$\(")
_SHELLS = {"sh", "bash", "zsh", "dash", "fish", "cmd", "cmd.exe", "powershell", "powershell.exe",
           "pwsh", "pwsh.exe", "python", "python3", "perl", "ruby", "node", "env", "xargs", "eval"}

# Programas só de leitura (independente dos argumentos, salvo os vetados abaixo).
_READ_PROGRAMS = {
    "ls", "dir", "cat", "head", "tail", "less", "wc", "stat", "file", "find", "grep", "rg", "du", "df",
    "free", "uptime", "uname", "hostname", "whoami", "id", "date", "ps", "top", "pgrep", "lsblk",
    "lscpu", "lsusb", "lspci", "mount", "ip", "ifconfig", "ss", "netstat", "ping", "traceroute",
    "tracepath", "dig", "nslookup", "host", "arp", "route", "w", "who", "last", "dmesg", "sensors",
    "nvidia-smi", "pvesh", "pveversion", "qm", "pct", "zpool", "zfs", "smartctl", "journalctl",
    "systemctl", "docker", "podman", "kubectl", "tailscale", "ollama", "git", "apt", "dpkg", "rpm",
    "get-process", "get-service", "get-childitem", "get-content", "get-computerinfo", "get-netipaddress",
    "get-nettcpconnection", "get-volume", "get-disk", "get-psdrive", "get-hotfix", "get-eventlog",
    "get-winevent", "test-netconnection", "ipconfig", "systeminfo", "tasklist", "netsh", "whoami.exe",
    "echo", "printf", "true", "pwd", "which", "where", "type", "env-show", "cut", "sort", "uniq",
}
# Subcomandos que tornam programas "de leitura" em mudança/destruição.
_SUB_READ = {
    "systemctl": {"status", "list-units", "list-unit-files", "is-active", "is-enabled", "show", "cat", "list-timers"},
    "docker": {"ps", "logs", "inspect", "images", "stats", "version", "info", "top", "port", "events",
               "compose-ps", "network", "volume", "system-df"},
    "podman": {"ps", "logs", "inspect", "images", "stats", "version", "info"},
    "kubectl": {"get", "describe", "logs", "top", "version", "cluster-info", "api-resources"},
    "git": {"status", "log", "diff", "show", "branch", "remote", "rev-parse", "describe"},
    "apt": {"list", "show", "search", "policy"},
    "qm": {"list", "status", "config", "pending", "listsnapshot"},
    "pct": {"list", "status", "config", "listsnapshot"},
    "zpool": {"status", "list", "iostat", "get", "history"},
    "zfs": {"list", "get"},
    "tailscale": {"status", "ip", "ping", "netcheck", "version", "whois"},
    "ollama": {"list", "ps", "show", "--version"},
    "ip": {"a", "addr", "address", "r", "route", "link", "neigh", "-br", "-4", "-6", "-s"},
    "netsh": {"show"},
    "pvesh": {"get", "ls"},
}
# docker network/volume só leitura com ls/inspect.
_SUB2_READ = {("docker", "network"): {"ls", "inspect"}, ("docker", "volume"): {"ls", "inspect"},
              ("docker", "compose"): {"ps", "logs", "config", "ls", "images"},
              ("docker", "system"): {"df", "info"}, ("netsh", "show"): None}

_DESTRUCTIVE_PROGRAMS = {"mkfs", "fdisk", "parted", "wipefs", "shred", "dd", "shutdown", "reboot", "halt",
                         "poweroff", "init", "format", "format.com", "diskpart", "remove-item", "rd", "rmdir",
                         "del", "erase", "stop-computer", "restart-computer", "clear-disk", "remove-partition",
                         "userdel", "deluser", "rm", "unlink"}
# Firewall: listar é leitura; limpar/apagar é destrutivo; o resto é mudança.
_FIREWALL = {"iptables": ({"-l", "-s", "--list", "--list-rules"}, {"-f", "--flush", "-x", "-z", "-d", "--delete"}),
             "nft": ({"list"}, {"flush", "delete"}),
             "ufw": ({"status", "show"}, {"disable", "reset", "delete"})}
_DESTRUCTIVE_SUB = {
    "docker": {"rm", "rmi", "prune", "kill", "system-prune", "volume-rm", "down"},
    "podman": {"rm", "rmi", "prune", "kill"},
    "qm": {"destroy", "stop", "shutdown", "reset", "rollback", "delsnapshot", "unlink"},
    "pct": {"destroy", "stop", "shutdown", "rollback", "delsnapshot"},
    "zpool": {"destroy", "clear", "offline", "detach", "remove", "export"},
    "zfs": {"destroy", "rollback"},
    "systemctl": {"stop", "disable", "mask", "kill", "isolate", "poweroff", "reboot", "halt"},
    "kubectl": {"delete", "drain", "cordon"},
    "git": {"reset", "clean", "push"},
    "apt": {"remove", "purge", "autoremove"},
}


def _program(argv0: str) -> str:
    name = os.path.basename(argv0.replace("\\", "/")).lower()
    return name


def normalize(argv) -> list[str]:
    if isinstance(argv, str) or not isinstance(argv, (list, tuple)):
        raise ValueError("argv deve ser uma lista de strings")
    out = [str(a) for a in argv]
    if not out or not out[0].strip():
        raise ValueError("comando vazio")
    if len(out) > MAX_ARGS or any(len(a) > MAX_ARG_CHARS for a in out):
        raise ValueError("comando grande demais")
    if any("\x00" in a for a in out):
        raise ValueError("caractere inválido")
    return out


def _sub(args: list[str]) -> str | None:
    for a in args:
        if not a.startswith("-"):
            return a.lower()
    return None


def classify(argv, os_family: str = "linux") -> str:
    """Classifica o risco de um argv. Nunca executa nada."""
    try:
        args = normalize(argv)
    except ValueError:
        return DENIED
    prog = _program(args[0])
    rest = args[1:]
    lowered = [a.lower() for a in rest]
    risk = READ

    # sudo/doas: avalia o comando por baixo, mas nunca abaixo de change.
    if prog in ("sudo", "doas", "runas"):
        inner = [a for a in rest if not a.startswith("-")]
        if not inner:
            return DENIED
        return max(CHANGE, classify(inner, os_family), key=ORDER.get)

    if prog in _SHELLS:
        # Interpretador com código inline: não dá para provar leitura.
        return CHANGE if not any(x in lowered for x in ("-rf", "rm", "format", "mkfs", "dd")) else DESTRUCTIVE

    if prog in _DESTRUCTIVE_PROGRAMS:
        return DESTRUCTIVE
    if prog in _FIREWALL:
        reads, kills = _FIREWALL[prog]
        if any(a in kills for a in lowered):
            risk = DESTRUCTIVE
        elif lowered and all(a in reads or a.startswith("-n") or a.startswith("-v") for a in lowered[:2]) \
                and any(a in reads for a in lowered):
            risk = READ
        else:
            risk = CHANGE
    elif prog in ("mv", "cp", "tee", "touch", "mkdir", "ln", "sed", "truncate", "kill", "pkill", "killall",
                  "useradd", "usermod", "passwd", "mount", "umount", "set-content", "new-item", "move-item",
                  "copy-item", "stop-process", "stop-service", "start-service", "restart-service",
                  "set-service", "pip", "pip3", "npm", "curl", "wget", "invoke-webrequest", "scp", "rsync",
                  "tar", "unzip", "ssh", "chmod", "chown", "crontab"):
        risk = CHANGE
        if prog in ("kill", "pkill", "killall", "stop-process") and any(a in ("-9", "-kill", "1") for a in lowered):
            risk = DESTRUCTIVE
        if prog == "crontab" and "-r" in lowered:
            risk = DESTRUCTIVE
        if prog == "mount" and not rest:
            risk = READ

    elif prog in _SUB_READ or prog in _DESTRUCTIVE_SUB:
        positional = [a for a in lowered if not a.startswith("-")]
        sub = positional[0] if positional else None
        sub2 = positional[1] if len(positional) > 1 else None
        if sub and sub in _DESTRUCTIVE_SUB.get(prog, set()):
            risk = DESTRUCTIVE
        elif (prog, sub) in _SUB2_READ and _SUB2_READ[(prog, sub)] is not None:
            if sub2 in ("rm", "prune", "down"):
                risk = DESTRUCTIVE
            elif sub2 not in _SUB2_READ[(prog, sub)]:
                risk = CHANGE
        elif sub is None:
            # Programa sozinho (ex.: `docker`, `qm`) só imprime ajuda/lista.
            risk = READ if prog in ("systemctl", "git", "qm", "pct", "zpool", "zfs", "tailscale", "ip") else CHANGE
        elif sub not in _SUB_READ.get(prog, set()):
            risk = CHANGE
        if prog == "ip":
            tail = positional[1:]
            if any(a in ("del", "delete", "flush") for a in tail):
                risk = DESTRUCTIVE
            elif any(a in ("set", "add", "change", "replace", "append", "prepend", "up", "down",
                           "save", "restore", "exec", "netns", "monitor") for a in tail):
                risk = max(risk, CHANGE, key=ORDER.get)
        if prog == "git" and sub in ("branch", "remote", "tag"):
            if any(a in ("-d", "--delete", "--remove") for a in lowered) or \
                    (len(positional) > 1 and positional[1] in ("remove", "rm", "delete")):
                risk = DESTRUCTIVE
            elif len(positional) > 1 or any(a in ("-m", "-M", "-c", "-C", "--move", "--copy",
                                                   "--set-upstream-to", "--unset-upstream", "add", "set-url",
                                                   "rename", "prune") for a in lowered):
                risk = max(risk, CHANGE, key=ORDER.get)
    elif prog == "awk":
        # awk executa código arbitrário (system(), getline, redirecionamentos).
        risk = CHANGE
    elif prog in _READ_PROGRAMS:
        if prog == "find":
            if any(a in ("-delete",) for a in lowered):
                risk = DESTRUCTIVE
            elif any(a in ("-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprint0", "-fprintf", "-fls")
                     for a in lowered):
                risk = CHANGE
        elif prog == "sort":
            if any(a in ("-o", "--output", "--compress-program") or a.startswith(("--output=", "--compress-program="))
                   or (a.startswith("-") and not a.startswith("--") and "o" in a[1:]) for a in lowered):
                risk = max(risk, CHANGE, key=ORDER.get)
        elif prog == "journalctl":
            if any(a.startswith("--vacuum") for a in lowered):
                risk = DESTRUCTIVE
            elif any(a in ("--rotate", "--flush", "--sync", "--relinquish-var", "--smart-relinquish-var",
                           "--setup-keys", "--update-catalog") or a.startswith("--cursor-file")
                     for a in lowered):
                risk = max(risk, CHANGE, key=ORDER.get)
    else:
        risk = CHANGE  # desconhecido: perguntar

    if any(_SHELL_META.search(a) for a in rest):
        risk = max(risk, CHANGE, key=ORDER.get)
    return risk


def needs_confirmation(risk: str, session_unlocked: bool = False) -> bool:
    """read nunca pede; change pede (a menos que a sessão tenha liberado mudanças);
    destructive pede sempre; denied não roda."""
    if risk == READ:
        return False
    if risk == CHANGE:
        return not session_unlocked
    return True


SENSITIVE_OUTPUT = re.compile(
    r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----"
    r"|(?:\b(?:[A-Z_]*API_KEY|[A-Z_]*TOKEN|password|passwd|senha|access_token|refresh_token|client_secret|secret)"
    r"\s*[:=]\s*)\S+",
    re.I | re.S,
)


def redact(text: str, limit: int = 100_000) -> str:
    """Remove segredos óbvios da saída antes de mostrar/guardar/mandar ao modelo."""
    if not text:
        return ""
    cleaned = SENSITIVE_OUTPUT.sub(lambda m: (m.group(0).split("=")[0].split(":")[0] + "=[redigido]")
                                   if "PRIVATE KEY" not in m.group(0) else "[chave privada redigida]", text)
    return cleaned[:limit]
