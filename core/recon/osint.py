"""OSINT do Agente Zero: reunir e verificar informação pública sobre domínios, IPs, URLs e páginas.

Princípios
- Alvos: infraestrutura e publicações (domínio, IP público, URL). A pesquisa de
  pessoas e empresas fica em `people.py`, sempre dentro de um caso com motivo.
- Fontes passivas e abertas, sem chave: DNS-over-HTTPS (Cloudflare), RDAP (registro), crt.sh
  (transparência de certificados), Shodan InternetDB (exposição), Internet Archive, Wikipédia.
  A consulta revela o ALVO a esses serviços — por isso a sessão pede liberação uma vez.
- Toda resposta leva a origem (URL) e a hora da coleta; o dossiê guarda isso num arquivo local
  para a informação poder ser conferida depois.
- `http_profile` e `fetch` contatam o alvo diretamente (um GET comum); nunca alvos da rede própria.
"""
from __future__ import annotations

import codecs
import hashlib
import html
import ipaddress
import json
import os
import re
import socket
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit

import requests
from urllib3.exceptions import HTTPError

from ..guard import command_policy
from ..integrations.net_client import _PRIVATE
from ..runtime_paths import data_directory

SOURCES = ("cloudflare-dns.com", "rdap.org", "crt.sh", "internetdb.shodan.io", "archive.org",
           "web.archive.org", "wikipedia.org")
USER_AGENT = "AgenteZero-OSINT/1.0 (uso defensivo; home-lab)"
MAX_BODY = 600_000
MAX_CERTS_BODY = 8_000_000            # domínios grandes têm respostas longas no crt.sh; cortar quebra o JSON
MAX_REDIRECTS = 4
_RTYPES = {"A": 1, "NS": 2, "CNAME": 5, "SOA": 6, "MX": 15, "TXT": 16, "AAAA": 28, "DS": 43, "CAA": 257}
MAX_SUBDOMAINS = 60
# (trecho no MX ou TXT, serviço que o domínio usa)
_SERVICES = (("google.com", "Google Workspace"), ("google-site-verification", "Google (verificação)"),
             ("outlook.com", "Microsoft 365"), ("ms=ms", "Microsoft 365"), ("zoho", "Zoho"),
             ("amazonses", "Amazon SES"), ("sendgrid", "SendGrid"), ("mailgun", "Mailgun"),
             ("mcsv.net", "Mailchimp"), ("facebook-domain-verification", "Meta"),
             ("atlassian-domain-verification", "Atlassian"), ("protonmail", "Proton Mail"),
             ("mx.cloudflare.net", "Cloudflare Email Routing"))
SECURITY_HEADERS = ("strict-transport-security", "content-security-policy", "x-frame-options",
                    "x-content-type-options", "referrer-policy", "permissions-policy")
_DOMAIN = re.compile(r"(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}")
_INTERNAL_SUFFIX = (".local", ".lan", ".casa", ".home", ".internal", ".home.arpa", ".localhost", ".test")


class OsintError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def domain(value: str) -> str:
    raw = (value or "").strip().lower().rstrip(".")
    raw = re.sub(r"^[a-z]+://", "", raw).split("/")[0].split("@")[-1].split(":")[0]
    if raw.startswith("www."):
        raw = raw[4:]
    if not _DOMAIN.fullmatch(raw) or raw.endswith(_INTERNAL_SUFFIX):
        raise OsintError("Informe um domínio público válido (ex.: exemplo.com.br).")
    return raw


def public_ip(value: str) -> str:
    try:
        ip = ipaddress.ip_address((value or "").strip())
    except ValueError as exc:
        raise OsintError("IP inválido.") from exc
    if not ip.is_global or any(ip in net for net in _PRIVATE):
        raise OsintError("Só IPs públicos. Para a rede própria use node.audit / net.check.")
    return str(ip)


def kind(target: str) -> str:
    raw = (target or "").strip()
    try:
        ipaddress.ip_address(raw)
        return "ip"
    except ValueError:
        return "url" if "://" in raw and "/" in raw.split("://", 1)[1].strip("/") else "domain"


