"""Decisões: ler todas da nota, sugerir as trocas, marcar só o escolhido, responder com a que vale. Notas fictícias."""
import json
import os
from datetime import date

import pytest
from sqlalchemy import text

from core import database, migrations, models
from core.brain import brain_study, decisions, knowledge
from core.config import settings
from core.llm import local_model
from core.toolbox import file_tools

TODAY = date(2026, 12, 28)
FILLER = "- O estado do servidor de exemplo foi conferido e nada mudou nesta linha.\n"
NOTE = """---
tipo: plano
criado: 2026-12-10
---

# Plano do disco de testes

## Fase 1 — Preparar
**Decisão (10/12):** fazer uma escrita de zeros no disco Fulano para resolver os setores pendentes.

## Fase 2 — Aposentar o disco
1. Desligar o cabo do disco Fulano e guardar o disco etiquetado na gaveta.

## Execução
""" + FILLER * 330 + """- **12/12 — Decisão do operador: deixar o disco Fulano quieto** até chegar o SSD novo. Sem novas escritas \
de zeros nem de setores.
- **12/12 — Decisão:** o painel de exemplo passa a usar a porta 8080.
"""


@pytest.fixture
def db():
    models.Base.metadata.drop_all(database.engine)
    with database.engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS knowledge_fts"))
    migrations.initialize_schema(database.engine)
    with database.SessionLocal() as session:
        yield session


@pytest.fixture
def vault(tmp_path, monkeypatch):
    root = tmp_path / "vault"
    (root / "20-Areas").mkdir(parents=True)
    (root / "20-Areas" / "Plano-Disco.md").write_text(NOTE, encoding="utf-8")
    monkeypatch.setattr(settings, "SECOND_BRAIN_ROOT", str(root))
    monkeypatch.setenv("AGENT_FILE_ROOTS", str(root))
    monkeypatch.delenv("BRAIN_STUDY_EXCLUDE", raising=False)
    monkeypatch.delenv("BRAIN_STUDY_DEMOTE", raising=False)
    return root


@pytest.fixture
def judged(monkeypatch):
    """Modelo de mentira: só 'deixar quieto' substitui 'escrita de zeros'. Guarda os pares que recebeu."""
    pairs = []

    def fake(old, new):
        pairs.append((old, new))
        return "zeros no disco" in old and "quieto" in new
    monkeypatch.setattr(decisions, "judge", fake)
    return pairs


def _extracts(monkeypatch, *items):
    monkeypatch.setattr(knowledge, "_extract", lambda raw, model=None: {"items": [dict(i) for i in items]})


def _found(body, rel="20-Areas/Nota.md"):
    return [(d.date, d.body) for d in decisions.find(rel, body, TODAY)]


# --- leitura da nota -------------------------------------------------------
def test_reads_every_dated_decision_even_past_the_study_limit():
    assert NOTE.index("quieto") > file_tools.LEARN_CHUNK * file_tools.LEARN_MAX_CHUNKS
    found = _found(NOTE)
    assert [d for d, _ in found] == ["2026-12-10", "2026-12-12", "2026-12-12"]
    assert "deixar o disco Fulano quieto" in found[1][1] and "**" not in found[1][1]


@pytest.mark.parametrize("line", [
    "- [ ] Aguardar decisão sobre a troca do disco de exemplo (12/12/2026).",
    "- 12/12/2026: troca do disco de exemplo sem decisão: falta o orçamento.",
    "- 12/12/2026: decisão pendente: trocar ou manter o disco de exemplo.",
    "- 12/12/2026: Decisão: o operador decide se paga o plano de exemplo.",
    "- Decidir até 12/12/2026 se o disco de exemplo é trocado.",
    "- 12/12/2026: isto exige decisão separada: hospedagem e acesso de exemplo.",
    "- Decisão: trocar o disco de exemplo, mas a nota não diz quando foi.",
    "- Decisão (31/12/2027): trocar o disco de exemplo numa data que ainda não chegou.",
])
def test_open_or_undated_decisions_are_left_out(line):
    assert _found(line) == []


@pytest.mark.parametrize("line,when", [
    ("- **Laboratório de exemplo (decidido em 17/11/2026).** Montar no servidor novo.", "2026-11-17"),
    ("- **Mudança de plano (operador, 22/12 à tarde):** o disco novo vai para o outro PC.", "2026-12-22"),
    ("- Autor dos artigos (decisão do operador, 2026-12-26): assina a Fulana de Tal.", "2026-12-26"),
    ("- 14/12: feito. **Decisão:** as fotos de exemplo de 01–18/08/2026 ficam ignoradas.", "2026-12-14"),
    ("- **28/12 — Verificação:**\n  - A cópia `exemplo-2026-12-22` continua no disco, por decisão.", "2026-12-28"),
    ("| 21/12/2026 | Decisão: o produto de exemplo começa só com dois clientes. |", "2026-12-21"),
    ("- Os anexos de exemplo ficam fora do backup por decisão do operador (08/11/2026).", "2026-11-08"),
])
def test_declared_decisions_and_their_dates(line, when):
    assert [d for d, _ in _found(line)] == [when]


