"""Explicitly reviewed calendar events; no inference from capture timestamps."""
from datetime import datetime, timezone
import hashlib
import requests

from ..guard import private_connections


class CalendarUnavailable(Exception):
    pass


def validate_event(payload):
    try:
        start = datetime.fromisoformat(payload["start"])
        end = datetime.fromisoformat(payload["end"])
        if start.utcoffset() is None or end.utcoffset() is None or not start < end:
            raise ValueError()
        if (end - start).total_seconds() > 7 * 86400:
            raise ValueError()
        if not payload["title"].strip() or len(payload["title"]) > 200:
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        raise CalendarUnavailable("Informe título, início e fim com fuso horário explícito.") from None


def _escape(text):
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def render(event, proposal_id, created):
    validate_event(event)
    def stamp(value):
        return datetime.fromisoformat(value).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Agent Zero//Reviewed event//PT-BR",
             "BEGIN:VEVENT", "UID:" + proposal_id + "@agent-zero.local", "DTSTAMP:" + stamp(created),
             "DTSTART:" + stamp(event["start"]), "DTEND:" + stamp(event["end"]),
             "SUMMARY:" + _escape(event["title"]), "END:VEVENT", "END:VCALENDAR"]
    # RFC5545 fold at <=75 octets, preserving UTF-8 character boundaries.
    folded = []
    for line in lines:
        part = ""
        for char in line:
            if len((part + char).encode()) > 75:
                folded.append(part)
                part = " "
            part += char
        folded.append(part)
    return ("\r\n".join(folded) + "\r\n").encode()


def create(payload, proposal_id, created):
    config = private_connections.load("calendar")
    if payload.get("connection_id") != config["connection_id"]:
        raise CalendarUnavailable("A conexão da agenda mudou; prepare uma nova proposta.")
    collection = private_connections.private_url(config["url"], config.get("allow_http", False))
    url = collection + "/" + proposal_id + ".ics"
    data = render(payload, proposal_id, created)
    try:
        with requests.Session() as session:
            session.trust_env = False
            session.auth = (config["username"], config["password"])
            response = session.put(url, data=data, headers={"Content-Type": "text/calendar; charset=utf-8",
                                    "If-None-Match": "*"}, timeout=(3, 15), allow_redirects=False)
            if response.status_code not in (201, 204):
                raise CalendarUnavailable("Criação não confirmada; consulte a agenda antes de tentar novamente.")
            with session.get(url, timeout=(3, 15), allow_redirects=False, stream=True) as check:
                body = bytearray()
                for chunk in check.iter_content(4096):
                    body.extend(chunk)
                    if len(body) > 16384:
                        raise CalendarUnavailable("Confirmação acima do limite.")
                if check.status_code != 200 or bytes(body) != data:
                    raise CalendarUnavailable("O servidor não confirmou o conteúdo exato do evento.")
                return {"status": "applied", "uid": proposal_id + "@agent-zero.local",
                        "content_sha256": hashlib.sha256(data).hexdigest(), "verified": True}
    except requests.RequestException:
        raise CalendarUnavailable("Resultado incerto; confira a agenda antes de repetir.") from None
