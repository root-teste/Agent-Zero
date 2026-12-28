"""Memória de rede persistente — o inventário estruturado que qualquer modelo lê ao "acordar".

Semeado de <SECOND_BRAIN_ROOT>/90-Config/ativos.json (fonte canônica, local_only).
É leitura sobre a rede: NÃO escaneia nada ao carregar. A varredura ativa é uma ação
separada e explícita (ver network_tools / ferramenta pentest). Este módulo só lê o
inventário, persiste uma cópia normalizada em network.sqlite (na pasta de dados do
Agente Zero) e deriva dicas de acesso por host — para que a troca de modelo da API
nunca "esqueça" as rotas já conhecidas.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from ..config import settings
from ..runtime_paths import data_directory


class NetworkMemoryUnavailable(Exception):
    pass


def _db_path() -> Path:
    base = data_directory()
    base.mkdir(parents=True, exist_ok=True)
    return base / "network.sqlite"


def _ativos_path() -> Path | None:
    """Caminho do ativos.json dentro do segundo cérebro, validado contra traversal."""
    if not settings.SECOND_BRAIN_ROOT:
        return None
    base = Path(settings.SECOND_BRAIN_ROOT).resolve()
    target = (base / "90-Config" / "ativos.json").resolve()
    if not target.is_relative_to(base) or not target.is_file():
        return None
    return target


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS network_assets (
            id          TEXT PRIMARY KEY,
            nome        TEXT,
            categoria   TEXT,
            so          TEXT,
            ip          TEXT,
            mac         TEXT,
            estado      TEXT,
            host        TEXT,
            dono        TEXT,
            local       TEXT,
            tailscale_ip TEXT,
            ssh_porta   INTEGER,
            servicos    TEXT,   -- JSON array
            access_hints TEXT,  -- JSON array (derivado)
            raw         TEXT,   -- JSON do ativo completo
            source      TEXT,
            updated_at  TEXT
        );
        CREATE TABLE IF NOT EXISTS network_meta (
            key   TEXT PRIMARY KEY,
            value TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_assets_ip ON network_assets(ip);
        CREATE INDEX IF NOT EXISTS idx_assets_estado ON network_assets(estado);
        """
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Derivação de dicas de acesso (sem segredos — credenciais ficam no Vaultwarden)
# ---------------------------------------------------------------------------
_SERVICE_RE = re.compile(r"^(?P<name>.*?)[:\s]*\(?(?:[\d.]+:)?(?P<port>\d{2,5})(?:/\d{2,5})*\)?\s*$")


def _parse_service(service: str) -> dict | None:
    """'Vaultwarden:8082' -> {name, ports:['8082']}. Porta(s) só do grupo DEPOIS dos dois-pontos
    ('Nginx:80/81/443' -> ['80','81','443']); número solto no nome (versão 'Wazuh 4.14.7',
    modelo 'RTX 3060') NÃO vira porta."""
    s = service.strip()
    m = re.search(r":(\d{2,5}(?:/\d{2,5})*)", s)
    ports = m.group(1).split("/") if m else []
    name = re.split(r"[:(]", s)[0].strip()
    name = re.sub(r"\s+[\d.]+$", "", name).strip() or name  # tira versão solta no fim do nome
    if not name:
        return None
    return {"name": name, "ports": ports, "raw": service}


def access_hints(asset: dict) -> list[str]:
    """Rotas de acesso legíveis, derivadas do SO + serviços. Credenciais: Vaultwarden."""
    hints: list[str] = []
    ip = asset.get("ip")
    so = (asset.get("so") or "").lower()
    ts = asset.get("tailscale_ip")
    ssh_porta = asset.get("ssh_porta")

    if asset.get("estado") in ("parada", "offline_relatado", "em_planejamento"):
        hints.append(f"ESTADO: {asset.get('estado')} — pode não responder.")

    if not ip and not ts:
        hints.append("Sem IP registrado no inventário.")

    if "proxmox" in so:
        hints.append(f"Web Proxmox: https://{ip}:8006 (credencial no Vaultwarden).")
    if "windows" in so:
        hints.append(f"RDP/SMB em {ip}. GPU/Ollama/Whisper local se for o desktop.")
    if any(k in so for k in ("debian", "linux", "parrot", "ubuntu")):
        porta = f" -p {ssh_porta}" if ssh_porta else ""
        hints.append(f"SSH{porta} para {ip} (usuário/chave no Vaultwarden).")
    if "android" in so:
        porta = ssh_porta or 8022
        hints.append(f"SSH -p {porta} para {ip} (Termux/SSHelper).")

    for svc in asset.get("servicos") or []:
        parsed = _parse_service(svc) if isinstance(svc, str) else None
        if not parsed:
            continue
        ports = parsed["ports"]
        if ip and len(ports) == 1:
            hints.append(f"{parsed['name']}: http://{ip}:{ports[0]}")
        elif ip and len(ports) > 1:
            hints.append(f"{parsed['name']}: {ip} portas {'/'.join(ports)}")
        elif ip:
            hints.append(f"{parsed['name']} (em {ip}, porta no inventário)")

    if ts:
        hints.append(f"Via Tailscale: {ts} (acesso remoto).")

    return hints