@pytest.mark.parametrize("body", [
    "## Montagem de exemplo usada (decidida pelo operador, 12/12/2026)",
    "## Decisões abertas (Painel) — 12/12/2026\n- Fornecedor de e-mail do projeto de exemplo.",
    "- Itens 4, 6 e 7 da proposta de exemplo: decisão em 12/12/2026 às 14h.",
    "- Operador de exemplo: 12/12/2026, ação decidida e respetiva data:",
    "## Decisões — 12/12/2026\n- Prioridades de exemplo depois da formatação:\n  1. automações do projeto de exemplo;",
])
def test_titles_blank_fields_and_agendas_are_not_decisions(body):
    assert _found(body) == []


def test_line_that_ends_introducing_a_command_keeps_the_decision():
    line = "**Decisão (12/12/2026):** fazer uma escrita de zeros no disco Fulano. Comando (como root, em `tmux`):"
    assert _found(line)[0][1].endswith("no disco Fulano.")


def test_conflict_and_backup_copies_are_skipped():
    line = "- 12/12/2026 — Decisão: trocar o disco de exemplo pelo novo."
    assert _found(line) and not _found(line, "00-Inbox/HiDock-Conflicts/n.md") and not _found(line, "90-Config/Backups/n.md")


def test_section_of_decisions_uses_the_heading_date():
    body = ("## Decisões — 05/11/2026\n- O blog de exemplo fica em português e inglês.\n"
            "- [ ] Confirmar o domínio de exemplo com o fornecedor.\n"
            "## Decisões pendentes — 06/11/2026\n- Fornecedor de e-mail do projeto de exemplo.\n")
    assert _found(body) == [("2026-11-05", "O blog de exemplo fica em português e inglês.")]


def test_year_of_short_dates_follows_the_note():
    body = "---\ncriado: 2025-12-20\n---\n- Decisão (03/01): o backup de exemplo passa a ser semanal.\n"
    assert _found(body)[0][0] == "2026-01-03"


def test_fractions_and_code_are_not_decisions():
    assert _found("- Decisão: a rosca de exemplo é de 3/4 e o suporte é 24/7.") == []
    assert _found("```\n# Decisão (12/12/2026): isto é só um comentário de código\n```") == []


# --- estudo ----------------------------------------------------------------
def test_study_keeps_every_decision_and_answers_with_the_newest_first(db, vault, judged, monkeypatch):
    _extracts(monkeypatch)                      # o modelo deixou passar todas as decisões
    out = file_tools.learn(db, str(vault))
    assert out["files_read"][0]["decisions"] == 3 and out["items_saved"] == 3
    texts = [i["text"] for i in knowledge.recall(db, "disco Fulano, escrita de zeros?")["items"]]
    assert texts[0].startswith("Decisão de 2026-12-12") and "quieto" in texts[0]
    assert any("fazer uma escrita de zeros" in t for t in texts)


def test_study_never_marks_by_itself(db, vault, judged, monkeypatch):
    _extracts(monkeypatch)
    file_tools.learn(db, str(vault))
    assert judged == [] and decisions.listing(db) == []


def test_recent_decision_far_from_the_question_does_not_jump_ahead(db):
    for n, body in enumerate(("O backup Fulano do servidor corre às 3h.", "O painel corre noutro servidor."), 1):
        knowledge.remember(db, body, source={"file": "n.md", "decision": f"2026-12-0{n}"})
    assert knowledge.recall(db, "backup Fulano servidor", k=1)["items"][0]["text"].startswith("O backup")


# --- sugestões ---------------------------------------------------------------
def _decide(db, rel, line):
    fresh = decisions.store(db, decisions.find(rel, line, TODAY), {"file": rel})
    return decisions.reconcile(db, fresh)


def test_only_older_decisions_are_offered_as_replaced(db, judged):
    decisions.reconcile(db, decisions.store(db, decisions.find("a.md", NOTE, TODAY), {"file": "a.md"}))
    assert judged and all("2026-12-10" in old and "2026-12-12" in new for old, new in judged)


