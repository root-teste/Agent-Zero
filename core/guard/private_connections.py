"""Credenciais das conexões privadas, fora do repositório.

- Windows: DPAPI do usuário, em AGENT_ZERO_DATA_DIR/private/<nome>.dpapi.
- Linux: Secret Service do usuário (KWallet/ksecretd ou GNOME Keyring) via `keyring`.
  Backends em texto claro, nulos ou de terceiros são recusados: falha fechada, sem fallback.
"""
import ctypes
import ipaddress
import json
import os
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from ..runtime_paths import data_directory
from ..config import ROOT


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


NAMES = {"immich", "calendar", "postgres", "legacy_tools", "service_monitors", "lab_keys"}
MAX_BYTES = 32_768
KEYRING_SERVICE = "agent-zero"
# Só backends que guardam no cofre do sistema e exigem a sessão do usuário.
_TRUSTED_BACKENDS = {"keyring.backends.SecretService", "keyring.backends.libsecret"}


def _check(name):
    if name not in NAMES:
        raise ConnectionUnavailable("Conexão desconhecida.")


def _path(name):
    _check(name)
    base = data_directory().resolve()
    if base.is_relative_to(ROOT.parent):
        raise ConnectionUnavailable("O cofre deve ficar fora da pasta do projeto.")
    for variable in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        synced = os.environ.get(variable)
        if synced and base.is_relative_to(Path(synced).resolve()):
            raise ConnectionUnavailable("O cofre deve ficar fora do OneDrive.")
    return base / "private" / (name + ".dpapi")


def _keyring():
    """Backend Secret Service do usuário; recusa qualquer outro (texto claro, nulo, chainer)."""
    try:
        import keyring
        backend = keyring.get_keyring()
    except Exception:  # noqa: BLE001 - biblioteca ausente ou D-Bus indisponível
        raise ConnectionUnavailable("Cofre local indisponível (Secret Service).") from None
    if type(backend).__module__ not in _TRUSTED_BACKENDS:
        raise ConnectionUnavailable("Cofre local indisponível: abra a sessão gráfica com o KWallet ou o GNOME Keyring.")
    return backend


def _secret_get(name):
    _check(name)
    try:
        value = _keyring().get_password(KEYRING_SERVICE, name)
    except ConnectionUnavailable:
        raise
    except Exception:  # noqa: BLE001 - carteira bloqueada, recusada ou D-Bus caiu
        raise ConnectionUnavailable("Cofre local indisponível.") from None
    return value


def save(name, values):
    payload = dict(values, connection_id=str(uuid.uuid4()))
    if os.name != "nt":
        _check(name)
        encoded = json.dumps(payload)
        if len(encoded.encode()) > MAX_BYTES:
            raise ConnectionUnavailable("Conexão grande demais.")
        try:
            _keyring().set_password(KEYRING_SERVICE, name, encoded)
        except ConnectionUnavailable:
            raise
        except Exception:  # noqa: BLE001
            raise ConnectionUnavailable("Cofre local indisponível.") from None
        return {"configured": True}
    target = _path(name)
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
        if os.name != "nt":
            raw = _secret_get(name)
            if raw is None or len(raw.encode()) > MAX_BYTES:
                raise ValueError()
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError()
            return data
        target = _path(name)
        if target.stat().st_size > MAX_BYTES:
            raise ConnectionUnavailable("Conexão indisponível.")
        return json.loads(_crypt(target.read_bytes(), decrypt=True))
    except (OSError, ValueError, KeyError):
        raise ConnectionUnavailable("Configure a conexão na interface local.") from None


def configured(name):
    if os.name != "nt":
        _check(name)
        try:
            return _secret_get(name) is not None
        except ConnectionUnavailable:
            return False
    return _path(name).is_file()
