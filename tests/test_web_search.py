"""Pesquisa na web (SearXNG do lab), conferência com várias fontes e correções do OSINT."""
import json
from types import SimpleNamespace

import pytest

from core.recon import osint, web_search
from core.session import session_agent


def row(url, title="T", content="resumo", **extra):
    return {"url": url, "title": title, "content": content, **extra}


@pytest.fixture
def searx(monkeypatch):
    monkeypatch.setenv("SEARXNG_URL", "http://10.20.0.109:8080/")
    data = {"results": [], "unresponsive_engines": []}
    sent = []
    monkeypatch.setattr(web_search, "_searxng", lambda params: sent.append(params) or data)
    return SimpleNamespace(data=data, sent=sent)


@pytest.mark.parametrize("query", ["erro no 10.20.0.90 do nginx", "nas.local não abre", "fulano@exemplo.com",
                                   "cpf 123.456.789-09", "password=abc123segredo", "x", ""])
def test_query_with_private_data_never_leaves(searx, query):
    with pytest.raises(osint.OsintError):
        web_search.search(query)
    with pytest.raises(osint.OsintError):
        web_search.verify(query)
    with pytest.raises(osint.OsintError):
        web_search.verify("afirmação comum", query=query or "x")
    assert searx.sent == []


def test_search_cleans_results_and_reports_failed_engines(searx):
    searx.data["results"] = [row("https://a.com.br/x", publishedDate="2026-12-01T10:00:00"), row("https://a.com.br/x/#topo"),
                             row("javascript:alert(1)"), row("https://b.org/y")]
    searx.data["unresponsive_engines"] = [["google", "CAPTCHA"]]
    r = web_search.search("  preço   do gás ", period="month")
    assert [i["url"] for i in r["results"]] == ["https://a.com.br/x", "https://b.org/y"]
    assert r["results"][0]["published"] == "2026-12-01" and r["engines_failed"] == ["google"]
    assert searx.sent[0]["q"] == "preço do gás" and searx.sent[0]["time_range"] == "month"
    with pytest.raises(osint.OsintError):
        web_search.search("gás", period="week")


def test_empty_search_says_when_the_engines_were_the_problem(searx):
    assert "nenhum resultado" in web_search.search("assunto raro")["note"]
    searx.data["unresponsive_engines"] = [["bing", "timeout"]]
    assert "buscadores falharam" in web_search.search("assunto raro")["note"]


def test_news_uses_the_news_engines_and_falls_back_to_pages(searx, monkeypatch):
    searx.data["results"] = [row("https://jornal.com/a")]
    assert web_search.search("notícias de IA no Brasil")["kind"] == "notícias"
    assert web_search.search("IA no Brasil", news=True)["kind"] == "notícias"
    web_search.search("notícias da enchente de 2011")
    web_search.search("notícias de IA", period="day")
    assert [(p.get("categories"), p.get("time_range")) for p in searx.sent] == [
        ("news", "month"), ("news", "month"), ("news", None), ("news", "day")]
    assert web_search.search("preço do gás")["kind"] == "páginas" and "categories" not in searx.sent[-1]
    monkeypatch.setattr(web_search, "_searxng", lambda params: {
        "results": [] if "categories" in params else [row("https://a.com/x")],
        "unresponsive_engines": [["reuters", "erro"]] if "categories" in params else []})
    r = web_search.search("notícias de IA")
    assert r["kind"] == "páginas" and "páginas comuns" in r["note"] and r["engines_failed"] == ["reuters"]


def test_old_news_come_only_when_there_is_nothing_recent(searx, monkeypatch):
    monkeypatch.setattr(web_search, "_searxng", lambda params: {
        "results": [] if "time_range" in params else [row("https://a.com/x")]})
    r = web_search.search("notícias da ponte")
    assert r["kind"] == "notícias" and "period" not in r


def test_news_pages_are_read_before_answering(searx, monkeypatch):
    searx.data["results"] = [row("https://um.com/a", title="Câmara vota projeto de IA"),
                             row("https://tres.net/c", title="Jogador ia ao Brasil"),
                             row("https://dois.org/2026/12/16/b", title="Inteligência artificial no Brasil")]

    def page(url):
        if "dois" in url:
            raise osint.OsintError("O site não respondeu (Timeout).")
        return SimpleNamespace(url=url, status_code=200), b'<meta property="article:published_time" content="2026-12-17T10:00">', "T", "A Câmara aprovou a urgência do projeto de IA."
    monkeypatch.setattr(osint, "read_page", page)
    first, second = web_search.search_and_read("notícias de IA")["results"]
    assert first["published"] == "2026-12-17" and "inteligência artificial" in searx.sent[0]["q"]
    assert web_search._published(b"", second["url"]) == "2026-12-16"
    assert "aprovou a urgência" in first["passages"][0] and "passages" not in second
    long = "Projeto de IA na Câmara. " * 200
    monkeypatch.setattr(osint, "read_page", lambda url: (SimpleNamespace(url=url, status_code=200), b"", "T", long))
    searx.data["results"] = [row(f"https://s{i}.com/a", title="Projeto de IA na Câmara", content="x" * 300) for i in range(9)]
    out = web_search.search_and_read("notícias de IA")
    assert list(out)[-1] == "results" and len(json.dumps(out, ensure_ascii=False)) < session_agent.MAX_RESULT_CHARS
    assert "passages" not in web_search.search_and_read("projeto de IA")["results"][0]


