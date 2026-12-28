"""OSINT de pessoas: caso obrigatório, fontes, homônimos e fotos. Nenhum teste usa a rede."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.guard import command_policy
from core.session import delegate, session_agent
from core.recon import osint, people
from tests.test_photo_meta import jpeg


@pytest.fixture
def case(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENT_ZERO_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AGENT_FILE_ROOTS", str(tmp_path))
    for name in ("PORTAL_TRANSPARENCIA_KEY", "INSTAGRAM_TOKEN", "GOOGLE_VISION_KEY"):
        monkeypatch.setenv(name, "chave-de-teste")
    monkeypatch.setenv("INSTAGRAM_USER_ID", "123")
    return people.open_case("Fulana de Tal", "conferir perfil que pediu dinheiro", "antifraude")["case"]


def answer(monkeypatch, *replies):
    calls, queue = [], list(replies)

    def call(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return queue.pop(0) if len(queue) > 1 else queue[0]
    monkeypatch.setattr(people, "_call", call)
    return calls


def test_nothing_runs_without_a_valid_case(case, monkeypatch):
    calls = answer(monkeypatch, (200, {}))
    for bad in ("", "../../segredo", "20260101-aaaaaa"):
        for run in (people.username, people.instagram, people.company, people.sanctions, people.reverse_image):
            with pytest.raises(osint.OsintError, match="[Cc]aso"):
                run(bad, "33000167000101")
        with pytest.raises(osint.OsintError, match="[Cc]aso"):
            people.compare_faces(bad, "a.jpg", "b.jpg")
    assert calls == []


def test_case_needs_reason_and_basis(case):
    with pytest.raises(osint.OsintError):
        people.open_case("Fulana", "teste", "antifraude")
    with pytest.raises(osint.OsintError):
        people.open_case("Fulana", "um motivo bem descrito", "curiosidade")


def fake_maigret(tmp_path, monkeypatch, data):
    """Simula o programa: confere os argumentos e grava o relatório que ele gravaria."""
    binary = tmp_path / "maigret"
    binary.write_text("")
    monkeypatch.setenv("MAIGRET_BIN", str(binary))

    def run(argv, **kwargs):
        assert argv[0] == str(binary) and "dating" in argv[argv.index("--exclude-tags") + 1]
        folder = Path(argv[argv.index("--folderoutput") + 1])
        (folder / "report_x_simple.json").write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(people.subprocess, "run", run)


def claimed(site, url, status="Claimed", **ids):
    return {"url_user": url, "status": {"site_name": f"{site} [X]", "status": status, "ids": ids}}


def test_username_keeps_only_public_profile_fields(case, tmp_path, monkeypatch):
    fake_maigret(tmp_path, monkeypatch, {
        "A": claimed("GitHub", "https://github.com/fulana", fullname="Fulana Tal", location="Rua X, 10",
                     email="f@x.com", phone="119999", birthday="1990", gender="f"),
        "B": claimed("Outro", "https://outro.com/fulana", status="Available")})
    r = people.username(case, "@fulana")
    assert r["profiles"] == [{"site": "GitHub", "url": "https://github.com/fulana", "fullname": "Fulana Tal"}]
    stored = json.dumps(people._load(case))
    assert "Rua X" not in stored and "f@x.com" not in stored and "1990" not in stored


@pytest.mark.parametrize("bad", ["--ai", "-a", "a b", "x;ls", "", "../x"])
def test_username_cannot_become_an_option(case, monkeypatch, bad):
    monkeypatch.setattr(people.subprocess, "run", lambda *a, **k: pytest.fail("não devia executar"))
    with pytest.raises(osint.OsintError):
        people.username(case, bad)


def test_links_need_independent_signals(case):
    people._record(case, "people.username", "x", {"profiles": [
        {"site": "A", "url": "https://a.com/x", "fullname": "Fulana de Tal", "website": "https://b.com/x/"},
        {"site": "B", "url": "https://www.b.com/x", "fullname": "fulana de tál"},
        {"site": "C", "url": "https://c.com/x", "fullname": "Fulana de Tal"},
        {"site": "D", "url": "https://d.com/x", "fullname": "Ana"}, {"site": "E", "url": "https://e.com/x", "fullname": "Ana"}]})
    found = people.links(case)["links"]
    assert found[0]["confidence"] == "provável" and {found[0]["a"], found[0]["b"]} == {"https://a.com/x", "https://www.b.com/x"}
    assert all(row["confidence"] == "possível" for row in found[1:]) and len(found) == 3


def test_instagram_sends_token_in_header_and_explains_personal_accounts(case, monkeypatch):
    calls = answer(monkeypatch, (200, {"business_discovery": {"biography": "Loja", "followers_count": 10}}),
                   (400, {"error": {"code": 110}}), (400, {"error": {"code": 190}}))
    r = people.instagram(case, "loja.x")
    assert r["profiles"][0]["follower_count"] == 10 and r["profiles"][0]["bio"] == "Loja"
    assert "chave-de-teste" not in calls[0][1] + str(calls[0][2]["params"])
    with pytest.raises(osint.OsintError, match="pessoal"):
        people.instagram(case, "pessoa")
    with pytest.raises(osint.OsintError, match="token"):
        people.instagram(case, "pessoa")
    with pytest.raises(osint.OsintError):
        people.instagram(case, "x){id}")


def test_company_hides_contacts_and_street(case, monkeypatch):
    calls = answer(monkeypatch, (200, {
        "tradeName": "X", "status": {"label": "Ativa"}, "phones": [{"number": "+5511"}], "emails": [{"address": "a@b.c"}],
        "address": {"street": "Rua Secreta", "city": "Rio de Janeiro", "state": "RJ"},
        "company": {"legalName": "X SA", "partners": [{"person": {"legalName": "Sócia", "taxId": "***123456**", "ageGroup": "51-60"},
                                                       "role": {"label": "Diretor"}, "admissionDate": "2025-01-01"}]}}))
    r = people.company(case, "33.000.167/0001-01")
    assert calls[0][1].endswith("/33000167000101") and r["partners"][0]["name"] == "Sócia" and r["city"] == "Rio de Janeiro"
    text = json.dumps(r, ensure_ascii=False)
    assert not any(hidden in text for hidden in ("Rua Secreta", "+5511", "a@b.c", "51-60"))


@pytest.mark.parametrize("bad", ["33.000.167/0001-02", "123", "", "33000167000101/../x"])
def test_cnpj_check_digits(bad):
    with pytest.raises(osint.OsintError):
        people._cnpj(bad)


def test_alphanumeric_cnpj():
    assert people._cnpj("12.ABC.345/01DE-35") == "12ABC34501DE35"      # exemplo da Receita Federal


def test_sanctions_separates_equal_from_similar_names(case, monkeypatch):
    ceis = [{"sancionado": {"nome": "FULANA DE TAL SOUZA"}}, {"sancionado": {"nome": "Fulana de Tál"}, "tipoSancao": None}]
    calls = answer(monkeypatch, (200, ceis), (500, None), (200, []), (200, []))
    r = people.sanctions(case, "Fulana de Tal")
    assert [x["match"] for x in r["results"]] == ["nome igual", "nome parecido"] and r["sources_failed"] == ["CNEP"]
    assert calls[0][2]["headers"] == {"chave-api-dados": "chave-de-teste"} and "homônimo" in r["note"]
    with pytest.raises(osint.OsintError):
        people.sanctions(case, "Fulana")


def test_reverse_image_ignores_suggested_names(case, tmp_path, monkeypatch):
    (tmp_path / "a.jpg").write_bytes(jpeg())
    answer(monkeypatch, (200, {"responses": [{"webDetection": {
        "webEntities": [{"description": "Nome Sugerido"}], "bestGuessLabels": [{"label": "Nome Sugerido"}],
        "pagesWithMatchingImages": [{"url": "https://x.com/p", "pageTitle": "<b>P</b>", "fullMatchingImages": [{}]},
                                    {"url": "https://y.com/p", "partialMatchingImages": [{}]}]}}]}))
    r = people.reverse_image(case, "a.jpg")
    assert [p["copy"][:5] for p in r["pages"]] == ["igual", "parci"] and r["pages"][0]["title"] == "P"
    assert "Nome Sugerido" not in json.dumps(people._load(case))


def fake_cv2(monkeypatch, faces, score):
    numpy = pytest.importorskip("numpy")
    detector = SimpleNamespace(setInputSize=lambda size: None, detect=lambda image: (1, faces))
    recognizer = SimpleNamespace(alignCrop=lambda i, f: i, feature=lambda i: numpy.zeros(128), match=lambda a, b, m: score)
    monkeypatch.setitem(sys.modules, "cv2", SimpleNamespace(
        imdecode=lambda d, m: numpy.zeros((30, 40, 3)), IMREAD_COLOR=1, error=RuntimeError, FaceRecognizerSF_FR_COSINE=0,
        FaceDetectorYN=SimpleNamespace(create=lambda *a: detector), FaceRecognizerSF=SimpleNamespace(create=lambda *a: recognizer)))


def test_compare_faces_answers_without_storing_the_face(case, tmp_path, monkeypatch):
    for name in ("a.jpg", "b.jpg"):
        (tmp_path / name).write_bytes(jpeg())
    with pytest.raises(osint.OsintError, match="OpenCV|modelos"):
        people.compare_faces(case, "a.jpg", "b.jpg")
    models = tmp_path / "m"
    models.mkdir()
    for name in ("face_detection_yunet_2023mar.onnx", "face_recognition_sface_2021dec.onnx"):
        (models / name).write_bytes(b"x")
    monkeypatch.setenv("FACE_MODELS_DIR", str(models))
    fake_cv2(monkeypatch, [[0]], 0.36)
    r = people.compare_faces(case, "a.jpg", "b.jpg")
    assert r["verdict"] == "inconclusivo" and set(people._load(case)["entries"][-1]) <= {
        "tool", "query", "verdict", "score", "note", "source", "url", "fetched_at"}
    fake_cv2(monkeypatch, [[0], [1]], 0.9)
    with pytest.raises(osint.OsintError, match="exatamente um rosto"):
        people.compare_faces(case, "a.jpg", "b.jpg")


def test_verdict_limits():
    assert [people.verdict(s) for s in (0.7, 0.36, 0.1)] == ["parecem a mesma pessoa", "inconclusivo", "não parecem a mesma pessoa"]


def test_report_and_delete(case, monkeypatch):
    answer(monkeypatch, (200, {"company": {"legalName": "X SA"}}))
    people.company(case, "33000167000101")
    r = people.report(case)
    body = open(r["saved_to"], encoding="utf-8").read()
    assert "conferir perfil que pediu dinheiro" in body and "CNPJá" in body and r["consultas"][0]["source"]
    assert people.cases()["cases"][0]["entries"] == 1
    people.delete(case)
    assert people.cases()["cases"] == [] and not list(people._folder().iterdir())


def test_key_never_appears_in_errors(case, monkeypatch):
    def broken(self, method, url, **kwargs):
        raise people.requests.ConnectionError(f"falhou {url} {kwargs}")
    monkeypatch.setattr(people.requests.Session, "request", broken)
    with pytest.raises(osint.OsintError) as exc:
        people.instagram(case, "loja")
    assert "chave-de-teste" not in str(exc.value) and exc.value.__cause__ is None


def test_permissions():
    tools = session_agent.build_tools()
    assert tools["people.reverse_image"].risk == tools["people.delete"].risk == command_policy.DESTRUCTIVE
    assert tools["people.open"].risk == command_policy.CHANGE
    assert not any(name.startswith("people.") for name in delegate._tools())