def _get(url: str, *, accept: str = "application/json", timeout: int = 20, redirects: bool = False,
         limit: int = MAX_BODY):
    host = (urlsplit(url).hostname or "").lower()
    if urlsplit(url).scheme != "https" or not any(host == s or host.endswith("." + s) for s in SOURCES):
        raise OsintError("Fonte não permitida.")
    try:
        with requests.Session() as s:
            s.trust_env = False
            r = s.get(url, timeout=(6, timeout), allow_redirects=redirects, stream=True,
                      headers={"Accept": accept, "User-Agent": USER_AGENT})
            body = r.raw.read(limit, decode_content=True)
            return r.status_code, body.decode(r.encoding or "utf-8", errors="replace"), r.url
    except (requests.RequestException, HTTPError) as exc:
        raise OsintError(f"Fonte indisponível agora ({type(exc).__name__}).") from exc


def _json(url: str, **kwargs):
    status, body, final = _get(url, **kwargs)
    if status == 404:
        return None, final
    if status >= 400:
        raise OsintError(f"A fonte respondeu {status}.")
    try:
        return json.loads(body), final
    except ValueError as exc:
        raise OsintError("A fonte devolveu algo que não é JSON.") from exc


def _evidence(source: str, url: str) -> dict:
    return {"source": source, "url": url, "fetched_at": _now()}


# ---------------------------------------------------------------------------
# DNS
# ---------------------------------------------------------------------------
def _doh(name: str, rtype: str) -> list[str]:
    data, _ = _json(f"https://cloudflare-dns.com/dns-query?name={quote(name)}&type={rtype}",
                    accept="application/dns-json")
    # A resposta traz também os CNAME do caminho: só interessa o tipo pedido.
    return [str(a["data"]).strip('"') for a in (data or {}).get("Answer", [])
            if a.get("data") and a.get("type") == _RTYPES[rtype]]


def dns_records(target: str) -> dict:
    """Registros DNS públicos e postura de e-mail (SPF/DMARC) de um domínio."""
    d = domain(target)
    records = {t: _doh(d, t) for t in ("A", "AAAA", "MX", "NS", "TXT", "CAA", "SOA")}
    dmarc = [t for t in _doh("_dmarc." + d, "TXT") if "v=dmarc1" in t.lower()]
    spf = [t.replace('" "', "") for t in records["TXT"] if t.lower().startswith("v=spf1")]
    findings = []
    if records["MX"]:
        if not spf:
            findings.append("sem SPF: qualquer servidor pode enviar e-mail em nome do domínio")
        elif spf[0].rstrip().endswith("+all"):
            findings.append("SPF com +all: aceita qualquer remetente")
        if not dmarc:
            findings.append("sem DMARC: e-mails forjados não são rejeitados nem reportados")
        elif "p=none" in dmarc[0].lower():
            findings.append("DMARC em p=none: só monitora, não bloqueia falsificação")
    if not records["CAA"]:
        findings.append("sem CAA: qualquer autoridade pode emitir certificado para o domínio")
    clues = " ".join(records["MX"] + records["TXT"]).lower()
    services = list(dict.fromkeys(name for clue, name in _SERVICES if clue in clues))
    return {"target": d, "records": {k: v[:20] for k, v in records.items() if v},
            "spf": spf[:1], "dmarc": dmarc[:1], "findings": findings,
            "dnssec": bool(_doh(d, "DS")),
            "mta_sts": any(t.lower().startswith("v=stsv1") for t in _doh("_mta-sts." + d, "TXT")),
            "services": services,
            **_evidence("Cloudflare DNS-over-HTTPS", f"https://cloudflare-dns.com/dns-query?name={d}")}


# ---------------------------------------------------------------------------
# Registro (RDAP, o sucessor do WHOIS)
# ---------------------------------------------------------------------------
def _events(data: dict) -> dict:
    return {e.get("eventAction"): str(e.get("eventDate", ""))[:10] for e in data.get("events", [])
            if e.get("eventAction")}


