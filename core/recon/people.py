"""OSINT de pessoas com registro de caso: perfis públicos, empresas, sanções e fotos.

- Toda busca pertence a um caso, aberto com motivo e base. Cada consulta fica registrada com fonte e data.
- Só fontes públicas e sem burlar login. Não coleta endereço, localização, telefone, e-mail, idade nem dados
  sensíveis, mesmo quando a fonte os oferece. Não identifica ninguém pelo rosto.
- Nome ou usuário igual não é a mesma pessoa: cada resultado sai como coincidência, e `links` só sobe a
  confiança com sinais independentes.
"""
from __future__ import annotations

import base64
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
from itertools import combinations
from pathlib import Path
from urllib.parse import urlsplit

import requests
from urllib3.exceptions import HTTPError

from ..guard import command_policy
from ..toolbox import file_tools
from ..lab import lab_keys
from . import osint, photo_meta
from .web_search import _fold

BASES = {"proprio": "a própria pessoa", "autorizado": "pessoa ou empresa que autorizou",
         "empresa": "empresa e seus sócios em registros oficiais", "publico": "pessoa pública no papel público",
         "antifraude": "conferir identidade contra golpe"}
MAIGRET_SITES = 300
MAIGRET_SECONDS = 240
# Sites que revelam dado sensível (vida sexual, saúde, religião) ficam fora.
MAIGRET_EXCLUDED = "dating,porn,erotic,medicine,religion"
_PROFILE_FIELDS = ("fullname", "bio", "website", "links", "bio_links", "created_at", "follower_count", "is_verified",
                   "company", "occupation")
_CASE_ID = re.compile(r"\d{8}-[0-9a-f]{6}")
_USERNAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{1,39}")
_INSTAGRAM = re.compile(r"[A-Za-z0-9_.]{1,30}")
_lock = threading.Lock()


# ---------------------------------------------------------------------------
# Caso
# ---------------------------------------------------------------------------
def _folder() -> Path:
    path = osint.cases_directory() / "pessoas"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _path(case: str) -> Path:
    if not _CASE_ID.fullmatch(case or ""):
        raise osint.OsintError("Caso inválido. Abra um com people.open.")
    path = _folder() / f"{case}.json"
    if not path.is_file():
        raise osint.OsintError("Caso não encontrado. Veja people.cases ou abra um com people.open.")
    return path


def _load(case: str) -> dict:
    return json.loads(_path(case).read_text(encoding="utf-8"))


