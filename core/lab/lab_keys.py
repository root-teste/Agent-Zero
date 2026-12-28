"""Chaves de serviços do lab (Paperclip, 9Router): do .env ou do cofre do sistema.

Ordem de leitura: variável de ambiente (.env) → cofre local (Secret Service/KWallet,
item "agent-zero/lab_keys"). O valor nunca é impresso, logado nem gravado em disco pelo projeto.

Uso (o operador gera a chave no serviço e cadastra aqui):
    python -m core.lab.lab_keys status
    python -m core.lab.lab_keys set PAPERCLIP_API_KEY      # pede o valor sem eco
    python -m core.lab.lab_keys remove NINEROUTER_API_KEY
    python -m core.lab.lab_keys test                       # só leitura: confere as rotas
"""
from __future__ import annotations

import getpass
import os
import sys

from ..guard import private_connections

NAMES = ("PAPERCLIP_API_KEY", "NINEROUTER_API_KEY", "PORTAL_TRANSPARENCIA_KEY", "INSTAGRAM_TOKEN",
         "GOOGLE_VISION_KEY")
_VAULT = "lab_keys"


def _check(name: str) -> None:
    if name not in NAMES:
        raise ValueError("Chave desconhecida: use " + " ou ".join(NAMES) + ".")


def _vault() -> dict:
    try:
        return private_connections.load(_VAULT)
    except private_connections.ConnectionUnavailable:
        return {}


def get(name: str) -> str:
    """Valor da chave ou "" se não houver; .env tem prioridade sobre o cofre."""
    _check(name)
    value = os.getenv(name, "").strip()
    if value:
        return value
    stored = _vault().get(name)
    return stored.strip() if isinstance(stored, str) else ""


def source(name: str) -> str | None:
    """De onde a chave vem: "env", "cofre" ou None. Nunca o valor."""
    _check(name)
    if os.getenv(name, "").strip():
        return "env"
    stored = _vault().get(name)
    return "cofre" if isinstance(stored, str) and stored.strip() else None


def save(name: str, value: str) -> None:
    _check(name)
    value = (value or "").strip()
    if not value or len(value) > 512 or any(c.isspace() for c in value):
        raise ValueError("Valor de chave inválido.")
    current = {k: v for k, v in _vault().items() if k in NAMES}
    current[name] = value
    private_connections.save(_VAULT, current)


def remove(name: str) -> bool:
    _check(name)
    current = {k: v for k, v in _vault().items() if k in NAMES}
    if name not in current:
        return False
    del current[name]
    private_connections.save(_VAULT, current)
    return True


def _probe(url: str, key: str) -> str:
    import requests
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    try:
        with requests.Session() as s:
            s.trust_env = False
            r = s.get(url, headers=headers, timeout=(5, 15), allow_redirects=False)
    except requests.RequestException:
        return "inacessível"
    meaning = {200: "ok", 401: "recusada (401: chave ausente ou inválida)",
               403: "sem permissão (403)", 404: "rota não encontrada (404)"}
    return meaning.get(r.status_code, f"HTTP {r.status_code}")


def test() -> dict:
    """Confere as duas rotas só com GET (nada é criado nem enviado a modelo)."""
    router = os.getenv("NINEROUTER_URL", "http://10.20.0.90:20128/v1").rstrip("/")
    if not router.endswith("/v1"):
        router += "/v1"
    paperclip = os.getenv("PAPERCLIP_URL", "http://10.20.0.109:3100").rstrip("/")
    company = os.getenv("PAPERCLIP_COMPANY_ID", "")
    pc_path = f"/api/companies/{company}/agents" if company else "/api/companies"
    return {
        "NINEROUTER_API_KEY": {"origem": source("NINEROUTER_API_KEY"),
                               "rota": router + "/models",
                               "resultado": _probe(router + "/models", get("NINEROUTER_API_KEY"))},
        "PAPERCLIP_API_KEY": {"origem": source("PAPERCLIP_API_KEY"),
                              "rota": paperclip + pc_path,
                              "resultado": _probe(paperclip + pc_path, get("PAPERCLIP_API_KEY"))},
    }


def _main(argv: list[str]) -> int:
    from dotenv import load_dotenv
    from ..config import ROOT
    load_dotenv(ROOT / ".env")
    cmd = argv[0] if argv else "status"
    try:
        if cmd == "status":
            for name in NAMES:
                print(f"{name}: {source(name) or 'não definida'}")
        elif cmd == "set" and len(argv) == 2:
            save(argv[1], getpass.getpass(f"{argv[1]} (não aparece na tela): "))
            print(f"{argv[1]} gravada no cofre local.")
            if os.getenv(argv[1], "").strip():
                print("Atenção: o .env também define essa chave e tem prioridade.")
        elif cmd == "remove" and len(argv) == 2:
            print("removida do cofre" if remove(argv[1]) else "não estava no cofre")
        elif cmd == "test":
            for name, info in test().items():
                print(f"{name} [{info['origem'] or 'sem chave'}] {info['rota']} → {info['resultado']}")
        else:
            print(__doc__)
            return 2
    except (ValueError, private_connections.ConnectionUnavailable) as exc:
        print(f"Erro: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
