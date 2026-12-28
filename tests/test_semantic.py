"""Busca por significado: fusão com a busca por palavras, índice derivado e degradação segura."""
import os
import sqlite3
from contextlib import closing

import numpy as np
import pytest
import requests
from sqlalchemy import text

from core import database, migrations, models
from core.brain import knowledge, semantic
from core.llm import local_model
from core.config import settings

CONCEPTS = [("cópia de segurança", "backup", "perder"), ("placa de vídeo", "gpu", "rtx"), ("proxmox", "virtual")]


def fake_embed(texts, timeout=0):
    """Um eixo por conceito + um eixo comum fraco: sinônimos ficam próximos sem partilhar palavras."""
    rows = [[float(any(w in t.lower() for w in words)) for words in CONCEPTS] + [0.1] for t in texts]
    matrix = np.asarray(rows, dtype=np.float32)
    return matrix / np.linalg.norm(matrix, axis=1, keepdims=True)


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_ZERO_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "SEMANTIC_MEMORY_ENABLED", True)
    monkeypatch.setattr(settings, "LOCAL_MODEL_ENABLED", True)
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://127.0.0.1:11434")
    monkeypatch.setattr(semantic, "embed", fake_embed)
    monkeypatch.setattr(semantic, "refresh_soon", lambda: None)
    monkeypatch.setattr(semantic, "_retry_at", 0.0)
    models.Base.metadata.drop_all(database.engine)
    with database.engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS knowledge_fts"))
    migrations.initialize_schema(database.engine)
    with database.SessionLocal() as session:
        yield session


def add(db, *bodies):
    return [knowledge.remember(db, body)["id"] for body in bodies]


def test_finds_by_meaning_without_shared_words(db):
    backup, _, _ = add(db, "O backup roda todo dia às 3h.", "A RTX 3060 tem 12 GB.", "O Grafana usa a porta 3000.")
    question = "existe cópia de segurança?"
    assert not knowledge.recall(db, question, semantic=False)["items"]
    semantic.sync(db)
    out = knowledge.recall(db, question)
    assert [i["id"] for i in out["items"]] == [backup]
    assert out["search"] == "palavras + significado"


def test_item_found_by_both_searches_comes_first(db):
    _, both, _ = add(db, "Servidor reserva guarda o backup.", "A cópia de segurança do banco fica no NAS.",
                     "O banco de horas fecha dia 30.")
    semantic.sync(db)
    assert knowledge.recall(db, "cópia de segurança do banco")["items"][0]["id"] == both


def test_exact_word_match_survives_many_similar_items(db):
    add(db, *[f"O backup número {i} terminou." for i in range(30)])
    exact = add(db, "O hp7550 fica no corredor.")[0]
    semantic.sync(db)
    ids = [i["id"] for i in knowledge.recall(db, "cópia de segurança hp7550", k=6)["items"]]
    assert exact in ids and len(ids) == 6


def test_common_words_do_not_match(db):
    add(db, "O Grafana é o painel que mostra como está a rede.")
    for semantic_search in (False, True):
        assert not knowledge.recall(db, "como é que está?", semantic=semantic_search)["items"]


def test_word_match_about_another_subject_is_dropped(db):
    giro, backup = add(db, "A capital de giro cobre a placa de vídeo nova.", "O backup da capital roda às 3h.")
    question = "backup da capital"
    # Sem vetores ainda, vale o acerto por palavra; com eles, só fica o que trata do assunto.
    assert {i["id"] for i in knowledge.recall(db, question)["items"]} == {giro, backup}
    semantic.sync(db)
    assert [i["id"] for i in knowledge.recall(db, question)["items"]] == [backup]


def test_identifier_with_digits_is_kept_even_when_text_is_about_something_else(db):
    item = add(db, "A placa de vídeo nova foi para o hp7550.")[0]
    semantic.sync(db)
    assert [i["id"] for i in knowledge.recall(db, "backup do hp7550")["items"]] == [item]


@pytest.mark.parametrize("question", ["backup do Grafana", "backup do grafana"])
def test_proper_name_is_kept_in_any_case(db, question):
    item = add(db, "Placa de vídeo: usada por Jellyfin, Grafana e Immich.")[0]
    semantic.sync(db)
    assert [i["id"] for i in knowledge.recall(db, question)["items"]] == [item]


def test_name_seen_only_at_sentence_start_is_kept(db):
    item = add(db, "Cryptomator: cofre usado com a placa de vídeo antiga.")[0]
    semantic.sync(db)
    assert [i["id"] for i in knowledge.recall(db, "backup do cryptomator")["items"]] == [item]


def test_common_noun_is_not_a_name(db):
    add(db, "Capital de giro cobre a placa de vídeo.", "A capital de giro da RTX é revista em janeiro.")
    semantic.sync(db)
    assert not knowledge._is_name(db, "capital")
    assert not knowledge.recall(db, "backup da capital")["items"]


def test_disabled_keeps_word_search_and_never_calls_model(db, monkeypatch):
    add(db, "O Grafana usa a porta 3000.")
    monkeypatch.setattr(settings, "SEMANTIC_MEMORY_ENABLED", False)
    monkeypatch.setattr(semantic, "embed", lambda *a, **k: pytest.fail("não devia chamar o modelo"))
    out = knowledge.recall(db, "porta grafana")
    assert len(out["items"]) == 1 and out["search"] == "palavras"
    assert not semantic.index_path().exists()