def _entities(data: dict) -> list[dict]:
    out = []
    for e in data.get("entities", [])[:8]:
        name = None
        for item in (e.get("vcardArray") or [None, []])[1]:
            if item and item[0] in ("fn", "org") and item[3]:
                name = item[3] if isinstance(item[3], str) else str(item[3])
                break
        out.append({"roles": e.get("roles", []), "name": name or e.get("handle")})
    return out


def whois(target: str) -> dict:
    """Quem registrou um domínio ou a quem pertence um IP público (RDAP)."""
    if kind(target) == "ip":
        ip = public_ip(target)
        data, url = _json(f"https://rdap.org/ip/{ip}", redirects=True, accept="application/rdap+json")
        if not data:
            return {"target": ip, "found": False, **_evidence("RDAP", url)}
        return {"target": ip, "found": True, "network": data.get("name"), "handle": data.get("handle"),
                "range": f"{data.get('startAddress')} - {data.get('endAddress')}", "country": data.get("country"),
                "type": data.get("type"), "entities": _entities(data), "events": _events(data),
                **_evidence("RDAP", url)}
    d = domain(target)
    data, url = _json(f"https://rdap.org/domain/{d}", redirects=True, accept="application/rdap+json")
    if not data:
        return {"target": d, "found": False, "note": "sem registro RDAP (TLD sem RDAP ou domínio inexistente)",
                **_evidence("RDAP", url)}
    events = _events(data)
    findings = []
    expires = events.get("expiration")
    if expires:
        try:
            days = (datetime.fromisoformat(expires).replace(tzinfo=timezone.utc) - datetime.now(timezone.utc)).days
            if days < 30:
                findings.append(f"registro do domínio vence em {days} dias")
        except ValueError:
            pass
    created = events.get("registration")
    if created and created >= (datetime.now(timezone.utc).replace(year=datetime.now(timezone.utc).year - 1)
                               .strftime("%Y-%m-%d")):
        findings.append("domínio registrado há menos de 1 ano (sinal comum em golpes; confira o contexto)")
    return {"target": d, "found": True, "status": data.get("status", [])[:6], "events": events,
            "nameservers": [n.get("ldhName", "").lower() for n in data.get("nameservers", [])][:8],
            "entities": _entities(data), "findings": findings, **_evidence("RDAP", url)}


# ---------------------------------------------------------------------------
# Subdomínios pela transparência de certificados
# ---------------------------------------------------------------------------
def certs(target: str) -> dict:
    """Nomes (subdomínios) que já apareceram em certificados emitidos para o domínio (crt.sh)."""
    d = domain(target)
    url = f"https://crt.sh/?q=%25.{quote(d)}&output=json"
    data, _ = _json(url, timeout=45, limit=MAX_CERTS_BODY)
    names: dict[str, str] = {}
    issuers: dict[str, int] = {}
    for row in data or []:
        issuer = re.search(r"O=([^,]+)", row.get("issuer_name", ""))
        if issuer:
            issuers[issuer.group(1).strip('"')] = issuers.get(issuer.group(1).strip('"'), 0) + 1
        for name in str(row.get("name_value", "")).lower().split("\n"):
            name = name.strip().lstrip("*.")
            if (name == d or name.endswith("." + d)) and _DOMAIN.fullmatch(name):
                seen = str(row.get("not_before", ""))[:10]
                names[name] = max(names.get(name, ""), seen)
    ordered = sorted(names.items(), key=lambda kv: kv[1], reverse=True)
    interesting = [n for n, _ in ordered if re.search(
        r"(^|[.-])(admin|vpn|dev|test|staging|hml|homolog|git|jenkins|grafana|db|backup|old|internal|intranet|api)([.-])", n)]
    return {"target": d, "certificates": len(data or []), "names_total": len(names),
            "names": [{"name": n, "last_cert": when} for n, when in ordered[:80]],
            "interesting": interesting[:25], "issuers": dict(sorted(issuers.items(), key=lambda kv: -kv[1])[:6]),
            **_evidence("crt.sh (Certificate Transparency)", url)}


