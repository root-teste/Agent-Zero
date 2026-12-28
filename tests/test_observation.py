import base64
import io
import wave
import pytest
from PIL import Image
from core.media import observation
from core.llm import local_model
from core.config import settings


def image_bytes():
    data = io.BytesIO()
    Image.new("RGB", (64, 32), "white").save(data, "PNG")
    return data.getvalue()


def wav_bytes(seconds=1):
    data = io.BytesIO()
    with wave.open(data, "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\0\0" * 16000 * seconds)
    return data.getvalue()


def payload(kind, raw):
    return {"kind": kind, "consent": True, "media_base64": base64.b64encode(raw).decode()}


def test_image_is_explicit_and_has_no_history(client, monkeypatch):
    monkeypatch.setattr(settings, "OBSERVATION_ENABLED", True)
    captured = []
    def fake_chat(messages):
        captured.extend(messages)
        return "Imagem sintética", "local-test"
    monkeypatch.setattr(local_model, "chat", fake_chat)
    response = client.post("/observation/analyze", json=payload("image", image_bytes()))
    assert response.status_code == 200
    assert response.json()["persisted"] is False
    assert len(captured) == 2 and "images" in captured[1]
    assert client.get("/chat/conversations").json() == []
    for patch in ({"consent": False}, {"consent": None}, {"kind": "screen_live"}, {"extra": "secret"}):
        body = payload("image", image_bytes()) | patch
        assert client.post("/observation/analyze", json=body).status_code == 422


def test_disabled_auth_and_invalid_media(client, monkeypatch):
    monkeypatch.setattr(settings, "OBSERVATION_ENABLED", False)
    assert client.post("/observation/analyze", json=payload("image", image_bytes())).status_code == 503
    monkeypatch.setattr(settings, "OBSERVATION_ENABLED", True)
    for raw in (b"not an image", b"<svg/>"):
        assert client.post("/observation/analyze", json=payload("image", raw)).status_code == 422
    assert client.post("/observation/analyze", content=b"x" * 8_400_001).status_code == 413
    client.headers.clear()
    assert client.post("/observation/analyze", json=payload("image", image_bytes())).status_code == 401


def test_audio_validation_and_missing_worker(client, monkeypatch):
    assert observation.validate_wav(wav_bytes()).startswith(b"RIFF")
    with pytest.raises(observation.InvalidMedia):
        observation.validate_wav(wav_bytes(31))
    with pytest.raises(observation.InvalidMedia):
        observation.validate_wav(wav_bytes()[:-20])
    monkeypatch.setattr(settings, "OBSERVATION_ENABLED", True)
    monkeypatch.setattr(settings, "OBSERVATION_WHISPER_PYTHON", "")
    assert client.post("/observation/analyze", json=payload("audio", wav_bytes())).status_code == 503


def test_transcription_failure_is_generic(client, monkeypatch):
    monkeypatch.setattr(settings, "OBSERVATION_ENABLED", True)
    def fail(raw):
        raise observation.AudioUnavailable("private-path")
    monkeypatch.setattr(observation, "transcribe", fail)
    response = client.post("/observation/analyze", json=payload("audio", wav_bytes()))
    assert response.status_code == 503 and "private-path" not in response.text


def test_audio_language_is_explicit_and_validated(client, monkeypatch):
    monkeypatch.setattr(settings, "OBSERVATION_ENABLED", True)
    seen = []
    def fake(raw, language="auto"):
        seen.append(language)
        return {"text": "Hello", "detected_language": "en"}
    monkeypatch.setattr(observation, "transcribe", fake)
    body = payload("audio", wav_bytes()) | {"audio_language": "en"}
    response = client.post("/observation/analyze", json=body)
    assert response.status_code == 200 and response.json()["detected_language"] == "en"
    assert seen == ["en"]
    assert client.post("/observation/analyze", json=body | {"audio_language": "unknown"}).status_code == 422