# ---------------------------------------------------------------------------
# Semear / consultar
# ---------------------------------------------------------------------------
def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def seed_from_inventory(force: bool = False) -> dict:
    """Carrega o ativos.json no store. Idempotente: pula se o hash não mudou (salvo force)."""
    path = _ativos_path()
    if path is None:
        raise NetworkMemoryUnavailable(
            "ativos.json não encontrado (configure SECOND_BRAIN_ROOT e 90-Config/ativos.json)."
        )
    data_bytes = path.read_bytes()
    source_hash = hashlib.sha256(data_bytes).hexdigest()
    inventory = json.loads(data_bytes.decode("utf-8"))

    conn = _connect()
    try:
        ensure_schema(conn)
        prev = conn.execute(
            "SELECT value FROM network_meta WHERE key='source_hash'"
        ).fetchone()
        if prev and prev["value"] == source_hash and not force:
            count = conn.execute("SELECT COUNT(*) AS c FROM network_assets").fetchone()["c"]
            return {"seeded": False, "reason": "inventário inalterado", "assets": count,
                    "source_hash": source_hash}

        assets = inventory.get("ativos", [])
        for asset in assets:
            servicos = asset.get("servicos") or asset.get("servicos_previstos") or []
            row = {
                "id": asset.get("id") or asset.get("nome") or asset.get("ip"),
                "nome": asset.get("nome"),
                "categoria": asset.get("categoria"),
                "so": asset.get("so"),
                "ip": asset.get("ip"),
                "mac": asset.get("mac"),
                "estado": asset.get("estado"),
                "host": asset.get("host"),
                "dono": asset.get("dono"),
                "local": asset.get("local"),
                "tailscale_ip": asset.get("tailscale_ip"),
                "ssh_porta": asset.get("ssh_porta"),
                "servicos": json.dumps(servicos, ensure_ascii=False),
                "access_hints": json.dumps(
                    access_hints({**asset, "servicos": servicos}), ensure_ascii=False
                ),
                "raw": json.dumps(asset, ensure_ascii=False),
                "source": "ativos.json",
                "updated_at": _now(),
            }
            conn.execute(
                """
                INSERT INTO network_assets
                  (id,nome,categoria,so,ip,mac,estado,host,dono,local,tailscale_ip,
                   ssh_porta,servicos,access_hints,raw,source,updated_at)
                VALUES
                  (:id,:nome,:categoria,:so,:ip,:mac,:estado,:host,:dono,:local,:tailscale_ip,
                   :ssh_porta,:servicos,:access_hints,:raw,:source,:updated_at)
                ON CONFLICT(id) DO UPDATE SET
                  nome=excluded.nome, categoria=excluded.categoria, so=excluded.so,
                  ip=excluded.ip, mac=excluded.mac, estado=excluded.estado, host=excluded.host,
                  dono=excluded.dono, local=excluded.local, tailscale_ip=excluded.tailscale_ip,
                  ssh_porta=excluded.ssh_porta, servicos=excluded.servicos,
                  access_hints=excluded.access_hints, raw=excluded.raw,
                  source=excluded.source, updated_at=excluded.updated_at
                """,
                row,
            )

        rede = inventory.get("rede", {})
        for key, value in {
            "source_hash": source_hash,
            "seeded_at": _now(),
            "cidr": rede.get("cidr"),
            "gateway": rede.get("gateway"),
            "inventory_updated": inventory.get("updated"),
        }.items():
            conn.execute(
                "INSERT INTO network_meta(key,value) VALUES(?,?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value),
            )
        conn.commit()
        return {"seeded": True, "assets": len(assets), "source_hash": source_hash,
                "cidr": rede.get("cidr")}
    finally:
        conn.close()