def test_news_off_topic_are_kept_only_with_a_warning(searx, monkeypatch):
    searx.data["results"] = [row("https://um.com/a", title="Futebol")]
    monkeypatch.setattr(osint, "read_page", lambda url: (SimpleNamespace(url=url, status_code=200), b"", "", ""))
    assert web_search.search_and_read("notícias de IA")["note"].startswith("nenhuma notícia parece tratar")


def test_questions_about_public_affairs_offer_the_web_search(monkeypatch):
    monkeypatch.setenv("SEARXNG_URL", "http://10.20.0.109:8080")
    agent = session_agent.Session(confirm=lambda request: True)
    monkeypatch.setattr(agent, "_decide", lambda working: ({"answer": "ok"}, "teste", {}))
    for question, offered in (("o que a Câmara decidiu sobre o projeto de lei de IA?", True), ("como está o nas?", False)):
        agent.ask(question)
        assert ("osint.search" in [t.name for t in agent.visible_tools()]) is offered


def web_turn(monkeypatch, question, call, answer):
    replies = iter([json.dumps(call), json.dumps({"answer": answer})])
    agent = session_agent.Session(confirm=lambda request: True)
    monkeypatch.setattr(agent, "_decide", lambda working: (
        agent._parse(raw := next(replies)), "teste", {"role": "assistant", "content": raw}))
    return agent.ask(question)


def test_answer_without_addresses_gets_the_ones_the_search_found(searx, monkeypatch):
    searx.data["results"] = [row("https://jornal.com/a"), row("https://outro.org/b")]
    monkeypatch.setattr(osint, "read_page", lambda url: (SimpleNamespace(url=url, status_code=200), b"", "", ""))
    call = {"tool": "osint.search", "args": {"query": "IA no Brasil"}}
    answer = web_turn(monkeypatch, "quais as notícias de IA?", call, "Segundo o Jornal, saiu uma lei.")
    assert answer.endswith("Páginas encontradas na busca:\n- https://jornal.com/a\n- https://outro.org/b")
    assert searx.sent[0]["categories"] == "news"          # a pergunta falava em notícias, a consulta não
    cited = "Saiu uma lei: https://jornal.com/a"
    assert web_turn(monkeypatch, "o que há de IA?", call, cited) == cited


@pytest.mark.parametrize("url,site", [("https://www.g1.globo.com/x", "globo.com"), ("https://a.b.com.br/", "b.com.br"),
                                      ("https://x.gov.br", "x.gov.br"), ("https://exemplo.pt/", "exemplo.pt")])
def test_site_of(url, site):
    assert web_search.site_of(url) == site


def test_passages_ignore_accents_and_need_more_than_one_term():
    text = ("Menu inicial. " * 60 + "O Banco Central manteve a taxa Selic em 15% na reunião de dezembro. "
            + "Outra notícia qualquer. " * 60 + "Selic é uma sigla.")
    found = web_search.passages(text, web_search.keywords("Qual a taxa SÉLIC em dezembro?"))
    assert len(found) == 1 and "manteve a taxa Selic em 15%" in found[0]
    assert web_search.passages("nada a ver", web_search.keywords("taxa selic")) == []


def test_verify_reads_one_page_per_site_and_survives_failures(searx, monkeypatch):
    searx.data["results"] = [row("https://um.com/a"), row("https://www.um.com/b"), row("https://dois.org/a"),
                             row("https://tres.net/a"), row("https://quatro.net/a")]
    texts = {"https://um.com/a": "A ponte foi reaberta na segunda-feira.",
             "https://dois.org/a": "Prefeitura: ponte reaberta ao tráfego.", "https://quatro.net/a": "Receita de bolo."}
    read = []

    def page(url):
        read.append(url)
        if url not in texts:
            raise osint.OsintError("O site não respondeu (Timeout).")
        return SimpleNamespace(url=url, status_code=200), b"", "Título", texts[url]
    monkeypatch.setattr(osint, "read_page", page)
    r = web_search.verify("a ponte foi reaberta?")
    assert "https://www.um.com/b" not in read
    assert [s["site"] for s in r["sources"]] == ["um.com", "dois.org"] and r["sources_relevant"] == 2
    assert r["pages_without_answer"] == 1 and r["failed"][0]["url"] == "https://tres.net/a"
    assert "compare os trechos" in r["note"]