def test_model_failure_falls_back_and_pauses(db, monkeypatch):
    add(db, "O Grafana usa a porta 3000.")
    semantic.sync(db)
    calls = []

    def broken(*a, **k):
        calls.append(1)
        raise local_model.ModelUnavailable("fora")
    monkeypatch.setattr(semantic, "embed", broken)
    for _ in range(3):
        out = knowledge.recall(db, "porta grafana")
        assert len(out["items"]) == 1 and out["search"] == "palavras"
    assert len(calls) == 1


def test_corrupt_index_falls_back(db):
    add(db, "O Grafana usa a porta 3000.")
    semantic.index_path().write_bytes(b"isto nao e um banco sqlite" * 50)
    assert knowledge.recall(db, "porta grafana")["search"] == "palavras"


def test_sync_is_incremental_and_follows_edits_and_deletions(db):
    first, second = add(db, "O backup roda às 3h.", "A RTX 3060 tem 12 GB.")
    assert semantic.sync(db, limit=1) == {"items": 2, "indexed_now": 1, "missing": 1, "removed": 0}
    assert semantic.sync(db)["indexed_now"] == 1
    assert semantic.sync(db)["indexed_now"] == 0
    db.get(models.KnowledgeItem, first).text = "O Proxmox fica na sala."
    db.commit()
    # Vetor de um texto antigo não vale, mesmo antes de reindexar.
    assert not knowledge.recall(db, "cópia de segurança")["items"]
    knowledge.forget(db, second)
    assert not knowledge.recall(db, "placa de vídeo")["items"]
    out = semantic.sync(db)
    assert out["indexed_now"] == 1 and out["removed"] == 1
    assert knowledge.recall(db, "máquina virtual")["items"][0]["id"] == first


def test_changing_model_requires_new_vectors(db, monkeypatch):
    add(db, "O backup roda às 3h.")
    semantic.sync(db)
    monkeypatch.setattr(settings, "OLLAMA_EMBED_MODEL", "outro-modelo")
    assert not knowledge.recall(db, "cópia de segurança")["items"]
    assert semantic.status(db)["missing"] == 1


def test_background_pass_indexes_and_releases(db):
    add(db, "O backup roda às 3h.")
    assert semantic._lock.acquire(blocking=False)
    semantic._background()
    assert semantic.status(db)["missing"] == 0
    assert semantic._lock.acquire(blocking=False)
    semantic._lock.release()


@pytest.mark.skipif(os.name == "nt", reason="permissões POSIX")
def test_index_is_private_and_has_no_text(db):
    add(db, "O backup roda às 3h.")
    semantic.sync(db)
    assert semantic.index_path().stat().st_mode & 0o077 == 0
    with closing(sqlite3.connect(semantic.index_path())) as conn:
        assert [r[1] for r in conn.execute("PRAGMA table_info(vectors)")] == ["model", "item_id", "text_hash", "vector"]
    assert "backup".encode() not in semantic.index_path().read_bytes()


# --- adaptador do Ollama -----------------------------------------------------
class Reply:
    def __init__(self, body, code=200):
        self.body, self.status_code = body, code

    def json(self):
        return self.body


@pytest.fixture
def ollama(monkeypatch):
    monkeypatch.setattr(settings, "LOCAL_MODEL_ENABLED", True)
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://127.0.0.1:11434")
    state = {"reply": Reply({"embeddings": [[3.0, 4.0]]}), "sent": []}

    def post(self, url, **kwargs):
        state["sent"].append((url, kwargs, self.trust_env))
        return state["reply"]
    monkeypatch.setattr(requests.Session, "post", post)
    return state


def test_embed_is_local_normalized_and_on_cpu(ollama):
    assert np.allclose(semantic.embed(["oi"]), [[0.6, 0.8]])
    url, kwargs, trust_env = ollama["sent"][0]
    assert url == "http://127.0.0.1:11434/api/embed" and trust_env is False and kwargs["allow_redirects"] is False
    assert kwargs["json"]["options"] == {"num_gpu": 0}


@pytest.mark.parametrize("reply", [Reply({}, 404), Reply({}), Reply({"embeddings": []}), Reply({"embeddings": [[0, 0]]}),
                                   Reply({"embeddings": [[1.0], [2.0]]}), Reply({"embeddings": [["x"]]})])
def test_embed_rejects_bad_replies(ollama, reply):
    ollama["reply"] = reply
    with pytest.raises(local_model.ModelUnavailable):
        semantic.embed(["oi"])


def test_embed_refuses_remote_endpoint_and_cloud_model(ollama, monkeypatch):
    monkeypatch.setattr(settings, "OLLAMA_EMBED_MODEL", "algo-cloud")
    with pytest.raises(local_model.ModelUnavailable):
        semantic.embed(["oi"])
    monkeypatch.setattr(settings, "OLLAMA_EMBED_MODEL", "bge-m3")
    monkeypatch.setattr(settings, "OLLAMA_URL", "http://10.20.0.109:11434")
    with pytest.raises(local_model.ModelUnavailable):
        semantic.embed(["oi"])
    assert not ollama["sent"]
