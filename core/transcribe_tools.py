"""Transcrição sob demanda — tool do Agente Zero que REUSA o motor Whisper já existente
(`observation.transcribe` → faster-whisper large-v3-turbo via OBSERVATION_WHISPER_PYTHON).

Não baixa nada: o modelo já está na máquina (o pipeline do HiDock usa). A tool só pega um
arquivo de áudio de uma pasta-dropzone segura e manda transcrever localmente. Processamento
100% local; nada sai da máquina.
"""
from __future__ import annotations

import os
from pathlib import Path

from . import observation
from .runtime_paths import data_directory

_ALLOWED_SUFFIXES = {".wav"}  # ffmpeg não está no PATH; mp3/outros ficam p/ quando houver conversor.


def dropzone() -> Path:
    """Pasta onde se deixam os áudios a transcrever (padrão: <dados>/transcribe)."""
    configured = os.getenv("MCP_TRANSCRIBE_DIR")
    base = Path(configured).expanduser().resolve() if configured else (data_directory() / "transcribe")
    base.mkdir(parents=True, exist_ok=True)
    return base


def list_audio() -> dict:
    """Lista os áudios disponíveis na dropzone de transcrição."""
    dz = dropzone()
    files = sorted(p.name for p in dz.glob("*") if p.is_file() and p.suffix.lower() in _ALLOWED_SUFFIXES)
    return {"available": True, "dropzone": str(dz), "count": len(files), "files": files,
            "note": "Coloque .wav (16 bit) aqui e chame speech.transcribe com o nome do arquivo."}


def transcribe(filename: str, language: str = "auto") -> dict:
    """Transcreve um áudio da dropzone. language: auto|pt|en. Local, não persiste."""
    dz = dropzone()
    name = (filename or "").strip()
    if not name:
        return {"available": False, "error": "Informe o nome do arquivo (veja speech.transcribe.list)."}
    target = (dz / name).resolve()
    # Segurança: só dentro da dropzone (sem path traversal).
    if not target.is_relative_to(dz) or not target.is_file():
        return {"available": False, "error": "Arquivo não encontrado na dropzone.", "dropzone": str(dz)}
    if target.suffix.lower() not in _ALLOWED_SUFFIXES:
        return {"available": False, "error": "Só .wav por ora (sem ffmpeg para converter mp3/outros)."}
    if language not in ("auto", "pt", "en"):
        language = "auto"
    try:
        result = observation.transcribe(target.read_bytes(), language=language)
        return {"available": True, "file": name, **result}
    except observation.InvalidMedia as exc:
        return {"available": False, "error": f"Áudio inválido (use WAV PCM 16 bit): {exc}"}
    except observation.AudioUnavailable as exc:
        return {"available": False, "error": f"Motor de transcrição indisponível: {exc}"}
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "error": f"Falha na transcrição: {type(exc).__name__}"}