def _save(path: Path, record: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def open_case(subject: str, purpose: str, basis: str) -> dict:
    """Abre um caso. O motivo e a base ficam no registro."""
    if basis not in BASES:
        raise osint.OsintError("Base inválida: use " + ", ".join(BASES) + ".")
    subject, purpose = (re.sub(r"\s+", " ", v or "").strip() for v in (subject, purpose))
    if len(subject) < 2 or len(purpose) < 10:
        raise osint.OsintError("Informe o alvo e o motivo da pesquisa (ao menos 10 caracteres).")
    case = f"{osint._now()[:10].replace('-', '')}-{secrets.token_hex(3)}"
    _save(_folder() / f"{case}.json", {"case": case, "subject": subject[:120], "purpose": purpose[:300],
                                       "basis": basis, "opened_at": osint._now(), "entries": []})
    return {"case": case, "subject": subject[:120], "basis": BASES[basis]}


def _record(case: str, tool: str, query: str, result: dict) -> dict:
    """Guarda a consulta no caso e devolve o resultado."""
    with _lock:
        path = _path(case)
        record = _load(case)
        record["entries"].append({"tool": tool, "query": query, **result})
        _save(path, record)
    return {"case": case, "query": query, **result}


def cases() -> dict:
    rows = []
    for path in sorted(_folder().glob("*.json"), reverse=True)[:30]:
        record = json.loads(path.read_text(encoding="utf-8"))
        rows.append({k: record[k] for k in ("case", "subject", "purpose", "basis", "opened_at")}
                    | {"entries": len(record["entries"])})
    return {"cases": rows}


def report(case: str) -> dict:
    """Relatório do caso em Markdown, com a origem de cada dado."""
    record = _load(case)
    lines = [f"# Caso {case} — {record['subject']}", "", f"Motivo: {record['purpose']}",
             f"Base: {BASES[record['basis']]}. Aberto em {record['opened_at']}.", ""]
    for entry in record["entries"]:
        body = {k: v for k, v in entry.items() if k not in ("tool", "query", "source", "url", "fetched_at")}
        lines += [f"## {entry['tool']}: {entry['query']}",
                  f"Fonte: {entry.get('source')} — {entry.get('url')} — {entry.get('fetched_at')}", "",
                  "```json", json.dumps(body, ensure_ascii=False, indent=1), "```", ""]
    out = _path(case).with_suffix(".md")
    out.write_text("\n".join(lines), encoding="utf-8")
    os.chmod(out, 0o600)
    return {"case": case, "subject": record["subject"], "purpose": record["purpose"],
            "consultas": [{"tool": e["tool"], "query": e["query"], "source": e.get("source"),
                           "fetched_at": e.get("fetched_at")} for e in record["entries"]][:30],
            "links": links(case)["links"], "saved_to": str(out)}


def delete(case: str) -> dict:
    path = _path(case)
    path.with_suffix(".md").unlink(missing_ok=True)
    path.unlink()
    return {"case": case, "deleted": True,
            "note": "o histórico da conversa ainda guarda os resultados mostrados no chat"}


# ---------------------------------------------------------------------------
# Rede
# ---------------------------------------------------------------------------
def _call(method: str, url: str, *, headers: dict | None = None, params=None, body=None, limit: int = 3_000_000):
    """(status, JSON) de uma API fixa. As chaves vão no cabeçalho e nunca aparecem em erro."""
    host = urlsplit(url).hostname
    try:
        with requests.Session() as s:
            s.trust_env = False
            r = s.request(method, url, params=params, json=body, timeout=(6, 40), allow_redirects=False, stream=True,
                          headers={"Accept": "application/json", "User-Agent": osint.USER_AGENT, **(headers or {})})
            raw = r.raw.read(limit, decode_content=True)
    except (requests.RequestException, HTTPError) as exc:
        raise osint.OsintError(f"{host} não respondeu ({type(exc).__name__}).") from None
    try:
        return r.status_code, json.loads(raw)
    except ValueError:
        return r.status_code, None


def _key(name: str) -> str:
    value = lab_keys.get(name)
    if not value:
        raise osint.OsintError(f"Falta a chave {name} (.env ou python -m core.lab.lab_keys set {name}).")
    return value


# ---------------------------------------------------------------------------
# Perfis
# ---------------------------------------------------------------------------
def _maigret() -> str:
    found = os.getenv("MAIGRET_BIN", "").strip() or shutil.which("maigret")
    if not found or not Path(found).is_file():
        raise osint.OsintError("Maigret não instalado. Veja docs/OSINT-DE-PESSOAS.md (MAIGRET_BIN no .env).")
    return found


def _profile(row: dict) -> dict:
    status = row.get("status") or {}
    ids = status.get("ids") or {}
    out = {"site": re.sub(r"\s*\[.*", "", str(status.get("site_name") or "")), "url": str(row.get("url_user") or "")}
    for name in _PROFILE_FIELDS:
        if ids.get(name) not in (None, "", [], "[]"):
            out[name] = command_policy.redact(str(ids[name]), 240)
    return out


def username(case: str, name: str) -> dict:
    """Perfis públicos que usam exatamente este nome de usuário."""
    _path(case)
    name = (name or "").strip().lstrip("@")
    if not _USERNAME.fullmatch(name):
        raise osint.OsintError("Nome de usuário inválido (letras, números, ponto, hífen e _).")
    binary = _maigret()
    with tempfile.TemporaryDirectory(prefix="az-maigret-") as folder:
        argv = [binary, name, "--json", "simple", "--folderoutput", folder, "--no-recursion", "--no-autoupdate",
                "--no-color", "--no-progressbar", "--timeout", "12", "--top-sites", str(MAIGRET_SITES),
                "--exclude-tags", MAIGRET_EXCLUDED]
        try:
            subprocess.run(argv, cwd=folder, timeout=MAIGRET_SECONDS, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        except subprocess.TimeoutExpired:
            raise osint.OsintError("O Maigret demorou demais; tente de novo.") from None
        except OSError as exc:
            raise osint.OsintError(f"Não consegui executar o Maigret ({type(exc).__name__}).") from None
        reports = list(Path(folder).glob("report_*_simple.json"))
        if not reports:
            raise osint.OsintError("O Maigret não gerou relatório.")
        data = json.loads(reports[0].read_text(encoding="utf-8"))
    profiles = [_profile(row) for row in data.values() if (row.get("status") or {}).get("status") == "Claimed"
                and not row.get("is_similar")]
    profiles.sort(key=lambda p: -len(p))
    return _record(case, "people.username", name, {
        "profiles_total": len(profiles), "profiles": profiles[:40],
        "note": "só o nome de usuário coincide: podem ser pessoas diferentes; veja people.links",
        **osint._evidence(f"Maigret ({MAIGRET_SITES} sites mais acessados)", "")})


def instagram(case: str, name: str) -> dict:
    """Conta profissional pública do Instagram, pela API oficial da Meta."""
    _path(case)
    name = (name or "").strip().lstrip("@")
    if not _INSTAGRAM.fullmatch(name):
        raise osint.OsintError("Nome de usuário do Instagram inválido.")
    token = _key("INSTAGRAM_TOKEN")
    account = os.getenv("INSTAGRAM_USER_ID", "").strip()
    if not account.isdigit():
        raise osint.OsintError("Falta INSTAGRAM_USER_ID no .env (o número da sua conta profissional).")
    fields = (f"business_discovery.username({name})"
              "{username,biography,website,followers_count,media_count}")
    status, data = _call("GET", f"https://graph.facebook.com/v25.0/{account}", params={"fields": fields},
                         headers={"Authorization": f"Bearer {token}"})
    found = (data or {}).get("business_discovery") if isinstance(data, dict) else None
    if not found:
        code = ((data or {}).get("error") or {}).get("code") if isinstance(data, dict) else None
        if code == 190:
            raise osint.OsintError("O token do Instagram venceu ou é inválido.")
        raise osint.OsintError("A API não devolveu a conta: ela não existe, é pessoal ou falta permissão "
                               f"(resposta {status}, código {code}).")
    profile = {"site": "Instagram", "url": f"https://www.instagram.com/{name}/",
               "bio": command_policy.redact(str(found.get("biography") or ""), 300),
               "website": str(found.get("website") or "")[:300], "follower_count": found.get("followers_count"),
               "media_count": found.get("media_count")}
    return _record(case, "people.instagram", name, {
        "profiles": [{k: v for k, v in profile.items() if v not in (None, "")}],
        **osint._evidence("API do Instagram (Business Discovery)", profile["url"])})


def _address(value: str) -> str:
    parts = urlsplit(value if "://" in value else "https://" + value)
    return ((parts.hostname or "").lower().removeprefix("www.") + parts.path.rstrip("/").lower())


def _urls(profile: dict) -> set[str]:
    text = " ".join(str(profile.get(k, "")) for k in ("website", "links", "bio_links", "bio"))
    return {_address(u.rstrip(".,;)]'\"")) for u in re.findall(r"https?://[^\s'\"<>,]+", text)}


def links(case: str) -> dict:
    """Pares de perfis do caso com sinais de serem da mesma pessoa."""
    profiles = list({p["url"]: p for e in _load(case)["entries"] for p in e.get("profiles", [])}.values())
    out = []
    for a, b in combinations(profiles, 2):
        signals = []
        names = [_fold(str(p.get("fullname", ""))).strip() for p in (a, b)]
        if names[0] and names[0] == names[1] and " " in names[0]:
            signals.append("mesmo nome completo")
        urls_a, urls_b = _urls(a), _urls(b)
        if _address(b["url"]) in urls_a:
            signals.append(f"o perfil de {a['site']} aponta para o de {b['site']}")
        if _address(a["url"]) in urls_b:
            signals.append(f"o perfil de {b['site']} aponta para o de {a['site']}")
        if (urls_a & urls_b) - {_address(a["url"]), _address(b["url"])}:
            signals.append("mesmo site no perfil")
        if signals:
            out.append({"a": a["url"], "b": b["url"], "signals": signals,
                        "confidence": "provável" if len(signals) > 1 else "possível"})
    out.sort(key=lambda row: -len(row["signals"]))
    return {"case": case, "profiles_compared": len(profiles), "links": out[:30],
            "note": "pares sem sinal não aparecem; qualquer um pode copiar nome e site, então nenhum nível é prova"}


# ---------------------------------------------------------------------------
# Registros oficiais
# ---------------------------------------------------------------------------
def _cnpj(value: str) -> str:
    raw = re.sub(r"[.\-/\s]", "", value or "").upper()
    if not re.fullmatch(r"[0-9A-Z]{12}\d{2}", raw):
        raise osint.OsintError("Informe o CNPJ com 14 caracteres.")
    digits = [ord(c) - 48 for c in raw]
    for size in (12, 13):
        weights = [(size - 1 - i) % 8 + 2 for i in range(size)]
        rest = sum(d * w for d, w in zip(digits, weights)) % 11
        if digits[size] != (0 if rest < 2 else 11 - rest):
            raise osint.OsintError("CNPJ inválido: o dígito verificador não confere.")
    return raw


def company(case: str, cnpj: str) -> dict:
    """Situação de uma empresa e seus sócios e administradores."""
    _path(case)
    number = _cnpj(cnpj)
    url = f"https://api.cnpja.com/v2/establishments/{number}"
    status, data = _call("GET", url)
    if status == 404:
        raise osint.OsintError("CNPJ não encontrado na base aberta do CNPJá.")
    if status == 429:
        raise osint.OsintError("Limite de consultas do CNPJá atingido; aguarde um pouco.")
    if status != 200 or not isinstance(data, dict):
        raise osint.OsintError(f"O CNPJá respondeu {status}.")
    firm, address = data.get("company") or {}, data.get("address") or {}
    label = lambda value: (value or {}).get("label")  # noqa: E731
    partners = [{"name": (p.get("person") or {}).get("legalName"), "document": (p.get("person") or {}).get("taxId"),
                 "role": label(p.get("role")), "since": p.get("admissionDate")} for p in firm.get("partners") or []]
    return _record(case, "people.company", number, {
        "name": firm.get("legalName"), "trade_name": data.get("tradeName"), "status": label(data.get("status")),
        "status_since": data.get("statusDate"), "opened": data.get("incorporationDate"),
        "size": label(firm.get("size")), "activity": label(data.get("primaryActivity")),
        "city": address.get("city"), "state": address.get("state"),
        "partners_total": len(partners), "partners": partners[:40], "updated_at": data.get("updatedAt"),
        **osint._evidence("CNPJá (dados da Receita Federal)", url)})


def _same_name(asked: str, found) -> str:
    return "nome igual" if _fold(str(found or "")).split() == _fold(asked).split() else "nome parecido"


def sanctions(case: str, name: str) -> dict:
    """Sanções (CEIS, CNEP, CEAF) e cargos de pessoa exposta politicamente, pelo nome."""
    _path(case)
    name = re.sub(r"\s+", " ", name or "").strip()
    if len(name.split()) < 2 or len(name) > 150:
        raise osint.OsintError("Informe o nome completo da pessoa ou a razão social.")
    headers = {"chave-api-dados": _key("PORTAL_TRANSPARENCIA_KEY")}
    base = "https://api.portaldatransparencia.gov.br/api-de-dados/"
    found, failed = [], []
    for source in ("ceis", "cnep", "ceaf", "peps"):
        field = "nome" if source == "peps" else "nomeSancionado"
        try:
            status, rows = _call("GET", base + source, params={field: name, "pagina": 1}, headers=headers)
        except osint.OsintError:
            status, rows = 0, None
        if status in (401, 403):
            raise osint.OsintError("O Portal da Transparência recusou a chave.")
        if status != 200 or not isinstance(rows, list):
            failed.append(source.upper())
            continue
        for row in rows:
            if source == "peps":
                item = {"name": row.get("nome"), "document": row.get("cpf"), "role": row.get("descricao_funcao"),
                        "agency": row.get("nome_orgao"), "from": row.get("dt_inicio_exercicio"),
                        "to": row.get("dt_fim_exercicio")}
            elif source == "ceaf":
                punished = row.get("punicao") or {}
                item = {"name": punished.get("nomePunido"), "document": punished.get("cpfPunidoFormatado"),
                        "type": (row.get("tipoPunicao") or {}).get("descricao"),
                        "agency": (row.get("orgaoLotacao") or {}).get("nome"), "from": row.get("dataPublicacao")}
            else:
                target = row.get("sancionado") or {}
                item = {"name": target.get("nome"), "document": target.get("codigoFormatado"),
                        "type": (row.get("tipoSancao") or {}).get("descricaoResumida"),
                        "agency": (row.get("orgaoSancionador") or {}).get("nome"),
                        "from": row.get("dataInicioSancao"), "to": row.get("dataFimSancao")}
            found.append({"list": source.upper(), "match": _same_name(name, item["name"]), **item})
    found.sort(key=lambda row: row["match"] != "nome igual")
    return _record(case, "people.sanctions", name, {
        "results_total": len(found), "results": found[:25], "sources_failed": failed,
        "note": "nome igual pode ser homônimo: confira o CPF parcial ou o CNPJ antes de afirmar; só a primeira "
                "página de cada lista foi lida",
        **osint._evidence("Portal da Transparência (CGU)", base)})


# ---------------------------------------------------------------------------
# Fotos
# ---------------------------------------------------------------------------
def _image(raw: str) -> bytes:
    path = file_tools._resolve(raw)
    if not path.is_file() or path.stat().st_size > photo_meta.MAX_IMAGE:
        raise osint.OsintError("Indique um arquivo de imagem de até 40 MB.")
    data = path.read_bytes()
    photo_meta.inspect(data)                       # recusa o que não for imagem
    return data


def reverse_image(case: str, path: str) -> dict:
    """Páginas em que a mesma imagem já apareceu. Envia a foto ao Google Vision."""
    _path(case)
    data = _image(path)
    if len(data) > 7_000_000:
        raise osint.OsintError("Imagem grande demais para o Google Vision (máximo de 7 MB).")
    key = _key("GOOGLE_VISION_KEY")
    status, answer = _call("POST", "https://vision.googleapis.com/v1/images:annotate",
                           headers={"X-Goog-Api-Key": key},
                           body={"requests": [{"image": {"content": base64.b64encode(data).decode()},
                                               "features": [{"type": "WEB_DETECTION", "maxResults": 20}]}]})
    row = ((answer or {}).get("responses") or [{}])[0] if isinstance(answer, dict) else {}
    if status != 200 or row.get("error"):
        raise osint.OsintError(f"O Google Vision recusou a consulta (resposta {status}).")
    # webEntities e bestGuessLabels podem sugerir o nome de quem aparece: ficam de fora.
    web = row.get("webDetection") or {}
    pages = []
    for page in web.get("pagesWithMatchingImages") or []:
        kind = "igual" if page.get("fullMatchingImages") else "parcial (corte ou edição)"
        pages.append({"url": str(page.get("url") or "")[:400], "copy": kind,
                      "title": re.sub(r"<[^>]+>", "", str(page.get("pageTitle") or ""))[:160]})
    return _record(case, "people.reverse_image", Path(path).name, {
        "pages_total": len(pages), "pages": pages[:20],
        "note": "mostra cópias da imagem, não quem aparece nela; nenhuma página não prova que a foto é original",
        **osint._evidence("Google Vision (detecção na web)", "https://vision.googleapis.com/")})


def _face(cv2, detector, recognizer, data: bytes, which: str):
    import numpy
    image = cv2.imdecode(numpy.frombuffer(data, numpy.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise osint.OsintError(f"Não consegui abrir a {which} foto.")
    scale = 1024 / max(image.shape[:2])
    if scale < 1:
        image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    detector.setInputSize((image.shape[1], image.shape[0]))
    _, faces = detector.detect(image)
    count = 0 if faces is None else len(faces)
    if count != 1:
        raise osint.OsintError(f"A {which} foto precisa ter exatamente um rosto; encontrei {count}.")
    return recognizer.feature(recognizer.alignCrop(image, faces[0])).copy()


def compare_faces(case: str, first: str, second: str) -> dict:
    """Diz se duas fotos fornecidas pelo usuário parecem ser da mesma pessoa. Roda no PC e não guarda os rostos."""
    _path(case)
    images = [_image(first), _image(second)]
    try:
        import cv2
    except ImportError:
        raise osint.OsintError("Falta o OpenCV. Veja docs/OSINT-DE-PESSOAS.md.") from None
    folder = Path(os.getenv("FACE_MODELS_DIR", "").strip() or osint.data_directory() / "face-models")
    models = [folder / "face_detection_yunet_2023mar.onnx", folder / "face_recognition_sface_2021dec.onnx"]
    if not all(m.is_file() for m in models):
        raise osint.OsintError("Faltam os modelos de rosto. Veja docs/OSINT-DE-PESSOAS.md.")
    try:
        detector = cv2.FaceDetectorYN.create(str(models[0]), "", (320, 320), 0.8)
        recognizer = cv2.FaceRecognizerSF.create(str(models[1]), "")
        a, b = (_face(cv2, detector, recognizer, d, w) for d, w in zip(images, ("primeira", "segunda")))
        score = float(recognizer.match(a, b, cv2.FaceRecognizerSF_FR_COSINE))
    except cv2.error:
        raise osint.OsintError("O OpenCV não conseguiu comparar as fotos.") from None
    return _record(case, "people.compare_faces", f"{Path(first).name} x {Path(second).name}", {
        "verdict": verdict(score), "score": round(score, 2),
        "note": "é uma pista, não prova de identidade: parentes, idade, pose e qualidade da foto confundem o modelo",
        **osint._evidence("OpenCV SFace, no próprio PC", "")})


def verdict(score: float) -> str:
    """O corte do OpenCV é 0,363; perto dele a resposta é inconclusiva."""
    return "parecem a mesma pessoa" if score >= 0.45 else "não parecem a mesma pessoa" if score < 0.25 \
        else "inconclusivo"