def _lookup(name: str) -> dict:
    addresses = _doh(name, "A") or _doh(name, "AAAA")
    alias = [] if addresses else _doh(name, "CNAME")
    return {"name": name, "ips": addresses[:4], "alias": alias[0].rstrip(".") if alias else None}


def subdomains(target: str) -> dict:
    """Subdomínios vistos em certificados que ainda respondem no DNS, e apontamentos quebrados."""
    found = certs(target)
    names = [n["name"] for n in found["names"] if n["name"] != found["target"]][:MAX_SUBDOMAINS]
    rows, failed = [], 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        for job in [pool.submit(_lookup, name) for name in names]:
            try:
                rows.append(job.result())
            except OsintError:
                failed += 1
    active = [{"name": r["name"], "ips": r["ips"]} for r in rows if r["ips"]]
    broken = [{"name": r["name"], "alias": r["alias"]} for r in rows if not r["ips"] and r["alias"]]
    internal = [r["name"] for r in active if any(ipaddress.ip_address(ip).is_private for ip in r["ips"])]
    findings = []
    if broken:
        findings.append(f"{len(broken)} subdomínio(s) apontam para um nome que não resolve: confirme se o serviço "
                        "de destino foi cancelado, porque outra pessoa pode assumi-lo")
    if internal:
        findings.append("DNS público revela IP interno: " + ", ".join(internal[:5]))
    return {"target": found["target"], "names_total": found["names_total"], "checked": len(names),
            "active_total": len(active), "active": active[:40], "broken_alias": broken[:15],
            "lookup_failed": failed, "findings": findings,
            **_evidence("crt.sh + Cloudflare DNS-over-HTTPS", found["url"])}


# ---------------------------------------------------------------------------
# Exposição de um IP público
# ---------------------------------------------------------------------------
def exposure(target: str) -> dict:
    """Portas, serviços e vulnerabilidades conhecidas que a internet já viu num IP público (Shodan InternetDB)."""
    ip = public_ip(target)
    url = f"https://internetdb.shodan.io/{ip}"
    data, _ = _json(url)
    try:
        reverse = socket.gethostbyaddr(ip)[0]
    except OSError:
        reverse = None
    if not data:
        return {"target": ip, "seen": False, "reverse_dns": reverse,
                "note": "nenhum serviço indexado para este IP", **_evidence("Shodan InternetDB", url)}
    findings = []
    risky = sorted(set(data.get("ports", [])) & {21, 23, 135, 139, 445, 1433, 3306, 3389, 5432, 5900, 6379, 9200, 27017})
    if risky:
        findings.append("portas sensíveis visíveis da internet: " + ", ".join(map(str, risky)))
    if data.get("vulns"):
        findings.append(f"{len(data['vulns'])} CVE(s) associadas às versões detectadas (confirmar antes de agir)")
    return {"target": ip, "seen": True, "ports": sorted(data.get("ports", []))[:60],
            "hostnames": data.get("hostnames", [])[:20], "software": data.get("cpes", [])[:20],
            "tags": data.get("tags", []), "vulns": data.get("vulns", [])[:40], "reverse_dns": reverse,
            "findings": findings, **_evidence("Shodan InternetDB", url)}


# ---------------------------------------------------------------------------
# Histórico (Internet Archive) e Wikipédia
# ---------------------------------------------------------------------------
def wayback(target: str) -> dict:
    """Desde quando um site/página existe e a captura mais recente no Internet Archive."""
    raw = (target or "").strip()
    subject = raw if kind(raw) == "url" else domain(raw)
    base = f"https://web.archive.org/cdx/search/cdx?url={quote(subject, safe='')}&output=json&fl=timestamp,original,statuscode"
    first, _ = _json(base + "&limit=1", timeout=40)
    last, _ = _json(base + "&limit=-1", timeout=40)

    def row(data):
        if not data or len(data) < 2:
            return None
        ts, original, status = data[1][0], data[1][1], data[1][2]
        return {"date": f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}", "status": status,
                "snapshot": f"https://web.archive.org/web/{ts}/{original}"}
    return {"target": subject, "first": row(first), "last": row(last), "archived": bool(row(first)),
            **_evidence("Internet Archive (Wayback Machine)", base)}