def test_verify_with_one_or_no_source_does_not_confirm(searx, monkeypatch):
    searx.data["results"] = [row("https://um.com/a")]
    monkeypatch.setattr(osint, "read_page", lambda url: (SimpleNamespace(url=url, status_code=200), b"", "", "ponte reaberta"))
    assert "não dê como confirmado" in web_search.verify("ponte reaberta")["note"]
    monkeypatch.setattr(osint, "read_page", lambda url: (SimpleNamespace(url=url, status_code=200), b"", "", "bolo"))
    assert "não foi possível verificar" in web_search.verify("ponte reaberta")["note"]


def test_tools_only_exist_when_configured_and_ask_permission(monkeypatch):
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    assert "osint.search" not in session_agent.build_tools()
    with pytest.raises(osint.OsintError):
        web_search.search("qualquer coisa")
    monkeypatch.setenv("SEARXNG_URL", "http://10.20.0.109:8080")
    built = session_agent.build_tools()
    assert built["osint.search"].risk == built["osint.verify"].risk == session_agent.OSINT


def test_searxng_without_json_format_explains_the_fix(monkeypatch):
    monkeypatch.setenv("SEARXNG_URL", "http://10.20.0.109:8080")
    response = SimpleNamespace(status_code=403, raw=SimpleNamespace(read=lambda *a, **k: b""))
    monkeypatch.setattr(web_search.requests.Session, "get", lambda *a, **k: response)
    with pytest.raises(osint.OsintError, match="json"):
        web_search.search("qualquer coisa")


# ---------------------------------------------------------------------------
# Correções do que já existia
# ---------------------------------------------------------------------------
def fake_site(monkeypatch, pages):
    asked = []

    def get(self, url, **kwargs):
        asked.append(url)
        status, headers, body = pages[url]
        return SimpleNamespace(status_code=status, headers=headers, url=url, is_redirect="location" in headers,
                               raw=SimpleNamespace(read=lambda *a, **k: body), close=lambda: None)
    monkeypatch.setattr(osint.requests.Session, "get", get)
    addresses = {"interno.exemplo.com": "10.20.0.90"}
    monkeypatch.setattr(osint.socket, "getaddrinfo",
                        lambda host, port: [(0, 0, 0, "", (addresses.get(host, "8.8.8.8"), 0))])
    return asked


def test_redirect_to_private_network_is_never_requested(monkeypatch):
    asked = fake_site(monkeypatch, {"https://exemplo.com/": (302, {"location": "http://interno.exemplo.com/admin"}, b"")})
    with pytest.raises(osint.OsintError):
        osint.fetch("https://exemplo.com/")
    assert asked == ["https://exemplo.com/"]


def test_relative_redirect_is_followed_and_reported(monkeypatch):
    fake_site(monkeypatch, {"https://exemplo.com/": (301, {"location": "/novo"}, b""),
                            "https://exemplo.com/novo": (200, {"content-type": "text/html"}, "<p>Olá, ação</p>".encode())})
    r = osint.fetch("https://exemplo.com/")
    assert r["final_url"] == "https://exemplo.com/novo" and r["text"] == "Olá, ação"
    assert osint.http_profile("https://exemplo.com/")["redirects"] == ["/novo"]


@pytest.mark.parametrize("content_type,body", [
    ("text/html", "ação".encode()), ("text/html", "ação".encode("cp1252")),
    ("text/html; charset=ISO-8859-1", "ação".encode("latin-1")),
    ("text/html", b'<meta charset="iso-8859-1">' + "ação".encode("latin-1")),
])
def test_accents_survive_any_declared_or_missing_charset(content_type, body):
    assert body.decode(osint._charset(content_type, body)).endswith("ação")


def test_dns_ignores_cname_on_the_way(monkeypatch):
    monkeypatch.setattr(osint, "_json", lambda url, **k: ({"Answer": [{"type": 5, "data": "cdn.exemplo.net."},
                                                                      {"type": 1, "data": "203.0.113.10"}]}, url))
    assert osint._doh("www.exemplo.com", "A") == ["203.0.113.10"]


def test_certs_ignores_other_domains_with_the_same_ending(monkeypatch):
    monkeypatch.setattr(osint, "_json", lambda url, **k: ([{"name_value": "a.exemplo.com\nmeuexemplo.com"}], url))
    assert [n["name"] for n in osint.certs("exemplo.com")["names"]] == ["a.exemplo.com"]


@pytest.mark.parametrize("page,text", [
    ('<p>antes <a title="x > y" href="/z">link</a> depois</p>', "antes link depois"),
    ('<div data-html="<b>oculto</b> > fim">visível</div>', "visível"),
    ("<!-- a > b --><p>1 &lt; 2 &amp; 3</p><script>if (a > b) {}</script>", "1 < 2 & 3"),
])
def test_attributes_do_not_leak_into_the_page_text(page, text):
    assert osint._text(page.encode(), "utf-8")[1] == text