def _row_to_asset(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "nome": row["nome"], "categoria": row["categoria"],
        "so": row["so"], "ip": row["ip"], "mac": row["mac"], "estado": row["estado"],
        "host": row["host"], "dono": row["dono"], "local": row["local"],
        "tailscale_ip": row["tailscale_ip"], "ssh_porta": row["ssh_porta"],
        "servicos": json.loads(row["servicos"] or "[]"),
        "access_hints": json.loads(row["access_hints"] or "[]"),
        "updated_at": row["updated_at"],
    }


def _ensure_seeded(conn: sqlite3.Connection) -> None:
    ensure_schema(conn)
    has = conn.execute("SELECT COUNT(*) AS c FROM network_assets").fetchone()["c"]
    if not has:
        conn.close()
        seed_from_inventory()


def inventory(estado: str | None = None, categoria: str | None = None) -> dict:
    """Lista o inventário carregado. Não escaneia — só lê o que já está em memória."""
    try:
        with closing(_connect()) as seed_conn:
            _ensure_seeded(seed_conn)
    except NetworkMemoryUnavailable as exc:
        return {"available": False, "error": str(exc)}
    except sqlite3.Error:
        return {"available": False, "error": "Memória de rede indisponível."}
    try:
        with closing(_connect()) as conn:
            ensure_schema(conn)
            sql = "SELECT * FROM network_assets"
            clauses, params = [], []
            if estado:
                clauses.append("estado = ?")
                params.append(estado)
            if categoria:
                clauses.append("categoria = ?")
                params.append(categoria)
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY ip IS NULL, ip"
            rows = conn.execute(sql, params).fetchall()
            meta = {r["key"]: r["value"] for r in conn.execute("SELECT key,value FROM network_meta")}
            return {
                "available": True,
                "cidr": meta.get("cidr"),
                "gateway": meta.get("gateway"),
                "seeded_at": meta.get("seeded_at"),
                "count": len(rows),
                "assets": [_row_to_asset(r) for r in rows],
            }
    except sqlite3.Error:
        return {"available": False, "error": "Memória de rede indisponível."}


def route(host: str) -> dict:
    """Como acessar um host: resolve por id, nome (parcial) ou IP e devolve dicas de acesso."""
    needle = (host or "").strip()
    if not needle:
        return {"available": False, "error": "Informe host (id, nome ou IP)."}
    try:
        with closing(_connect()) as seed_conn:
            _ensure_seeded(seed_conn)
    except NetworkMemoryUnavailable as exc:
        return {"available": False, "error": str(exc)}
    except sqlite3.Error:
        return {"available": False, "error": "Memória de rede indisponível."}
    try:
        with closing(_connect()) as conn:
            ensure_schema(conn)
            rows = conn.execute(
                """
                SELECT * FROM network_assets
                WHERE id = ?1 OR ip = ?1
                   OR lower(nome) LIKE '%' || lower(?1) || '%'
                   OR lower(id)   LIKE '%' || lower(?1) || '%'
                """,
                (needle,),
            ).fetchall()
            if not rows:
                return {"available": True, "found": False, "host": needle,
                        "hint": "Não está no inventário. Rode uma varredura explícita para descobrir."}
            if len(rows) > 1:
                return {"available": True, "found": True, "ambiguous": True, "host": needle,
                        "candidates": [{"id": r["id"], "nome": r["nome"], "ip": r["ip"]} for r in rows]}
            asset = _row_to_asset(rows[0])
            return {"available": True, "found": True, "host": needle, "asset": asset,
                    "access_hints": asset["access_hints"]}
    except sqlite3.Error:
        return {"available": False, "error": "Memória de rede indisponível."}


def render_access_skill() -> str:
    """Gera o corpo da skill 'home-lab-access' (Markdown) a partir do inventário carregado."""
    inv = inventory()
    if not inv.get("available"):
        return f"<!-- inventário indisponível: {inv.get('error')} -->"
    lines = [
        "# Acesso ao home-lab",
        "",
        f"Rede `{inv.get('cidr')}` · gateway `{inv.get('gateway')}` · "
        f"atualizado em {inv.get('seeded_at')}.",
        "",
        "Credenciais **não** ficam aqui — estão no Vaultwarden (.109:8082). "
        "Esta referência diz **como chegar** em cada host.",
        "",
    ]
    for a in inv["assets"]:
        header = f"## {a['nome'] or a['id']}"
        meta = " · ".join(
            x for x in [a.get("ip"), a.get("so"), a.get("estado")] if x
        )
        lines.append(header)
        if meta:
            lines.append(f"`{meta}`")
        for hint in a["access_hints"]:
            lines.append(f"- {hint}")
        lines.append("")
    return "\n".join(lines)
