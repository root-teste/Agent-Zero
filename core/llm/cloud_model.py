"""Modelo na nuvem via 9Router (OpenAI-compatível). Só usado quando o usuário liga /nuvem.

- Chave: NINEROUTER_API_KEY no .env ou no cofre local (core.lab.lab_keys; nunca no código).
- URL: NINEROUTER_URL (padrão http://10.20.0.90:20128/v1); modelo NINEROUTER_MODEL.
- Antes de enviar, o texto passa por redação de segredos. Imagens NUNCA são enviadas.
"""
from __future__ import annotations

import os

import requests

from ..guard import command_policy
from ..lab import lab_keys


class CloudUnavailable(Exception):
    pass


def configured() -> bool:
    return bool(lab_keys.get("NINEROUTER_API_KEY"))


def default_model() -> str:
    return os.getenv("NINEROUTER_MODEL", "gemini/gemini-3.6-flash")


def chat(messages: list[dict], model: str | None = None, json_mode: bool = False, timeout: int = 120):
    key = lab_keys.get("NINEROUTER_API_KEY")
    if not key:
        raise CloudUnavailable("Defina NINEROUTER_API_KEY no .env ou no cofre (python -m core.lab.lab_keys set NINEROUTER_API_KEY).")
    url = os.getenv("NINEROUTER_URL", "http://10.20.0.90:20128/v1").rstrip("/") + "/chat/completions"
    clean = [{"role": m["role"], "content": command_policy.redact(str(m.get("content", "")), 60_000)}
             for m in messages]  # sem "images"
    body = {"model": model or default_model(), "messages": clean, "temperature": 0.2}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    try:
        with requests.Session() as s:
            s.trust_env = False
            r = s.post(url, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=(5, timeout),
                       allow_redirects=False)
    except requests.RequestException as exc:
        raise CloudUnavailable("9Router inacessível.") from exc
    if r.status_code == 400 and json_mode:
        return chat(messages, model, json_mode=False, timeout=timeout)  # gateway sem response_format
    if r.status_code != 200:
        raise CloudUnavailable(f"9Router respondeu {r.status_code}.")
    try:
        data = r.json()
        return data["choices"][0]["message"]["content"] or "", data.get("model", body["model"])
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise CloudUnavailable("Resposta inesperada do 9Router.") from exc