def wiki(query: str, lang: str = "pt") -> dict:
    """Resumo de enciclopédia aberta para conferir um fato ou contexto (Wikipédia)."""
    lang = lang if re.fullmatch(r"[a-z]{2,3}", lang or "") else "pt"
    q = (query or "").strip()
    if len(q) < 2 or len(q) > 200:
        raise OsintError("Consulta inválida.")
    url = (f"https://{lang}.wikipedia.org/w/api.php?action=query&format=json&generator=search&gsrlimit=3"
           f"&prop=extracts&exintro=1&explaintext=1&exchars=900&gsrsearch={quote(q)}")
    data, _ = _json(url)
    pages = sorted(((data or {}).get("query", {}).get("pages", {}) or {}).values(), key=lambda p: p.get("index", 9))
    return {"query": q, "results": [{"title": p.get("title"), "extract": (p.get("extract") or "")[:900],
                                     "url": f"https://{lang}.wikipedia.org/wiki/{quote(str(p.get('title', '')).replace(' ', '_'))}"}
                                    for p in pages[:3]],
            **_evidence(f"Wikipédia ({lang})", url)}


# ---------------------------------------------------------------------------
# Contato direto com o alvo (um GET comum)
# ---------------------------------------------------------------------------
def _public_url(url: str) -> str:
    """Só http(s) para um domínio público que resolve apenas para IPs públicos."""
    parts = urlsplit(url if "://" in url else "https://" + url)
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username:
        raise OsintError("URL inválida.")
    domain(parts.hostname)
    try:
        addresses = {i[4][0] for i in socket.getaddrinfo(parts.hostname, None)}
    except OSError as exc:
        raise OsintError("Não consegui resolver o endereço.") from exc
    if any(not ipaddress.ip_address(a).is_global for a in addresses):
        raise OsintError("O endereço aponta para rede privada; não acesso.")
    return parts.geturl()


def _direct(url: str, limit: int = MAX_BODY):
    """GET comum. Cada redirecionamento é validado ANTES de ser seguido."""
    current, history = _public_url(url), []
    try:
        with requests.Session() as s:
            s.trust_env = False
            while True:
                r = s.get(current, timeout=(6, 20), allow_redirects=False, stream=True,
                          headers={"User-Agent": "Mozilla/5.0 (compatible; AgenteZero-OSINT/1.0)",
                                   "Accept": "text/html,*/*;q=0.5", "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.5"})
                if not r.is_redirect:
                    break
                r.close()
                history.append(r)
                if len(history) > MAX_REDIRECTS:
                    raise OsintError("Redirecionamentos demais.")
                current = _public_url(urljoin(current, r.headers["location"]))
            body = r.raw.read(limit, decode_content=True)
            r.history = history
            return r, body
    except (requests.RequestException, HTTPError) as exc:
        raise OsintError(f"O site não respondeu ({type(exc).__name__}).") from exc


def _charset(content_type: str, body: bytes) -> str:
    """Codificação declarada no cabeçalho ou na página; sem declaração, UTF-8 se o conteúdo for válido."""
    found = re.search(r"charset=[\"']?([\w-]+)", content_type or "", re.I) or \
        re.search(r"charset=[\"']?([\w-]+)", body[:4096].decode("latin-1"), re.I)
    if found:
        try:
            return codecs.lookup(found.group(1)).name
        except LookupError:
            pass
    try:
        codecs.getincrementaldecoder("utf-8")().decode(body)      # tolera um caractere cortado no fim
        return "utf-8"
    except UnicodeDecodeError:
        return "cp1252"


