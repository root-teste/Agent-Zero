"""Connection settings encrypted for this Windows user, outside the repository."""
import ctypes
import ipaddress
import json
import os
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from .runtime_paths import data_directory
from .config import ROOT


class ConnectionUnavailable(Exception):
    pass


def private_url(value, allow_http=False):
    if any(ord(char) < 33 for char in value) or "\\" in value:
        raise ConnectionUnavailable("Endereço inválido.")
    parts = urlsplit(value)
    try:
        ip = ipaddress.ip_address(parts.hostname or "")
        port = parts.port
    except ValueError:
        raise ConnectionUnavailable("Use um endereço IP da rede privada.") from None
    # Literal IPs only: no DNS rebinding, redirects, credentials or public destinations.
    lan = ip.is_loopback or any(ip in net for net in (
        ipaddress.ip_network("10.0.0.0/8"), ipaddress.ip_network("172.16.0.0/12"),
        ipaddress.ip_network("192.168.0.0/16"), ipaddress.ip_network("fc00::/7")))
    if not lan or parts.username or parts.password or parts.query or parts.fragment:
        raise ConnectionUnavailable("Endereço privado inválido.")
    if parts.scheme != "https" and not (parts.scheme == "http" and allow_http):
        raise ConnectionUnavailable("HTTP exige autorização explícita; prefira HTTPS.")
    if port == 0:
        raise ConnectionUnavailable("Porta inválida.")
    return value.rstrip("/")


def _crypt(data, decrypt=False):
    if os.name != "nt":
        raise ConnectionUnavailable("O cofre local exige a proteção do Windows.")
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_byte))]

    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
    output = Blob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    method = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    method.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                       ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    method.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    if not method(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise ConnectionUnavailable("Cofre local indisponível.")
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        kernel32.LocalFree(output.data)


def _path(name):
    if name not in {"immich", "calendar", "postgres", "legacy_tools", "service_monitors"}:
        raise ConnectionUnavailable("Conexão desconhecida.")
    base = data_directory().resolve()
    if base.is_relative_to(ROOT.parent):
        raise ConnectionUnavailable("O cofre deve ficar fora da pasta do projeto.")
    for variable in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        synced = os.environ.get(variable)
        if synced and base.is_relative_to(Path(synced).resolve()):
            raise ConnectionUnavailable("O cofre deve ficar fora do OneDrive.")
    return base / "private" / (name + ".dpapi")


def save(name, values):
    target = _path(name)
    payload = dict(values, connection_id=str(uuid.uuid4()))
    encrypted = _crypt(json.dumps(payload).encode())
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp-" + uuid.uuid4().hex)
    try:
        with temporary.open("xb") as handle:
            handle.write(encrypted)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
    return {"configured": True}


def load(name):
    try:
        target = _path(name)
        if target.stat().st_size > 32_768:
            raise ConnectionUnavailable("Conexão indisponível.")
        return json.loads(_crypt(target.read_bytes(), decrypt=True))
    except (OSError, ValueError, KeyError):
        raise ConnectionUnavailable("Configure a conexão na interface local.") from None


def configured(name):
    return _path(name).is_file()
