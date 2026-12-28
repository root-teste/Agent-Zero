"""Metadados de uma imagem (EXIF, XMP, IPTC, texto do PNG) e sinais de consistência, sem rede própria.

Metadado ajuda a conferir quando, onde e com que aparelho a foto foi feita. Não diz quem aparece nela, pode ser
editado por qualquer um e costuma ser apagado por redes sociais e mensageiros. Por isso a saída traz sinais,
nunca um veredito. Não há reconhecimento facial.
"""
from __future__ import annotations

import hashlib
import io
import re
from datetime import datetime, timedelta

from PIL import ExifTags, Image, IptcImagePlugin, UnidentifiedImageError

from ..guard import command_policy
from ..toolbox import file_tools
from . import osint

MAX_IMAGE = 40_000_000
FORMATS = ("JPEG", "PNG", "WEBP", "TIFF", "GIF")
_BASE = {"Make": "camera_make", "Model": "camera_model", "Software": "software", "DateTime": "modified",
         "Artist": "author", "Copyright": "copyright", "ImageDescription": "description"}
_EXIF = {"DateTimeOriginal": "taken", "OffsetTimeOriginal": "taken_offset", "LensModel": "lens",
         "BodySerialNumber": "camera_serial"}
_IPTC = {(2, 80): "author", (2, 116): "copyright", (2, 120): "description", (2, 55): "taken"}
_XMP = {"xmp:CreatorTool": "software", "photoshop:DateCreated": "taken", "xmp:ModifyDate": "modified",
        "Iptc4xmpExt:DigitalSourceType": "source_type"}
_EDITORS = re.compile(r"photoshop|lightroom|gimp|snapseed|canva|picsart|facetune|affinity|pixelmator|photopea", re.I)
_GENERATORS = re.compile(r"midjourney|stable diffusion|dall-?e|comfyui|automatic1111|firefly|novelai|"
                         r"trainedAlgorithmicMedia", re.I)


def _clean(value) -> str:
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return command_policy.redact(re.sub(r"[\x00-\x1f\s]+", " ", str(value)).strip(), 200)


def _when(value: str | None) -> datetime | None:
    found = re.match(r"(\d{4})\D?(\d{2})\D?(\d{2})(?:\D+(\d{2}):(\d{2})(?::(\d{2}))?)?", value or "")
    try:
        return datetime(*(int(part or 0) for part in found.groups())) if found else None
    except ValueError:
        return None


def _degrees(value, ref) -> float | None:
    try:
        d, m, s = (float(x) for x in value)
        number = d + m / 60 + s / 3600
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if number != number:                          # divisão 0/0 vira NaN
        return None
    return round(-number if str(ref).upper() in ("S", "W") else number, 6)


def _gps(ifd: dict) -> dict | None:
    lat = _degrees(ifd.get(ExifTags.GPS.GPSLatitude), ifd.get(ExifTags.GPS.GPSLatitudeRef))
    lon = _degrees(ifd.get(ExifTags.GPS.GPSLongitude), ifd.get(ExifTags.GPS.GPSLongitudeRef))
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat, lon) == (0, 0):
        return None
    out = {"lat": lat, "lon": lon}
    if ifd.get(ExifTags.GPS.GPSDateStamp):
        out["date_utc"] = _clean(ifd[ExifTags.GPS.GPSDateStamp])
    return out


def _xmp(raw) -> dict:
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw or "")
    out = {}
    for tag, key in _XMP.items():
        found = re.search(re.escape(tag) + r"\s*(?:=\s*[\"']([^\"']{1,300})|>\s*([^<]{1,300})<)", text)
        if found:
            out.setdefault(key, _clean(found.group(1) or found.group(2)))
    return out