def test_old_note_studied_after_the_new_one_is_born_replaced(db, judged):
    _decide(db, "b.md", "- 12/12/2026 — Decisão: deixar o disco Fulano quieto, sem escrita de zeros nem testes.")
    out = _decide(db, "a.md", "- 10/12/2026 — Decisão: fazer uma escrita de zeros no disco Fulano ainda hoje.")
    assert len(out["superseded"]) == 1 and "ainda hoje" in out["superseded"][0]["old_text"]


def test_model_paraphrase_of_a_decision_is_not_stored_twice(db, vault, judged, monkeypatch):
    _extracts(monkeypatch, {"text": "Escrita de zeros no disco Fulano resolve setores pendentes."})
    file_tools.learn(db, str(vault))
    assert db.query(models.KnowledgeItem).count() == 3


def test_without_model_the_review_says_what_was_not_compared(db, monkeypatch):
    def down(*_):
        raise local_model.ModelUnavailable("fora")
    monkeypatch.setattr(decisions, "judge", down)
    out = decisions.reconcile(db, decisions.store(db, decisions.find("a.md", NOTE, TODAY), {"file": "a.md"}))
    assert out["superseded"] == [] and out["unchecked"] >= 1


def test_demoted_folders_do_not_create_decisions(db, vault, judged, monkeypatch):
    monkeypatch.setenv("BRAIN_STUDY_DEMOTE", "20-Areas")
    _extracts(monkeypatch)
    assert "decisions" not in file_tools.learn(db, str(vault))["files_read"][0]


GOOD = {"trecho_antiga": "pintar de azul", "trecho_nova": "fica sem pintura", "relacao": "trocou"}


@pytest.mark.parametrize("first,second,expected", [
    (GOOD, {"ainda_quer": "nao"}, True),
    (GOOD, {"ainda_quer": "sim"}, False),                                    # as duas perguntas têm de concordar
    ({**GOOD, "relacao": "confirma"}, {"ainda_quer": "nao"}, False),
    ({**GOOD, "trecho_nova": "o portão foi vendido"}, {"ainda_quer": "nao"}, False),      # trecho inventado
    ({**GOOD, "trecho_antiga": ""}, {"ainda_quer": "nao"}, False),
    (["trocou"], {"ainda_quer": "nao"}, False), (GOOD, "não sei", False)])
def test_judge_needs_real_quotes_and_two_matching_answers(monkeypatch, first, second, expected):
    answers = iter([json.dumps(first), json.dumps(second)])
    monkeypatch.setattr(local_model, "chat", lambda *a, **k: (next(answers), "m"))
    assert decisions.judge("Pintar de azul o portão.", "O portão fica sem pintura.") is expected


def test_status_report_never_replaces_a_decision(db, monkeypatch):
    monkeypatch.setattr(decisions, "judge", lambda old, new: True)
    _decide(db, "a.md", "- 10/12/2026 — Decisão: deixar o disco Fulano quieto até chegar o disco novo.")
    line = "- **Atualização 26/12/2026:** disco Fulano com fotos ignoradas por decisão; disco novo urgente."
    assert _found(line) and _decide(db, "b.md", line)["superseded"] == []


def test_facts_and_undated_items_are_never_marked(db, monkeypatch):
    monkeypatch.setattr(decisions, "judge", lambda old, new: True)
    knowledge.remember(db, "O disco Fulano tem setores pendentes e continua quieto.", source={"file": "a.md"})
    knowledge.remember(db, "Em 2026-12-01: o disco Fulano tem setores pendentes.", source={"file": "a.md"})
    assert _decide(db, "a.md", "- 10/12/2026 — Decisão: deixar o disco Fulano quieto com os setores pendentes.")[
        "superseded"] == []


# --- busca -----------------------------------------------------------------
def _chain(db, *bodies):
    ids = [knowledge.remember(db, b, source={"file": "n.md", "decision": f"2026-12-0{n}"})["id"]
           for n, b in enumerate(bodies, 1)]
    items = [db.get(models.KnowledgeItem, i) for i in ids]
    for old, new in zip(items, items[1:]):
        decisions._mark(db, decisions._entry(old), decisions._entry(new))
    db.commit()
    return ids


def test_recall_follows_the_chain_to_the_last_decision(db):
    _chain(db, "O backup Fulano corre às 3h.", "O backup Fulano corre às 4h.", "A cópia passa para domingo.")
    items = knowledge.recall(db, "backup Fulano")["items"]
    assert items[0]["text"] == "A cópia passa para domingo."
    assert len(items) == 3 and all("JÁ NÃO VALE" in i["text"] and "2026-12-03" in i["text"] for i in items[1:])