class _TextOnly(HTMLParser):
    """Só o texto da página. Um '>' ou uma tag dentro de um atributo não vaza para o texto."""
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _text(body: bytes, encoding: str | None) -> tuple[str, str]:
    raw = body.decode(encoding or "utf-8", errors="replace")
    title = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
    clean = re.sub(r"(?is)<(script|style|noscript|svg|head)\b[^>]*>.*?</\1>", " ", raw)
    parser = _TextOnly()
    parser.feed(clean)
    parser.close()
    clean = re.sub(r"\s+", " ", " ".join(parser.parts)).strip()
    return html.unescape(title.group(1)).strip()[:200] if title else "", clean


def http_profile(url: str) -> dict:
    """Perfil de um site: redirecionamentos, servidor, cabeçalhos de segurança e título. Um GET comum."""
    r, body = _direct(url, 200_000)
    headers = {k.lower(): v for k, v in r.headers.items()}
    title, _ = _text(body, _charset(headers.get("content-type", ""), body))
    missing = [h for h in SECURITY_HEADERS if h not in headers]
    findings = []
    if urlsplit(r.url).scheme != "https":
        findings.append("o site termina em HTTP sem criptografia")
    if "strict-transport-security" in missing and urlsplit(r.url).scheme == "https":
        findings.append("sem HSTS")
    if "content-security-policy" in missing:
        findings.append("sem Content-Security-Policy")
    for leak in ("server", "x-powered-by", "x-aspnet-version"):
        if re.search(r"\d+\.\d+", headers.get(leak, "")):
            findings.append(f"cabeçalho {leak} revela versão: {headers[leak][:60]}")
    return {"target": url, "final_url": r.url, "status": r.status_code,
            "redirects": [h.headers.get("location", "")[:200] for h in r.history][:5],
            "server": headers.get("server"), "powered_by": headers.get("x-powered-by"), "title": title,
            "security_headers_present": [h for h in SECURITY_HEADERS if h in headers],
            "security_headers_missing": missing, "findings": findings,
            **_evidence("consulta direta ao site", r.url)}


def read_page(url: str) -> tuple[requests.Response, bytes, str, str]:
    """(resposta, corpo, título, texto) de uma página pública de texto."""
    r, body = _direct(url)
    content_type = r.headers.get("content-type", "text/html").lower()
    if "html" not in content_type and "text" not in content_type:
        raise OsintError("O endereço não devolveu uma página de texto.")
    title, text = _text(body, _charset(content_type, body))
    return r, body, title, text


def fetch(url: str, find: str = "") -> dict:
    """Lê o texto de uma página pública para conferir uma informação na fonte. Guarda o hash do conteúdo."""
    r, body, title, text = read_page(url)
    result = {"target": url, "final_url": r.url, "status": r.status_code, "title": title,
              "chars_total": len(text), "sha256": hashlib.sha256(body).hexdigest(),
              **_evidence("leitura direta da página", r.url)}
    needle = (find or "").strip().lower()
    if needle:
        hits = [m.start() for m in re.finditer(re.escape(needle), text.lower())][:6]
        result["found"] = bool(hits)
        result["excerpts"] = [command_policy.redact(text[max(0, h - 220):h + 320], 560) for h in hits]
    else:
        result["text"] = command_policy.redact(text[:7000], 7000)
        result["truncated"] = len(text) > 7000
    return result


# ---------------------------------------------------------------------------
# Dossiê: junta tudo, com as fontes, num arquivo local
# ---------------------------------------------------------------------------
def cases_directory():
    path = data_directory() / "osint"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _step(name: str, fn, *args) -> dict:
    try:
        return fn(*args)
    except OsintError as exc:
        return {"error": str(exc), "source": name, "fetched_at": _now()}
    except Exception as exc:  # noqa: BLE001 — uma fonte fora do ar não derruba o dossiê
        return {"error": f"falha na fonte ({type(exc).__name__})", "source": name, "fetched_at": _now()}


