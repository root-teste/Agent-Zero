"""Estudo do segundo cérebro: caminho completo, sem reestudo, datas, tags, exclusões e IDs."""
import json

import pytest
from sqlalchemy import text

from core.brain import brain_study, knowledge
from core import database, migrations, models
from core.toolbox import file_tools
from core.config import settings


@pytest.fixture
def db():
    models.Base.metadata.drop_all(database.engine)
    with database.engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS knowledge_fts"))
    migrations.initialize_schema(database.engine)
    with database.SessionLocal() as session:
        yield session


@pytest.fixture()
def vault(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    (root / "00-Inbox" / "HiDock-Notes").mkdir(parents=True)
    (root / "90-Config").mkdir(parents=True)
    (root / "00-Inbox" / "Brief-2026-11-08.md").write_text("Relatório de exemplo pendente hoje. " * 20, encoding="utf-8")
    (root / "90-Config" / "Integracoes.md").write_text("Backup cifrado com GPG e KWallet. " * 20, encoding="utf-8")
    (root / "00-Inbox" / "HiDock-Notes" / "gravacao.md").write_text("Conversa gravada no HiDock. " * 20,
                                                                    encoding="utf-8")
    monkeypatch.setattr(settings, "SECOND_BRAIN_ROOT", str(root))
    monkeypatch.setenv("AGENT_FILE_ROOTS", str(root))
    monkeypatch.delenv("BRAIN_STUDY_EXCLUDE", raising=False)
    monkeypatch.delenv("BRAIN_STUDY_DEMOTE", raising=False)
    return root


def _fake_extract(monkeypatch, text="Fato estudado na nota.", tags=("Segurança", "Exemplo", "0123456789abcdef")):
    calls = []

    def fake(raw, model=None):
        calls.append(raw)
        return {"items": [{"kind": "fact", "text": text, "tags": list(tags), "importance": 4}]}
    monkeypatch.setattr(knowledge, "_extract", fake)
    return calls


def _items(db):
    return db.query(models.KnowledgeItem).order_by(models.KnowledgeItem.id).all()


def _refs(item):
    refs = item.source_refs
    return json.loads(refs) if isinstance(refs, str) else refs


def test_source_is_full_vault_path_even_when_learning_a_subfolder(db, vault, monkeypatch):
    _fake_extract(monkeypatch)
    file_tools.learn(db, str(vault / "90-Config"))
    (item,) = _items(db)
    assert _refs(item)[0]["file"] == "90-Config/Integracoes.md"
    assert _refs(item)[0]["sha"]


def test_note_already_studied_is_not_studied_again_from_another_folder(db, vault, monkeypatch):
    calls = _fake_extract(monkeypatch)
    file_tools.learn(db, str(vault / "90-Config"))
    first = len(calls)
    out = file_tools.learn(db, str(vault))
    studied_again = [c for c in calls[first:] if "Integracoes.md" in c]
    assert not studied_again
    assert {"file": "90-Config/Integracoes.md", "reason": "já estudada"} in out["skipped"]


def test_changed_note_is_studied_again(db, vault, monkeypatch):
    calls = _fake_extract(monkeypatch)
    file_tools.learn(db, str(vault / "90-Config"))
    (vault / "90-Config" / "Integracoes.md").write_text("Backup mudou para o Proxmox. " * 20, encoding="utf-8")
    _fake_extract(monkeypatch, text="Backup agora vai para o Proxmox.")
    out = file_tools.learn(db, str(vault / "90-Config"))
    assert out["items_saved"] == 1 and calls


def test_dated_note_items_carry_the_date(db, vault, monkeypatch):
    _fake_extract(monkeypatch, text="Relatório de exemplo pendente.")
    file_tools.learn(db, str(vault / "00-Inbox" / "Brief-2026-11-08.md"))
    (item,) = _items(db)
    assert item.text == "Em 2026-11-08: Relatório de exemplo pendente."
    assert _refs(item)[0]["date"] == "2026-11-08"


def test_tags_are_normalized_and_hash_tags_dropped(db, vault, monkeypatch):
    _fake_extract(monkeypatch)
    file_tools.learn(db, str(vault / "90-Config"))
    (item,) = _items(db)
    tags = item.tags if isinstance(item.tags, list) else json.loads(item.tags)
    assert tags == ["seguranca", "exemplo", "integracoes"]


def test_emails_and_ids_are_not_stored(db, vault, monkeypatch):
    _fake_extract(monkeypatch, text="Conta pessoa@example.com com workspace 12345678-1234-4234-8234-123456789abc "
                                    "e página 0123456789abcdef0123456789abcdef.")
    file_tools.learn(db, str(vault / "90-Config"))
    (item,) = _items(db)
    assert "@" not in item.text and "12345678" not in item.text and "01234567" not in item.text
    assert item.text.count("[id]") == 2 and "[e-mail]" in item.text


def test_default_demotes_hidock_notes(db, vault, monkeypatch):
    _fake_extract(monkeypatch)
    file_tools.learn(db, str(vault / "00-Inbox" / "HiDock-Notes"))
    (item,) = _items(db)
    assert item.importance == brain_study.DEMOTED_IMPORTANCE


def test_exclude_list_skips_folder(db, vault, monkeypatch):
    calls = _fake_extract(monkeypatch)
    monkeypatch.setenv("BRAIN_STUDY_EXCLUDE", "HiDock-Notes")
    out = file_tools.learn(db, str(vault / "00-Inbox"))
    assert not any("gravacao" in c for c in calls)
    assert {"file": "00-Inbox/HiDock-Notes/gravacao.md", "reason": "excluída do estudo"} in out["skipped"]


def test_files_outside_the_vault_keep_old_behaviour(db, tmp_path, vault, monkeypatch):
    other = tmp_path / "proj"
    other.mkdir()
    (other / "infra.md").write_text("O Proxmox roda no 10.20.0.103. " * 20, encoding="utf-8")
    monkeypatch.setenv("AGENT_FILE_ROOTS", f"{vault};{other}")
    _fake_extract(monkeypatch, text="Conta pessoa@example.com no Proxmox.")
    file_tools.learn(db, str(other))
    (item,) = _items(db)
    assert _refs(item)[0] == {"file": "infra.md"}


@pytest.mark.parametrize("tag,expected", [("Segurança", "seguranca"), ("Configuração", "configuracao"),
                                          ("home lab", "home-lab"), ("0123456789abcdef", None),
                                          ("87654321-4321-4321-8321-cba987654321", None), ("x", None)])
def test_normalize_tag(tag, expected):
    assert brain_study.normalize_tag(tag) == expected
