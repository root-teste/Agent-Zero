"""Pesquisa na web e conferência de fatos com várias fontes, para o OSINT do Agente Zero.

- A busca usa um SearXNG do próprio lab (SEARXNG_URL); sem ele, as duas ferramentas não aparecem.
- A pergunta sai do lab para os buscadores que o SearXNG consulta. Por isso fica atrás da liberação do OSINT e
  é recusada quando contém segredo, IP privado, nome interno, e-mail ou CPF.
- `verify` lê páginas de sites diferentes e devolve os trechos que tratam do assunto. Não dá veredito: quem
  responde compara os trechos, e vários sites podem repetir a mesma origem.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor, wait
from urllib.parse import urlsplit

import requests
from urllib3.exceptions import HTTPError

from ..guard import command_policy
from . import osint

MAX_BODY = 2_000_000
READ_DEADLINE = 45                   # segundos para ler todas as páginas de uma conferência
MAX_SOURCES = 5
NEWS_READ = 4
PASSAGE_CHARS = 420
_ACRONYM_IA = re.compile(r"\bIA\b")           # só em maiúsculas: "ia" também é verbo
_NEWS_FILLER = {"noticia", "noticias", "manchete", "manchetes", "news", "headlines", "recente", "recentes", "ultima",
                "ultimas", "ultimo", "ultimos", "hoje", "semana", "novidades", "atual", "atuais"}
_DATE_IN_PAGE = re.compile(r"(?:article:published_time[\"'][^>]{0,80}?content=|\"datePublished\"\s*:\s*)[\"']"
                           r"(\d{4}-\d{2}-\d{2})")
_DATE_IN_URL = re.compile(r"/(20\d{2})/(\d{2})/(\d{2})/")
_YEAR = re.compile(r"\b(19|20)\d{2}\b")
_NEWS = re.compile(r"\b(noticias|manchetes|news|headlines)\b")
PERIODS = ("day", "month", "year")
_IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_CPF = re.compile(r"\b\d{3}\.?\d{3}\.?\d{3}-?\d{2}\b")
_INTERNAL_NAME = re.compile(r"\b[\w-]+(?:" + "|".join(re.escape(s) for s in osint._INTERNAL_SUFFIX) + r")\b", re.I)
_SECOND_LEVEL = {"com", "org", "gov", "net", "edu", "co", "ac", "jus", "leg", "mil", "blog", "art"}
_STOPWORDS = frozenset(
    "a ao aos as com como da das de do dos e ela ele em entre era essa esse esta este foi ha isso isto ja mais mas "
    "na nas nao no nos o os ou para pela pelo por qual quais quando quanto quantos que quem se sem ser seu sua sao "
    "sobre tem um uma voce the of and in on is are was were what when who how for to it at by from with this that "
    "verdade confira verifique pesquise".split())


def base_url() -> str:
    return os.getenv("SEARXNG_URL", "").strip().rstrip("/")


def configured() -> bool:
    return bool(base_url())


def _clean_query(value: str) -> str:
    query = re.sub(r"\s+", " ", value or "").strip()
    if not 2 <= len(query) <= 300:
        raise osint.OsintError("Consulta inválida (2 a 300 caracteres).")
    if command_policy.redact(query) != query:
        raise osint.OsintError("A consulta parece conter um segredo; não envio para a internet.")
    if _EMAIL.search(query) or _CPF.search(query):
        raise osint.OsintError("A consulta contém e-mail ou CPF; não envio dado pessoal aos buscadores.")
    for found in _IPV4.findall(query):
        try:
            private = not ipaddress.ip_address(found).is_global
        except ValueError:
            continue
        if private:
            raise osint.OsintError("A consulta contém um IP interno; refaça sem ele.")
    if _INTERNAL_NAME.search(query):
        raise osint.OsintError("A consulta contém um nome interno do lab; refaça sem ele.")
    return query


def _searxng(params: dict) -> dict:
    base = base_url()
    if not base:
        raise osint.OsintError("Busca na web não configurada (SEARXNG_URL no .env).")
    try:
        with requests.Session() as s:
            s.trust_env = False
            r = s.get(base + "/search", params={**params, "format": "json"}, timeout=(4, 25),
                      allow_redirects=False, stream=True, headers={"Accept": "application/json"})
            body = r.raw.read(MAX_BODY, decode_content=True)
    except (requests.RequestException, HTTPError) as exc:
        raise osint.OsintError(f"O buscador não respondeu ({type(exc).__name__}).") from exc
    if r.status_code == 403:
        raise osint.OsintError("O SearXNG recusou: falta liberar 'json' em search.formats no settings.yml.")
    if r.status_code != 200:
        raise osint.OsintError(f"O buscador respondeu {r.status_code}.")
    try:
        data = json.loads(body)
    except ValueError as exc:
        raise osint.OsintError("O buscador devolveu algo que não é JSON.") from exc
    if not isinstance(data, dict):
        raise osint.OsintError("O buscador devolveu uma resposta inesperada.")
    return data


def site_of(url: str) -> str:
    """Domínio principal, para não contar duas páginas do mesmo site como duas fontes."""
    labels = (urlsplit(url).hostname or "").lower().split(".")
    keep = 3 if len(labels) > 2 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL else 2
    return ".".join(labels[-keep:])


def wants_news(text: str) -> bool:
    return bool(_NEWS.search(_fold(text or "")))


def search(query: str, period: str = "", lang: str = "pt-BR", limit: int = 8, news: bool = False) -> dict:
    """Páginas encontradas para a consulta: título, endereço, resumo do buscador e data, quando houver.

    Com `news`, ou quando a consulta pede notícias, usa os buscadores de notícias, no último mês se não houver
    período nem ano na consulta. Se não vier nada, tenta sem o limite de data e depois a busca comum, com aviso.
    """
    q = _clean_query(query)
    params = {"q": q, "language": lang if re.fullmatch(r"[a-z]{2,3}(-[A-Z]{2})?|all", lang or "") else "pt-BR"}
    if period:
        if period not in PERIODS:
            raise osint.OsintError("Período inválido (day, month ou year).")
        params["time_range"] = period
    attempts = [params]
    if news or wants_news(q):
        # os buscadores de notícias leem "IA" como sigla qualquer
        attempts.insert(0, {**params, "q": _ACRONYM_IA.sub("inteligência artificial", q), "categories": "news"})
        if not period and not _YEAR.search(q):        # sem data pedida, notícia é a do último mês
            attempts.insert(0, {**attempts[0], "time_range": "month"})
    news_failed: list = []
    for sent in attempts:
        data = _searxng(sent)
        if data.get("results") or sent is params:
            break
        news_failed += data.get("unresponsive_engines") or []
    kind = "notícias" if "categories" in sent else "páginas"
    results, seen = [], set()
    for row in data.get("results") or []:
        url = str(row.get("url") or "")
        if urlsplit(url).scheme not in ("http", "https") or url.split("#")[0].rstrip("/") in seen:
            continue
        seen.add(url.split("#")[0].rstrip("/"))
        item = {"title": str(row.get("title") or "")[:160], "url": url[:500], "site": site_of(url),
                "snippet": command_policy.redact(str(row.get("content") or ""), 300)}
        if row.get("publishedDate"):
            item["published"] = str(row["publishedDate"])[:10]
        results.append(item)
        if len(results) >= max(1, min(limit, 15)):
            break
    failed = list(dict.fromkeys(str(e[0]) for e in news_failed + list(data.get("unresponsive_engines") or []) if e))
    out = {"query": q, "kind": kind, "results": results, "engines_failed": failed[:8],
           "note": "resumos do buscador servem para escolher páginas; confirme lendo a fonte",
           **osint._evidence("SearXNG do lab", "")}
    if sent.get("time_range"):
        out["period"] = sent["time_range"]
    if len(attempts) > 1 and kind == "páginas":
        out["note"] = "os buscadores de notícias não trouxeram nada; estas são páginas comuns. " + out["note"]
    if not results:
        out["note"] = ("os buscadores falharam; isso não quer dizer que o assunto não existe" if failed
                       else "nenhum resultado para esta consulta")
    return out


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()


def keywords(text: str) -> list[str]:
    text = _ACRONYM_IA.sub("inteligência artificial", text)
    words = re.findall(r"\w+", _fold(text))
    return list(dict.fromkeys(w for w in words if w not in _STOPWORDS and (len(w) > 2 or w.isdigit())))


def passages(text: str, terms: list[str], limit: int = 2) -> list[str]:
    """Trechos do texto que reúnem mais termos da pergunta, na ordem em que aparecem."""
    chunks, current = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", text):
        for piece in (sentence[i:i + PASSAGE_CHARS] for i in range(0, len(sentence), PASSAGE_CHARS)):
            if current and len(current) + len(piece) + 1 > PASSAGE_CHARS:
                chunks.append(current)
                current = piece
            else:
                current = f"{current} {piece}".strip()
    if current:
        chunks.append(current)
    scored = []
    for position, chunk in enumerate(chunks):
        words = set(re.findall(r"\w+", _fold(chunk)))
        hits = sum(t in words for t in terms)
        if hits >= min(2, len(terms)) and hits:
            scored.append((-hits, position, chunk))
    best = sorted(scored)[:limit]
    return [chunk for _, _, chunk in sorted(best, key=lambda item: item[1])]


def _published(body: bytes, url: str) -> str:
    """Data de publicação declarada pela página ou, na falta dela, a que está no endereço."""
    found = _DATE_IN_PAGE.search(body.decode("utf-8", errors="replace"))
    if found:
        return found.group(1)
    found = _DATE_IN_URL.search(url)
    return "-".join(found.groups()) if found else ""


def _about(items: list[dict], query: str) -> list[dict]:
    """Só os resultados cujo título ou resumo trata da consulta; os buscadores de notícias misturam assuntos."""
    terms = [t for t in keywords(query) if t not in _NEWS_FILLER]
    needed = min(2, len(terms))
    return [i for i in items if sum(t in keywords(f"{i['title']} {i['snippet']}") for t in terms) >= needed]


def _read(item: dict, terms: list[str]) -> dict:
    r, body, title, text = osint.read_page(item["url"])
    if r.status_code >= 400:
        raise osint.OsintError(f"a página respondeu {r.status_code}")
    found = [command_policy.redact(p, PASSAGE_CHARS) for p in passages(text, terms or keywords(item["title"]))]
    out = {"site": site_of(r.url), "title": (title or item["title"])[:160], "url": r.url[:500], "passages": found,
           "fetched_at": osint._now()}
    published = item.get("published") or _published(body, r.url)
    if published:
        out["published"] = published
    return out


def _read_all(items: list[dict], terms: list[str]) -> tuple[list[tuple[dict, dict]], list[dict]]:
    """Lê as páginas ao mesmo tempo, com prazo: [(resultado da busca, página lida)] e as que falharam."""
    done, failed = [], []
    if not items:
        return done, failed
    pool = ThreadPoolExecutor(max_workers=len(items))
    try:
        jobs = [(item, pool.submit(_read, item, terms)) for item in items]
        wait([job for _, job in jobs], timeout=READ_DEADLINE)
        for item, job in jobs:
            if not job.done():
                failed.append({"url": item["url"], "why": "demorou demais"})
                continue
            try:
                done.append((item, job.result()))
            except osint.OsintError as exc:
                failed.append({"url": item["url"], "why": str(exc)[:120]})
            except Exception as exc:  # noqa: BLE001 — uma página ruim não derruba as outras
                failed.append({"url": item["url"], "why": type(exc).__name__})
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return done, failed


def search_and_read(query: str, period: str = "", news: bool = False, progress=None) -> dict:
    """`search` para o agente: em notícias, também lê as primeiras páginas, porque só a manchete engana."""
    out = search(query, period, limit=15, news=news)
    if out["kind"] != "notícias" or not out["results"]:
        out["results"] = out["results"][:8]
        return out
    about = _about(out["results"], query)
    out["results"] = (about or out["results"])[:5]
    if progress:
        progress("lendo as primeiras notícias…")
    for item, page in _read_all(out["results"][:NEWS_READ], [])[0]:     # sem termos: usa os do título de cada notícia
        if page.get("published"):
            item["published"] = page["published"]
        if page["passages"]:
            item["passages"] = page["passages"]
            del item["snippet"]               # o resultado inteiro precisa caber no limite do modelo
    out["note"] = ("'passages' é o texto lido na página: baseie-se nele. Nas notícias sem 'passages', só o resumo do "
                   "buscador foi visto: diga isso e não afirme mais do que ele diz. Cite endereço e data; sem 'published', "
                   "diga que a data não foi informada")
    if not about:
        out["note"] = "nenhuma notícia parece tratar do assunto: confira antes de usar. " + out["note"]
    out["results"] = out.pop("results")          # por último: se algo for cortado, não é o aviso
    return out


def verify(claim: str, query: str = "", sources: int = 4, period: str = "", progress=None) -> dict:
    """Pesquisa uma afirmação ou pergunta, lê páginas de sites diferentes e devolve os trechos sobre o assunto."""
    say = progress or (lambda text: None)
    claim = _clean_query(claim)
    terms = keywords(claim)
    if not terms:
        raise osint.OsintError("Escreva a afirmação com as palavras principais.")
    wanted = max(2, min(sources, MAX_SOURCES))
    say("pesquisando na web…")
    found = search(query or claim, period=period, limit=15)
    candidates, used = [], set()
    for item in found["results"]:
        if item["site"] not in used:
            used.add(item["site"])
            candidates.append(item)
    candidates = candidates[:wanted + 2]          # duas de reserva para páginas que não abrem
    say(f"lendo {len(candidates)} páginas…")
    done, failed = _read_all(candidates, terms)
    pages = [page for _, page in done]
    relevant, sites = [], set()
    for page in pages:                            # dois endereços podem redirecionar para o mesmo site
        if page["passages"] and page["site"] not in sites:
            sites.add(page["site"])
            relevant.append(page)
    relevant = relevant[:wanted]
    if len(relevant) >= 2:
        note = ("compare os trechos: diga se confirmam, contradizem ou não respondem, e cite os endereços; "
                "sites podem repetir a mesma origem")
    elif relevant:
        note = "só uma fonte tratou do assunto: não dê como confirmado"
    else:
        note = "nenhuma página lida trata do assunto: diga que não foi possível verificar"
    return {"claim": claim, "query": found["query"], "sources_relevant": len(relevant), "note": note,
            "sources": relevant, "pages_without_answer": len(pages) - len(relevant), "failed": failed[:4],
            "engines_failed": found["engines_failed"], "fetched_at": osint._now()}