def inspect(data: bytes) -> dict:
    try:
        with Image.open(io.BytesIO(data), formats=FORMATS) as image:
            exif = image.getexif()
            base = {ExifTags.TAGS.get(k, k): v for k, v in exif.items()}
            sub = {ExifTags.TAGS.get(k, k): v for k, v in exif.get_ifd(ExifTags.IFD.Exif).items()}
            gps = _gps(exif.get_ifd(ExifTags.IFD.GPSInfo))
            xmp = _xmp(image.info.get("xmp") or image.info.get("XML:com.adobe.xmp"))
            iptc = IptcImagePlugin.getiptcinfo(image) or {}
            notes = {k: _clean(v) for k, v in image.info.items()
                     if image.format == "PNG" and isinstance(v, str) and k in
                     ("parameters", "prompt", "Software", "Description", "Author", "Creation Time")}
            info = {"format": image.format, "width": image.width, "height": image.height}
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise osint.OsintError("Não é uma imagem que eu leia (JPEG, PNG, WebP, TIFF ou GIF). "
                               "Fotos HEIC precisam ser convertidas mantendo os metadados.") from exc
    meta: dict = {}
    for source, names in ((base, _BASE), (sub, _EXIF)):
        for tag, key in names.items():
            if source.get(tag) not in (None, "", b""):
                meta[key] = _clean(source[tag])
    for key, value in xmp.items():
        meta.setdefault(key, value)
    for tag, key in _IPTC.items():
        value = iptc.get(tag)
        if value:
            meta.setdefault(key, _clean(value[0] if isinstance(value, list) else value))
    meta = {k: v for k, v in meta.items() if v}
    if gps:
        meta["gps"] = gps
    if notes:
        meta["png_text"] = notes
    credentials = b"c2pa" in data
    return {**info, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "metadata": meta,
            "content_credentials": credentials, "signals": _signals(meta, credentials)}


def _signals(meta: dict, credentials: bool) -> list[str]:
    out = []
    if not meta:
        out.append("sem metadados: comum em imagens de redes sociais, mensageiros e capturas de tela; não prova nada")
    taken, modified = _when(meta.get("taken")), _when(meta.get("modified"))
    if taken and taken > datetime.now() + timedelta(days=1):
        out.append("data da foto no futuro: relógio errado ou metadado alterado")
    if taken and modified and modified - taken > timedelta(minutes=5):
        out.append(f"arquivo modificado depois da foto ({meta['modified']})")
    if taken and modified and taken - modified > timedelta(days=1):
        out.append("data de modificação anterior à da foto: datas incoerentes")
    gps_date = _when((meta.get("gps") or {}).get("date_utc"))
    if taken and gps_date and abs(taken.date() - gps_date.date()) > timedelta(days=1):
        out.append("a data do GPS não bate com a data da foto")
    if _EDITORS.search(meta.get("software", "")):
        out.append(f"passou por editor: {meta['software']}")
    if _GENERATORS.search(str(meta)) or "parameters" in meta.get("png_text", {}):
        out.append("há marca de gerador de imagem por IA nos metadados")
    if credentials:
        out.append("parece ter credenciais de conteúdo (C2PA); a assinatura não foi verificada, confira num "
                   "verificador próprio")
    return out


def photo(target: str) -> dict:
    """Metadados de uma imagem local (pastas permitidas) ou de um endereço público."""
    raw = (target or "").strip()
    if re.match(r"https?://", raw, re.I):
        r, data = osint._direct(raw, MAX_IMAGE + 1)
        if r.status_code >= 400:
            raise osint.OsintError(f"O endereço respondeu {r.status_code}.")
        where, source = r.url, "leitura direta da imagem"
    else:
        path = file_tools._resolve(raw)
        if not path.is_file():
            raise osint.OsintError("Indique um arquivo de imagem.")
        with path.open("rb") as handle:
            data = handle.read(MAX_IMAGE + 1)
        where, source = str(path), "arquivo local"
    if len(data) > MAX_IMAGE:
        raise osint.OsintError("Imagem grande demais (> 40 MB).")
    return {"target": raw, **inspect(data),
            "note": "metadados podem ser editados e não identificam quem aparece na foto; use como pista",
            **osint._evidence(source, where)}
