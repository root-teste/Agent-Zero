import io
import wave
import pytest
from core.media import speech
from core.config import settings


def sample_wav():
    stream = io.BytesIO()
    with wave.open(stream, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(22050)
        output.writeframes(b"\0\0" * 22050)
    return stream.getvalue()


def test_speech_explicit_bounded_and_not_stored(client, monkeypatch):
    seen = []
    def fake(text):
        seen.append(text)
        return sample_wav()
    monkeypatch.setattr(speech, "synthesize", fake)
    response = client.post("/speech/synthesize", json={"text": "Teste sintético", "consent": True})
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["cache-control"] == "no-store"
    assert response.content.startswith(b"RIFF")
    assert client.get("/chat/conversations").json() == []
    for body in ({"text": "x", "consent": False}, {"text": "x" * 1201, "consent": True},
                 {"text": "x", "consent": True, "voice": "remote"}):
        assert client.post("/speech/synthesize", json=body).status_code == 422
    assert seen == ["Teste sintético"]
    assert client.post("/speech/synthesize", content=b"x" * 12001).status_code == 413
    client.headers.clear()
    assert client.post("/speech/synthesize", json={"text": "x", "consent": True}).status_code == 401


def test_disabled_speech_does_not_launch_worker(client, monkeypatch):
    monkeypatch.setattr(settings, "SPEECH_ENABLED", False)
    def forbidden(*args, **kwargs):
        raise AssertionError("worker must not run")
    monkeypatch.setattr(speech.subprocess, "run", forbidden)
    assert client.post("/speech/synthesize", json={"text": "privado sintético", "consent": True}).status_code == 503


def test_speech_worker_receives_stdin_without_core_secrets(monkeypatch, tmp_path):
    python = tmp_path / "python.exe"
    model = tmp_path / "voice.onnx"
    for path in (python, model, tmp_path / "voice.onnx.json"):
        path.write_bytes(b"test")
    monkeypatch.setattr(settings, "SPEECH_ENABLED", True)
    monkeypatch.setattr(settings, "SPEECH_PYTHON", str(python))
    monkeypatch.setattr(settings, "SPEECH_MODEL", str(model))
    monkeypatch.setenv("SYSTEM_API_KEY", "synthetic-secret")
    def run(command, **kwargs):
        assert "privado" not in str(command)
        assert b"privado" in kwargs["input"]
        assert "SYSTEM_API_KEY" not in kwargs["env"]
        assert kwargs["timeout"] == 60
        return type("Result", (), {"returncode": 0, "stdout": sample_wav()})()
    monkeypatch.setattr(speech.subprocess, "run", run)
    assert speech.synthesize("privado").startswith(b"RIFF")


def test_speech_worker_failure_hidden(client, monkeypatch):
    def fail(text):
        raise speech.SpeechUnavailable("private-file-path")
    monkeypatch.setattr(speech, "synthesize", fail)
    response = client.post("/speech/synthesize", json={"text": "teste", "consent": True})
    assert response.status_code == 503 and "private-file-path" not in response.text


def test_language_routes_to_english_voice_and_rejects_unknown(client, monkeypatch):
    seen = []
    def fake(text, language="pt-BR"):
        seen.append(language)
        return sample_wav()
    monkeypatch.setattr(speech, "synthesize", fake)
    response = client.post("/speech/synthesize", json={"text": "Hello", "consent": True, "language": "en-US"})
    assert response.status_code == 200
    assert response.headers["content-language"] == "en-US"
    assert seen == ["en-US"]
    assert client.post("/speech/synthesize", json={"text": "hello", "consent": True, "language": "remote"}).status_code == 422


def test_no_portuguese_fallback_when_english_model_missing(monkeypatch):
    monkeypatch.setattr(settings, "SPEECH_ENABLED", True)
    monkeypatch.setattr(settings, "SPEECH_MODEL_EN", "")
    def forbidden(*args, **kwargs):
        raise AssertionError("Must not use another voice")
    monkeypatch.setattr(speech.subprocess, "run", forbidden)
    with pytest.raises(speech.SpeechUnavailable):
        speech.synthesize("Hello", "en-US")