def test_old_decision_is_valid_again_if_the_new_one_is_forgotten_or_unmarked(db):
    first, second = _chain(db, "O backup Fulano corre às 3h.", "O backup Fulano corre às 4h.")
    assert decisions.listing(db)[0]["by"] == "O backup Fulano corre às 4h."
    assert decisions.unmark(db, first) and not decisions.unmark(db, first)
    assert not any("JÁ NÃO VALE" in i["text"] for i in knowledge.recall(db, "backup Fulano")["items"])
    decisions._mark(db, decisions._entry(db.get(models.KnowledgeItem, first)),
                    decisions._entry(db.get(models.KnowledgeItem, second)))
    db.commit()
    knowledge.forget(db, second)
    assert [i["text"] for i in knowledge.recall(db, "backup Fulano")["items"]] == ["O backup Fulano corre às 3h."]


def test_marking_by_hand_refuses_circles_and_unknown_ids(db):
    a = knowledge.remember(db, "Escrever zeros no disco Fulano.")["id"]
    b = knowledge.remember(db, "Deixar o disco Fulano quieto.")["id"]
    assert decisions.main(["marcar", str(a), str(b)]) == 0
    assert decisions.main(["marcar", str(b), str(a)]) == 1
    assert decisions.main(["marcar", str(a), "9999"]) == 1 and not decisions.replace(db, a, a)
    db.expire_all()
    items = knowledge.recall(db, "zeros no disco Fulano")["items"]
    assert items[0]["id"] == b and items[1]["text"].startswith("[JÁ NÃO VALE")


# --- plano não é fato --------------------------------------------------------
def test_step_of_a_plan_is_not_stored_as_done(db, vault, judged, monkeypatch):
    _extracts(monkeypatch, {"text": "O disco Fulano foi desligado e guardado na gaveta, etiquetado."},
              {"text": "O painel de exemplo vai mudar de servidor.", "status": "planned"},
              {"text": "O monitor de exemplo responde na rede local.", "status": "done"})
    file_tools.learn(db, str(vault))
    texts = [i.text for i in db.query(models.KnowledgeItem) if not i.text.startswith("Decisão")]
    assert [t.startswith(knowledge.PLANNED_PREFIX) for t in texts] == [True, True, False]


def test_pending_steps_ignores_what_was_done():
    body = ("# Nota\n- [ ] trocar o cabo\n- [x] ligar o monitor\n## Próximos passos\n1. comprar o disco\n"
            "2. mudar a porta: feito\n## Fase 1 aplicada\n- reiniciar o serviço\n## Estado\n- tudo de pé\n")
    assert brain_study.pending_steps(body) == ["- [ ] trocar o cabo", "1. comprar o disco"]


def test_chunks_keep_section_and_spell_out_marks():
    body = "# Nota\n## Por fazer\n" + "- [ ] tarefa de exemplo\n" * 30 + "- ~~ideia antiga~~ ideia nova\n"
    parts = brain_study.chunks(body, 300)
    assert len(parts) > 1 and all(len(p) <= 300 for p in parts)
    assert all(p.startswith("Secção: Nota > Por fazer") for p in parts[1:])
    assert "POR FAZER: tarefa" in parts[0] and "[RISCADO, já não vale: ideia antiga] ideia nova" in parts[-1]
    assert brain_study.chunks("", 300) == [""] and len(brain_study.chunks("x" * 1000, 300)) == 4


# --- revisão das notas já estudadas -------------------------------------------
def test_review_shows_first_and_changes_nothing_until_applied(db, vault, judged, monkeypatch, tmp_path, capsys):
    source = {"file": "20-Areas/Plano-Disco.md", "sha": brain_study.content_sha(NOTE)}
    knowledge.remember(db, "O plano do disco Fulano tem duas fases.", source=source)
    path = tmp_path / "plano.json"
    assert decisions.main(["revisar", str(path)]) == 0
    assert "DEIXA DE VALER (2026-12-12)" in capsys.readouterr().out
    assert db.query(models.KnowledgeItem).count() == 1
    assert os.name == "nt" or path.stat().st_mode & 0o077 == 0
    assert decisions.main(["aplicar", str(path)]) == 0      # sem escolher pares, só acrescenta
    db.expire_all()
    assert db.query(models.KnowledgeItem).count() == 4 and decisions.listing(db) == []
    assert decisions.main(["aplicar", str(path), "1"]) == 0
    db.expire_all()
    assert len(decisions.listing(db)) == 1
    assert decisions.main(["aplicar", str(path)]) == 0      # repetir não duplica
    assert db.query(models.KnowledgeItem).count() == 4
    assert json.loads(path.read_text(encoding="utf-8"))["unchecked"] == 0
    assert decisions.main(["revisar"]) == 0
    assert "0 decisões a acrescentar" in capsys.readouterr().out
