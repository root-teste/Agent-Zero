"""Testes do leitor de notas do segundo cérebro (somente leitura, dados sintéticos)."""
import pytest

from core.brain import brain_notes
from core.config import settings


@pytest.fixture
def brain(tmp_path, monkeypatch):
    (tmp_path / "10-Projetos").mkdir()
    (tmp_path / "20-Areas").mkdir()
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / "Backups").mkdir()
    (tmp_path / "10-Projetos" / "Alfa.md").write_text(
        "---\ntitle: \"Projeto Alfa\"\ntype: Projeto\nsensitivity: Internal\n---\n# Alfa\nVer [[Beta|segunda]] e #teste\n",
        encoding="utf-8")
    (tmp_path / "20-Areas" / "Beta.md").write_text("# Beta\nSem links.\n", encoding="utf-8")
    (tmp_path / ".obsidian" / "config.md").write_text("# interno\n", encoding="utf-8")
    (tmp_path / "Backups" / "antigo.md").write_text("# antigo\n", encoding="utf-8")
    (tmp_path / "20-Areas" / "segredo-token.md").write_text("# segredo\n", encoding="utf-8")
    monkeypatch.setattr(settings, "SECOND_BRAIN_ROOT", str(tmp_path))
    brain_notes._cache.update(at=0.0, root=None, notes=None, texts={}, links={})
    return tmp_path


def test_lists_notes_by_category_and_excludes_system_and_secret_files(brain):
    result = brain_notes.list_notes()
    titles = {n["title"] for n in result["notes"]}
    assert "Projeto Alfa" in titles and "Beta" in titles
    assert "interno" not in titles and "antigo" not in titles and "segredo" not in titles
    assert {n["category"] for n in result["notes"]} == {"10-Projetos", "20-Areas"}
    assert result["classification"] == "private"
    assert result["external_delegation"] is False


def test_frontmatter_and_tags_are_read(brain):
    alfa = next(n for n in brain_notes.list_notes()["notes"] if n["title"] == "Projeto Alfa")
    assert alfa["type"] == "Projeto"
    assert alfa["sensitivity"] == "Internal"
    assert "teste" in alfa["tags"]


def test_wikilinks_build_graph_edges(brain):
    graph = brain_notes.graph()
    assert len(graph["nodes"]) == 2
    assert len(graph["edges"]) == 1
    alfa = next(n for n in graph["nodes"] if n["title"] == "Projeto Alfa")
    beta = next(n for n in graph["nodes"] if n["title"] == "Beta")
    assert graph["edges"][0] == {"source": alfa["id"], "target": beta["id"]}


def test_read_note_returns_content_by_opaque_id_without_paths(brain):
    alfa_id = next(n["id"] for n in brain_notes.list_notes()["notes"] if n["title"] == "Projeto Alfa")
    result = brain_notes.read_note(alfa_id)
    assert "[[Beta|segunda]]" in result["content"]
    assert str(brain) not in str(result)
    with pytest.raises(KeyError):
        brain_notes.read_note("0" * 16)


def test_api_rejects_malformed_ids_and_hides_paths(client, brain):
    assert client.get("/brain/notes/../../etc").status_code in (404, 422)
    assert client.get("/brain/notes/ZZZZZZZZZZZZZZZZ").status_code == 404
    body = client.get("/brain/notes").json()
    assert str(brain) not in str(body)


def test_unconfigured_brain_returns_generic_unavailable(client, monkeypatch):
    monkeypatch.setattr(settings, "SECOND_BRAIN_ROOT", None)
    brain_notes._cache.update(at=0.0, root=None, notes=None)
    response = client.get("/brain/stats")
    assert response.status_code == 503
    assert "C:" not in response.text


def test_stats_endpoint_summarises_categories(client, brain):
    data = client.get("/brain/stats").json()
    assert data["total_notes"] == 2
    assert data["categories"] == {"10-Projetos": 1, "20-Areas": 1}
    assert data["total_links"] == 1


def test_organization_groups_by_area_folder_and_year(brain):
    recursos = brain / "30-Recursos" / "ChatGPT-Antigo" / "Conversas"
    recursos.mkdir(parents=True)
    (recursos / "conv1.md").write_text("---\ncreated: '2024-03-28T15:45:52Z'\n---\n# Conversa um\n", encoding="utf-8")
    (recursos / "conv2.md").write_text("---\ncreated: '2024-05-01T00:00:00Z'\n---\n# Conversa dois\n", encoding="utf-8")
    (brain / "30-Recursos" / "solta.md").write_text("# Solta\n", encoding="utf-8")
    brain_notes._cache.update(at=0.0, root=None, notes=None, texts={}, links={}, truncated=False)
    org = brain_notes.organization()
    recursos_area = next(a for a in org["areas"] if a["area"] == "30-Recursos")
    folders = {f["folder"]: f for f in recursos_area["folders"]}
    assert folders["ChatGPT-Antigo/Conversas"]["total"] == 2
    assert folders["ChatGPT-Antigo/Conversas"]["years"] == {"2024": 2}
    assert folders["(raiz)"]["years"] == {"sem data": 1}


def test_folder_filter_selects_subtree_and_root_only(brain):
    recursos = brain / "30-Recursos" / "ChatGPT-Antigo" / "Conversas"
    recursos.mkdir(parents=True)
    (recursos / "conv1.md").write_text("# Conversa um\n", encoding="utf-8")
    (brain / "30-Recursos" / "solta.md").write_text("# Solta\n", encoding="utf-8")
    brain_notes._cache.update(at=0.0, root=None, notes=None, texts={}, links={}, truncated=False)
    by_folder = brain_notes.list_notes(folder="ChatGPT-Antigo")["notes"]
    assert [n["title"] for n in by_folder] == ["Conversa um"]
    root_only = brain_notes.list_notes(category="30-Recursos", folder="(raiz)")["notes"]
    assert [n["title"] for n in root_only] == ["Solta"]


def test_truncated_scan_is_reported(brain, monkeypatch):
    monkeypatch.setattr(brain_notes, "MAX_FILES", 2)
    (brain / "20-Areas" / "Gama.md").write_text("# Gama\n", encoding="utf-8")
    brain_notes._cache.update(at=0.0, root=None, notes=None, texts={}, links={}, truncated=False)
    stats = brain_notes.stats()
    assert stats["truncated"] is True
    assert stats["total_notes"] == 2