def dossier(target: str, progress=None) -> dict:
    """Reúne todas as fontes sobre um domínio ou IP público, lista os achados e salva o dossiê com as origens."""
    say = progress or (lambda text: None)
    sections: dict[str, dict] = {}
    if kind(target) == "ip":
        subject = public_ip(target)
        plan = [("registro", whois, subject), ("exposição", exposure, subject)]
    else:
        subject = domain(target)
        plan = [("dns", dns_records, subject), ("registro", whois, subject), ("certificados", certs, subject),
                ("histórico", wayback, subject), ("site", http_profile, "https://" + subject)]
    for name, fn, arg in plan:
        say(f"consultando {name}…")
        sections[name] = _step(name, fn, arg)
    for ip in (sections.get("dns", {}).get("records", {}).get("A", []) or [])[:3]:
        say(f"exposição do IP {ip}…")
        sections[f"exposição {ip}"] = _step("exposição", exposure, ip)
        sections[f"dono do IP {ip}"] = _step("registro", whois, ip)
    findings = [f"[{name}] {f}" for name, sec in sections.items() for f in sec.get("findings", [])]
    failed = [name for name, sec in sections.items() if sec.get("error")]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    stem = str(cases_directory() / f"{re.sub(r'[^a-z0-9.-]', '_', subject)}-{stamp}")
    record = {"target": subject, "created_at": _now(), "findings": findings, "sections": sections}
    open(stem + ".json", "w", encoding="utf-8").write(json.dumps(record, ensure_ascii=False, indent=1))
    lines = [f"# Dossiê OSINT — {subject}", "", f"Coletado em {record['created_at']} pelo Agente Zero (fontes públicas).", "",
             "## Achados", *([f"- {f}" for f in findings] or ["- nada que exija atenção nas fontes consultadas"]), ""]
    for name, sec in sections.items():
        lines += [f"## {name}", f"Fonte: {sec.get('source', '?')} — {sec.get('url', '')} — {sec.get('fetched_at', '')}", "",
                  "```json", json.dumps({k: v for k, v in sec.items() if k not in ("source", "url", "fetched_at")},
                                        ensure_ascii=False, indent=1)[:6000], "```", ""]
    open(stem + ".md", "w", encoding="utf-8").write("\n".join(lines))
    summary = {"target": subject, "findings": findings, "sources_failed": failed,
               # cite estas fontes e a data ao relatar
               "sources": [{"part": name, "source": sec.get("source"), "fetched_at": sec.get("fetched_at")}
                           for name, sec in sections.items() if not sec.get("error")][:8],
               "saved_to": stem + ".md"}
    if "dns" in sections:
        summary["ips"] = sections["dns"].get("records", {}).get("A", [])[:5]
        summary["mail"] = sections["dns"].get("records", {}).get("MX", [])[:3]
    if "registro" in sections:
        summary["registration"] = {k: sections["registro"].get(k) for k in ("events", "nameservers", "network", "country")
                                   if sections["registro"].get(k)}
    if "certificados" in sections and not sections["certificados"].get("error"):
        summary["subdomains_total"] = sections["certificados"].get("names_total")
        summary["subdomains_interesting"] = sections["certificados"].get("interesting", [])[:12]
    for name, sec in sections.items():
        if name.startswith("exposição") and sec.get("seen"):
            summary.setdefault("exposed", []).append({"ip": sec["target"], "ports": sec.get("ports", [])[:20],
                                                      "vulns": len(sec.get("vulns", []))})
    return summary


def cases(limit: int = 20) -> dict:
    files = sorted(cases_directory().glob("*.md"), key=lambda f: f.stat().st_mtime, reverse=True)[:max(1, min(limit, 50))]
    return {"directory": str(cases_directory()),
            "cases": [{"file": f.name, "size": f.stat().st_size,
                       "when": datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).strftime("%Y-%m-%d %H:%M")}
                      for f in files]}


def case_read(name: str) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,160}\.md", name or ""):
        raise OsintError("Nome de dossiê inválido.")
    path = cases_directory() / name
    if not path.is_file():
        raise OsintError("Dossiê não encontrado.")
    return {"file": name, "text": path.read_text(encoding="utf-8", errors="replace")[:9000]}


def enabled_by_default() -> bool:
    return os.getenv("OSINT_ALWAYS_ON", "false").lower() == "true"
