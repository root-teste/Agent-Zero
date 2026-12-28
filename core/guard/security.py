import secrets
from fastapi import Header, HTTPException, Request
from ..config import settings


def get_api_key(request: Request, x_api_key: str | None = Header(default=None)):
    if settings.API_KEY and x_api_key and secrets.compare_digest(
        x_api_key.encode("utf-8"), settings.API_KEY.encode("utf-8")
    ):
        return
    try:
        from . import ui_auth
    except ImportError:
        ui_auth = None
    if ui_auth is not None and ui_auth.UI_AUTH_ENABLED:
        session_token = request.cookies.get("session_token")
        username = ui_auth.session_manager.validate_session(session_token)
        if username:
            ui_auth.session_manager.renew_session(session_token)
            request.state.username = username
            request.state.session_token = session_token
            return
    raise HTTPException(status_code=401, detail="Credencial inválida ou ausente")

def require_script_execution():
    if not settings.EXECUTION_ENABLED:
        raise HTTPException(403, "Execução desativada: esta versão ainda não oferece isolamento do host.")
