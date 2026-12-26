"""Pesquisa na web (SearXNG do lab), conferência com várias fontes e correções do OSINT."""
import json
from types import SimpleNamespace

import pytest

from core import osint, session_agent, web_search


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
