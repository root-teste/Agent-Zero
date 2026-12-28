"""Ferramentas prontas para os aparelhos do lab: saúde, auditoria defensiva e logs.

Cada ferramenta roda um conjunto FIXO de comandos só de leitura (argv constante, sem shell)
pela mesma rota do node.exec (daemon ou SSH) e devolve um resumo já interpretado. Serve para
o modelo local não ter de inventar comando nem ler saída bruta longa. Só Linux.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

from ..guard import command_policy
from .. import database
from . import node_router, nodes

HEALTH = {
    "uptime": ["uptime"],
    "disk": ["df", "-hP", "-x", "tmpfs", "-x", "devtmpfs", "-x", "overlay", "-x", "efivarfs", "-x", "squashfs"],
    "memory": ["cat", "/proc/meminfo"],          # independe do idioma do sistema (free é traduzido)
    "failed_units": ["systemctl", "--failed", "--no-legend", "--plain"],
    "containers": ["docker", "ps", "-a", "--format", "{{.Names}}\t{{.Status}}"],
    "reboot_required": ["ls", "/var/run/reboot-required"],
}
AUDIT = {
    "os": ["cat", "/etc/os-release"],
    "kernel": ["uname", "-r"],
    "listening": ["ss", "-tlnpH"],            # -p: nome do processo dono de cada porta
    "sshd": ["grep", "-Ei", "^(PermitRootLogin|PasswordAuthentication|Port|PubkeyAuthentication|AllowUsers)",
             "/etc/ssh/sshd_config"],
    "docker_ports": ["docker", "ps", "--format", "{{.Names}}\t{{.Ports}}"],   # porta publicada -> container
    "sudo_group": ["getent", "group", "sudo"],
    "logged_in": ["who"],
    "last_logins": ["last", "-n", "8"],
    "ssh_journal": ["journalctl", "-u", "ssh", "-n", "200", "--no-pager"],
    "upgradable": ["apt", "list", "--upgradable"],
}
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@:-]{0,80}")
DISK_WARN = 85
SECTION_CHARS = 1200


class LabToolError(ValueError):
    pass


def _run(host: str, argv: list[str], timeout: int = 30) -> dict:
    # argv é constante deste módulo (leitura); a confirmação não se aplica.
    return node_router.execute(host, argv, confirm=lambda r: True, session_unlocked=True,
                               timeout_s=timeout, wait_s=timeout + 20, requested_by="lab-tools")


def _collect(host: str, commands: dict[str, list[str]]) -> tuple[dict[str, str], dict | None]:
    """Roda os comandos em sequência. Devolve (saídas, erro de rota ou None)."""
    out: dict[str, str] = {}
    for key, argv in commands.items():
        r = _run(host, argv)
        route = r.get("route")
        if isinstance(route, dict) and not r.get("ok") and "status" not in r:
            return out, {"reachable": False, "why": route.get("why", "sem rota")}
        if r.get("status") == "timeout":
            out[key] = "(tempo esgotado)"
            continue
        out[key] = command_policy.redact((r.get("stdout") or "").strip(), 6000)
        if not out[key] and r.get("stderr") and r.get("exit_code") not in (0, 1, 2):
            out[key] = "(falhou: " + command_policy.redact(r["stderr"].strip(), 160) + ")"
    return out, None


def _disks(text: str) -> list[dict]:
    rows = []
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 6 and parts[4].endswith("%") and not parts[5].startswith(("/sys", "/proc", "/dev", "/run")):
            try:
                rows.append({"mount": parts[5], "size": parts[1], "used": parts[2], "pct": int(parts[4][:-1])})
            except ValueError:
                continue
    return rows


def _memory(text: str) -> dict:
    kb = {}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        value = rest.split()
        if value and value[0].isdigit():
            kb[key.strip()] = int(value[0])
    total, avail = kb.get("MemTotal"), kb.get("MemAvailable")
    if not total or avail is None:
        return {}
    info = {"total_mb": total // 1024, "available_mb": avail // 1024,
            "used_pct": round(100 * (total - avail) / total)}
    if kb.get("SwapTotal"):
        info.update(swap_total_mb=kb["SwapTotal"] // 1024,
                    swap_used_mb=(kb["SwapTotal"] - kb.get("SwapFree", 0)) // 1024)
    return info


def health(host: str) -> dict:
    """Uptime, discos, memória, serviços com falha e containers parados de um aparelho."""
    raw, err = _collect(host, HEALTH)
    if err:
        return {"host": host, **err}
    disks = _disks(raw.get("disk", ""))
    memory = _memory(raw.get("memory", ""))
    failed = [l.split()[0] for l in raw.get("failed_units", "").splitlines() if l.strip()]
    containers = [l.split("\t") for l in raw.get("containers", "").splitlines() if "\t" in l]
    down = [{"name": n, "status": s} for n, s in containers if not s.lower().startswith("up")]
    unhealthy = [{"name": n, "status": s} for n, s in containers if "unhealthy" in s.lower()]
    alerts = [f"disco {d['mount']} em {d['pct']}%" for d in disks if d["pct"] >= DISK_WARN]
    if memory.get("used_pct") and memory["used_pct"] >= 90:
        alerts.append(f"memória em {memory['used_pct']}%")
    if failed:
        alerts.append(f"{len(failed)} serviço(s) com falha: {', '.join(failed[:6])}")
    if down:
        alerts.append(f"{len(down)} container(es) parado(s): {', '.join(c['name'] for c in down[:8])}")
    if unhealthy:
        alerts.append("container(es) unhealthy: " + ", ".join(c["name"] for c in unhealthy[:8]))
    if "reboot-required" in raw.get("reboot_required", ""):
        alerts.append("reinício pendente após atualização")
    return {"host": host, "reachable": True, "uptime": raw.get("uptime", "")[:160],
            "disks": sorted(disks, key=lambda d: -d["pct"])[:8], "memory": memory,
            "failed_units": failed[:12], "containers_total": len(containers),
            "containers_down": down[:15], "alerts": alerts, "ok": not alerts}


def audit(host: str) -> dict:
    """Postura defensiva (com o processo real de cada porta): portas em escuta, SSH, quem tem sudo, logins, falhas de login, atualizações."""
    raw, err = _collect(host, AUDIT)
    if err:
        return {"host": host, **err}
    ports = set()
    exposed = []
    owners: dict[int, dict] = {}
    for line in raw.get("listening", "").splitlines():
        parts = line.split()
        if len(parts) >= 4 and ":" in parts[3]:
            addr, _, port = parts[3].rpartition(":")
            if port.isdigit():
                number = int(port)
                ports.add(number)
                local_only = addr.startswith(("127.", "[::1]"))
                if not local_only:
                    exposed.append(number)
                proc = re.search(r'users:\(\("([^"]+)"', line)
                entry = owners.setdefault(number, {"port": number, "process": proc.group(1) if proc else "?",
                                                   "exposed": False})
                entry["exposed"] = entry["exposed"] or not local_only
    # docker-proxy não diz nada: troca pelo nome do container que publicou a porta.
    published: dict[int, str] = {}
    for line in raw.get("docker_ports", "").splitlines():
        name, _, mapping = line.partition("\t")
        for m in re.finditer(r":(\d+)(?:-(\d+))?->", mapping):
            first, last = int(m.group(1)), int(m.group(2) or m.group(1))
            for port in range(first, min(last, first + 50) + 1):
                published.setdefault(port, name.strip())
    for port, entry in owners.items():
        if entry["process"] in ("docker-proxy", "?") and port in published:
            entry["process"] = f"container {published[port]}"
    sshd = {}
    for line in raw.get("sshd", "").splitlines():
        parts = line.split(None, 1)
        if len(parts) == 2:
            sshd[parts[0]] = parts[1].strip()
    journal = raw.get("ssh_journal", "")
    failed_ips: dict[str, int] = {}
    for m in re.finditer(r"(?:Failed password|Invalid user|authentication failure).*?(\d{1,3}(?:\.\d{1,3}){3})", journal):
        failed_ips[m.group(1)] = failed_ips.get(m.group(1), 0) + 1
    upgradable = [l.split("/")[0] for l in raw.get("upgradable", "").splitlines() if "/" in l and "[" in l]
    security = [l.split("/")[0] for l in raw.get("upgradable", "").splitlines() if "-security" in l]
    os_name = next((l.split("=", 1)[1].strip('"') for l in raw.get("os", "").splitlines()
                    if l.startswith("PRETTY_NAME=")), "")
    findings = []
    if sshd.get("PermitRootLogin", "").lower() == "yes":
        findings.append("SSH aceita login de root com senha/chave (PermitRootLogin yes)")
    if sshd.get("PasswordAuthentication", "").lower() == "yes":
        findings.append("SSH aceita senha (PasswordAuthentication yes); prefira só chave")
    if failed_ips:
        worst = sorted(failed_ips.items(), key=lambda kv: -kv[1])[:5]
        findings.append("tentativas de login SSH falhas: " + ", ".join(f"{ip} ({n}x)" for ip, n in worst))
    if security:
        findings.append(f"{len(security)} atualização(ões) de segurança pendente(s)")
    elif len(upgradable) > 30:
        findings.append(f"{len(upgradable)} pacotes desatualizados")
    return {"host": host, "reachable": True, "os": os_name, "kernel": raw.get("kernel", "")[:80],
            "listening_ports": sorted(ports)[:60], "exposed_ports": sorted(set(exposed))[:60],
            # processo REAL de cada porta — use isto para dizer o que roda, nunca o número da porta
            "listening": [owners[p] for p in sorted(owners)][:60], "sshd": sshd,
            "sudo_group": raw.get("sudo_group", "")[:200], "logged_in": raw.get("logged_in", "")[:400],
            "last_logins": raw.get("last_logins", "")[:SECTION_CHARS],
            "ssh_failed_by_ip": dict(sorted(failed_ips.items(), key=lambda kv: -kv[1])[:10]),
            "upgradable": len(upgradable), "security_updates": len(security), "findings": findings}


def logs(host: str, source: str = "", lines: int = 60, errors_only: bool = False) -> dict:
    """Logs de um aparelho: source vazio = erros do sistema; 'docker:<container>' ou nome de unit systemd."""
    lines = max(5, min(int(lines), 200))
    source = (source or "").strip()
    if not source:
        argv = ["journalctl", "-p", "err", "-n", str(lines), "--no-pager"]
    else:
        kind, _, name = source.partition(":") if source.startswith("docker:") else ("unit", "", source)
        if not _NAME.fullmatch(name):
            raise LabToolError("Nome de serviço/container inválido.")
        if kind == "docker":
            argv = ["docker", "logs", "--tail", str(lines), name]
        else:
            argv = ["journalctl", "-u", name, "-n", str(lines), "--no-pager"] + (["-p", "err"] if errors_only else [])
    r = _run(host, argv, timeout=40)
    route = r.get("route")
    if isinstance(route, dict) and "status" not in r:
        return {"host": host, "reachable": False, "why": route.get("why", "sem rota")}
    body = (r.get("stdout") or "") + (("\n" + r["stderr"]) if r.get("stderr") else "")   # docker logs usa stderr
    return {"host": host, "source": source or "journal (erros)", "status": r.get("status"),
            "text": command_policy.redact(body.strip()[-5000:], 5000)}


def sweep() -> dict:
    """Saúde de todos os aparelhos com rota (daemon ou SSH), em paralelo. Só o que exige atenção."""
    with database.SessionLocal() as db:
        rows = nodes.list_nodes(db)
    targets = [n["id"] for n in rows if (n.get("online") or n.get("ssh")) and n.get("os") != "windows"]
    skipped = [n["id"] for n in rows if n["id"] not in targets]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(health, targets))
    summary = []
    for r in results:
        if not r.get("reachable"):
            summary.append({"host": r["host"], "state": "inalcançável", "alerts": [r.get("why", "")[:120]]})
        else:
            worst = r["disks"][0] if r["disks"] else None
            summary.append({"host": r["host"], "state": "ok" if r["ok"] else "atenção",
                            "uptime": r["uptime"], "worst_disk": f"{worst['mount']} {worst['pct']}%" if worst else None,
                            "memory_pct": r["memory"].get("used_pct"), "containers": r["containers_total"],
                            "alerts": r["alerts"]})
    return {"checked": len(targets), "without_route": skipped, "hosts": summary,
            "needs_attention": [s["host"] for s in summary if s["state"] != "ok"]}


# ---------------------------------------------------------------------------
# Correções guiadas: passos FIXOS por tipo de achado. Nunca rodam sem aprovação.
# ---------------------------------------------------------------------------
_SSHD = "/etc/ssh/sshd_config"


def fix_plan(host: str, playbook: str, target: str = "") -> dict:
    """O que seria feito, passo a passo, antes de qualquer execução."""
    target = (target or "").strip()
    if playbook in ("restart", "reset-failed") and not _NAME.fullmatch(target):
        raise LabToolError("Informe em 'target' o nome do serviço (ex.: nginx.service).")
    if playbook == "updates":
        return {"host": host, "playbook": playbook, "title": "aplicar as atualizações pendentes (apt)",
                "steps": [["apt-get", "update"],
                          ["env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "-y", "upgrade"]],
                "warning": "pode reiniciar serviços e pedir reinício do aparelho; leva alguns minutos",
                "verify": "upgradable"}
    if playbook == "restart":
        return {"host": host, "playbook": playbook, "title": f"reiniciar o serviço {target}",
                "steps": [["systemctl", "restart", target], ["systemctl", "is-active", target]],
                "warning": "o serviço fica fora do ar por alguns segundos", "verify": "failed_units"}
    if playbook == "reset-failed":
        return {"host": host, "playbook": playbook, "title": f"limpar o estado de falha de {target} (não o reinicia)",
                "steps": [["systemctl", "reset-failed", target]],
                "warning": "use para serviços que não se aplicam ao hardware (ex.: openipmi)", "verify": "failed_units"}
    if playbook == "ssh-keys-only":
        return {"host": host, "playbook": playbook, "title": "SSH só com chave (sem senha; root só por chave)",
                "steps": [["cp", "-p", _SSHD, _SSHD + ".az-backup"],
                          ["sed", "-i", "-E", r"s/^#?\s*PasswordAuthentication\s+.*/PasswordAuthentication no/", _SSHD],
                          ["sed", "-i", "-E", r"s/^#?\s*PermitRootLogin\s+.*/PermitRootLogin prohibit-password/", _SSHD],
                          ["sshd", "-t"], ["systemctl", "reload", "ssh"]],
                "warning": "quem entra neste aparelho COM SENHA (outros PCs, celular) perde o acesso; a chave do "
                           "Agente Zero continua valendo. Cópia em sshd_config.az-backup",
                "verify": "sshd"}
    raise LabToolError("Correção desconhecida. Use: updates, restart, reset-failed ou ssh-keys-only.")


def fix(host: str, playbook: str, target: str = "", on_line=None) -> dict:
    """Executa o plano passo a passo; para no primeiro passo que falhar e confere o resultado no fim."""
    plan = fix_plan(host, playbook, target)
    done = []
    for argv in plan["steps"]:
        r = node_router.execute(host, argv, confirm=lambda req: True, session_unlocked=True,
                                timeout_s=600 if playbook == "updates" else 60, wait_s=630,
                                requested_by="lab-fix", on_line=on_line)
        route = r.get("route")
        if isinstance(route, dict) and "status" not in r:
            return {"host": host, "reachable": False, "why": route.get("why", "sem rota"), "steps": done}
        ok = r.get("status") == "done"
        done.append({"cmd": " ".join(argv)[:160], "ok": ok,
                     **({} if ok else {"stderr": command_policy.redact((r.get("stderr") or r.get("stdout") or "")[-400:], 400)})})
        if not ok:
            return {"host": host, "playbook": playbook, "completed": False, "steps": done,
                    "note": "Parei no passo que falhou; os anteriores foram aplicados."}
    after = {}
    if plan["verify"] == "failed_units":
        after["failed_units"] = health(host).get("failed_units")
    else:
        a = audit(host)
        after = {"sshd": a.get("sshd"), "upgradable": a.get("upgradable"), "security_updates": a.get("security_updates")}
    return {"host": host, "playbook": playbook, "completed": True, "steps": done, "after": after}
