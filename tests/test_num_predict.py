from core.llm import local_model
from core.config import settings


def test_num_predict_configuravel(monkeypatch):
    monkeypatch.setattr(settings, "OLLAMA_REASONING", False)
    monkeypatch.setattr(settings, "OLLAMA_NUM_PREDICT", 4096)
    body = local_model._payload([{"role": "user", "content": "oi"}], "m", False, False)
    assert body["options"]["num_predict"] == 4096


def test_num_predict_com_raciocinio_nunca_menor_que_4096(monkeypatch):
    monkeypatch.setattr(settings, "OLLAMA_NUM_PREDICT", 1024)
    body = local_model._payload([{"role": "user", "content": "oi"}], "m", False, False, reasoning_override=True)
    assert body["options"]["num_predict"] == 4096


def test_orcamento_da_tarefa_prevalece(monkeypatch):
    monkeypatch.setattr(settings, "OLLAMA_NUM_PREDICT", 4096)
    with local_model.output_tokens(512):
        body = local_model._payload([{"role": "user", "content": "oi"}], "m", False, False, reasoning_override=False)
    assert body["options"]["num_predict"] == 512
