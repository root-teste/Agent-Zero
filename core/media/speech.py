"""Síntese de voz local, efémera e sem acesso ao histórico."""
import io
import json
import os
from pathlib import Path
import subprocess
import wave
from ..config import settings


class SpeechUnavailable(Exception):
    pass


def synthesize(text, language="pt-BR"):
    if not settings.SPEECH_ENABLED:
        raise SpeechUnavailable()
    python = Path(settings.SPEECH_PYTHON)
    if language not in ("pt-BR", "en-US"):
        raise SpeechUnavailable()
    selected_model = settings.SPEECH_MODEL if language == "pt-BR" else settings.SPEECH_MODEL_EN
    model = Path(selected_model)
    if not settings.SPEECH_PYTHON or not python.is_absolute() or not python.is_file():
        raise SpeechUnavailable()
    if not selected_model or not model.is_absolute() or model.suffix != ".onnx" or not model.is_file() or not Path(str(model) + ".json").is_file():
        raise SpeechUnavailable()
    if not isinstance(text, str) or not text.strip() or len(text) > 1200:
        raise SpeechUnavailable()
    env = {k: v for k, v in os.environ.items() if k.upper() in {
        "SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA"}}
    env.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    try:
        result = subprocess.run([str(python), "-I", str(Path(__file__).with_name("speech_worker.py")), str(model)],
                                input=json.dumps({"text": text}, ensure_ascii=True).encode("ascii"),
                                capture_output=True, env=env, timeout=60,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        if result.returncode or not 44 <= len(result.stdout) <= 8_000_000:
            raise SpeechUnavailable()
        with wave.open(io.BytesIO(result.stdout), "rb") as audio:
            if audio.getnchannels() != 1 or audio.getsampwidth() != 2 or not 0 < audio.getnframes() <= audio.getframerate() * 90:
                raise SpeechUnavailable()
        return result.stdout
    except (OSError, ValueError, subprocess.TimeoutExpired, wave.Error, EOFError):
        raise SpeechUnavailable() from None
