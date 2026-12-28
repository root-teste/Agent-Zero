import pytest
from core.media import speech_language, speech
from core.integrations import http_client
from pathlib import Path
from test_speech import sample_wav


@pytest.mark.parametrize("text,expected", [
    ("Hello! I can help you organize your tasks and review the laboratory results.", "en-US"),
    ("Olá! Posso ajudar você a organizar suas tarefas e revisar os resultados do laboratório.", "pt-BR"),
    ("Hello!", "en-US"), ("Thank you.", "en-US"), ("391", "pt-BR"),
    ("O backup protege seus arquivos.\n```\nprint('Hello world! This code is written in English.')\n```", "pt-BR"),
])
def test_offline_detection(text, expected):
    assert speech_language.resolve(text) == expected
    assert speech_language.resolve(text) == expected


def test_manual_override():
    assert speech_language.resolve("Hello!", "pt-BR") == "pt-BR"
    assert speech_language.resolve("Olá!", "en-US") == "en-US"
    with pytest.raises(ValueError):
        speech_language.resolve("Olá!", "pt-PT")


def test_api_default_auto_follows_response_language(client, monkeypatch):
    selected = []
    def fake(text, language="pt-BR"):
        selected.append(language)
        return sample_wav()
    monkeypatch.setattr(speech, "synthesize", fake)
    for text, expected in [("Hello, I am ready to help you review the results.", "en-US"),
                           ("Olá, estou pronto para ajudar você a revisar os resultados.", "pt-BR")]:
        response = client.post("/speech/synthesize", json={"text": text, "consent": True})
        assert response.status_code == 200
        assert response.headers["content-language"] == expected
    assert selected == ["en-US", "pt-BR"]
