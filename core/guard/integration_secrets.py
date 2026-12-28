"""Legacy integration credentials: local Windows vault, never source or telemetry."""
from . import private_connections


def secret_value(name):
    value = private_connections.load("legacy_tools").get(name)
    if not isinstance(value, str) or not value:
        raise private_connections.ConnectionUnavailable("Credencial da integração indisponível.")
    return value
