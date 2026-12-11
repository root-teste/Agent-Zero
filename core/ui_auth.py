"""UI authentication: login, sessões seguras e proteção CSRF."""
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta
from functools import wraps
from typing import Optional

from fastapi import HTTPException, Request, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from starlette.middleware.base import BaseHTTPMiddleware

from .config import settings


# ============================================================================
# CONFIGURATION
# ============================================================================

UI_AUTH_ENABLED = os.getenv("UI_AUTH_ENABLED", "true").lower() == "true"
UI_AUTH_USERNAME = os.getenv("UI_AUTH_USERNAME", "admin")
UI_AUTH_PASSWORD_HASH = os.getenv("UI_AUTH_PASSWORD_HASH", "")
UI_SESSION_SECRET = os.getenv("UI_SESSION_SECRET", "")
UI_SESSION_TIMEOUT = int(os.getenv("UI_SESSION_TIMEOUT", "3600"))  # 1 hora

# Validação de configuração (apenas quando realmente necessário)
def _validate_config():
    """Valida configuração apenas quando a autenticação é usada."""
    if UI_AUTH_ENABLED:
        if not UI_AUTH_PASSWORD_HASH:
            raise RuntimeError(
                "UI_AUTH_ENABLED=true exige UI_AUTH_PASSWORD_HASH. "
                "Gere com: python -c 'import hashlib; print(hashlib.sha256(\"sua-senha\").hexdigest())'"
            )
        if not UI_SESSION_SECRET or len(UI_SESSION_SECRET) < 32:
            raise RuntimeError(
                "UI_AUTH_ENABLED=true exige UI_SESSION_SECRET com 32+ caracteres. "
                "Gere com: python -c 'import secrets; print(secrets.token_urlsafe(32))'"
            )


# ============================================================================
# PASSWORD HASHING
# ============================================================================

def hash_password(password: str) -> str:
    """Gera hash SHA-256 de uma password."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def verify_password(password: str, password_hash: str) -> bool:
    """Verifica se uma password corresponde ao hash."""
    return hmac.compare_digest(hash_password(password), password_hash)


# ============================================================================
# SESSION MANAGEMENT
# ============================================================================

class SessionManager:
    """Gestão de sessões com timeout e renovação."""

    def __init__(self):
        self._sessions = {}  # token -> {"user": str, "created": datetime, "expires": datetime}

    def create_session(self, username: str) -> str:
        """Cria nova sessão e devolve token."""
        token = secrets.token_urlsafe(32)
        now = datetime.utcnow()
        self._sessions[token] = {
            "user": username,
            "created": now,
            "expires": now + timedelta(seconds=UI_SESSION_TIMEOUT),
        }
        return token

    def validate_session(self, token: str) -> Optional[str]:
        """Valida sessão e devolve username se válida."""
        if not token or token not in self._sessions:
            return None
        session = self._sessions[token]
        if datetime.utcnow() > session["expires"]:
            del self._sessions[token]
            return None
        return session["user"]

    def renew_session(self, token: str) -> bool:
        """Renova sessão se ainda válida."""
        if token not in self._sessions:
            return False
        session = self._sessions[token]
        if datetime.utcnow() > session["expires"]:
            del self._sessions[token]
            return False
        session["expires"] = datetime.utcnow() + timedelta(seconds=UI_SESSION_TIMEOUT)
        return True

    def destroy_session(self, token: str):
        """Destrói sessão."""
        self._sessions.pop(token, None)

    def cleanup_expired(self):
        """Remove sessões expiradas."""
        now = datetime.utcnow()
        expired = [t for t, s in self._sessions.items() if now > s["expires"]]
        for token in expired:
            del self._sessions[token]


session_manager = SessionManager()


# ============================================================================
# CSRF PROTECTION
# ============================================================================

class CSRFProtection:
    """Proteção CSRF com tokens assinados."""

    def __init__(self):
        self._tokens = {}  # token -> expires

    def generate_token(self, session_token: str) -> str:
        """Gera token CSRF para uma sessão."""
        raw = secrets.token_urlsafe(32)
        signature = hmac.new(
            UI_SESSION_SECRET.encode("utf-8"),
            f"{session_token}:{raw}".encode("utf-8"),
            hashlib.sha256
        ).hexdigest()[:16]
        token = f"{raw}.{signature}"
        self._tokens[token] = datetime.utcnow() + timedelta(minutes=30)
        return token

    def validate_token(self, csrf_token: str, session_token: str) -> bool:
        """Valida token CSRF."""
        if not csrf_token or csrf_token not in self._tokens:
            return False
        if datetime.utcnow() > self._tokens[csrf_token]:
            del self._tokens[csrf_token]
            return False
        # Verifica assinatura
        parts = csrf_token.split(".")
        if len(parts) != 2:
            return False
        raw, signature = parts
        expected = hmac.new(
            UI_SESSION_SECRET.encode("utf-8"),
            f"{session_token}:{raw}".encode("utf-8"),
            hashlib.sha256
        ).hexdigest()[:16]
        valid = hmac.compare_digest(signature, expected)
        if not valid:
            del self._tokens[csrf_token]
        return valid

    def invalidate_token(self, csrf_token: str):
        """Invalida token após uso."""
        self._tokens.pop(csrf_token, None)


csrf_protection = CSRFProtection()


# ============================================================================
# AUTHENTICATION MIDDLEWARE
# ============================================================================

class UIAuthMiddleware(BaseHTTPMiddleware):
    """Middleware de autenticação para UI."""

    async def dispatch(self, request: Request, call_next):
        # Ignorar rotas de autenticação e health
        if request.url.path in ("/login", "/logout", "/health", "/favicon.ico"):
            return await call_next(request)

        # Ignorar rotas estáticas do Streamlit
        if request.url.path.startswith(("/_stcore/", "/static/")):
            return await call_next(request)

        # Verificar autenticação
        if not UI_AUTH_ENABLED:
            return await call_next(request)

        # Verificar sessão
        session_token = request.cookies.get("session_token")
        username = session_manager.validate_session(session_token)

        if not username:
            # Redirecionar para login
            from starlette.responses import RedirectResponse
            return RedirectResponse("/login", status_code=302)

        # Renovar sessão
        session_manager.renew_session(session_token)

        # Adicionar username ao request state
        request.state.username = username
        request.state.session_token = session_token

        return await call_next(request)


# ============================================================================
# LOGIN/LOGOUT ENDPOINTS
# ============================================================================

def setup_auth_routes(app):
    """Adiciona rotas de autenticação à app."""

    @app.get("/login")
    async def login_page():
        """Página de login HTML."""
        html = """
        <!DOCTYPE html>
        <html>
        <head>
            <title>Agente Zero - Login</title>
            <style>
                body { font-family: sans-serif; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; background: #f0f0f0; }
                .login-box { background: white; padding: 2rem; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); width: 300px; }
                h2 { margin-top: 0; color: #333; }
                input { width: 100%; padding: 0.5rem; margin: 0.5rem 0; border: 1px solid #ddd; border-radius: 4px; box-sizing: border-box; }
                button { width: 100%; padding: 0.75rem; background: #007bff; color: white; border: none; border-radius: 4px; cursor: pointer; font-size: 1rem; }
                button:hover { background: #0056b3; }
                .error { color: red; margin-top: 1rem; }
            </style>
        </head>
        <body>
            <div class="login-box">
                <h2>🔐 Agente Zero</h2>
                <form method="post" action="/login">
                    <input type="text" name="username" placeholder="Username" required>
                    <input type="password" name="password" placeholder="Password" required>
                    <button type="submit">Entrar</button>
                </form>
            </div>
        </body>
        </html>
        """
        from fastapi.responses import HTMLResponse
        return HTMLResponse(html)

    @app.post("/login")
    async def login(request: Request):
        """Processa login."""
        form = await request.form()
        username = form.get("username", "")
        password = form.get("password", "")

        # Validar credenciais
        if username != UI_AUTH_USERNAME or not verify_password(password, UI_AUTH_PASSWORD_HASH):
            from fastapi.responses import HTMLResponse
            html = """
            <!DOCTYPE html>
            <html>
            <head>
                <title>Login Falhado</title>
                <style>
                    body { font-family: sans-serif; display: flex; justify-content: center; align-items: center; height: 100vh; margin: 0; background: #f0f0f0; }
                    .error-box { background: white; padding: 2rem; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.1); text-align: center; }
                    .error { color: red; margin: 1rem 0; }
                    a { color: #007bff; }
                </style>
            </head>
            <body>
                <div class="error-box">
                    <h2>❌ Credenciais inválidas</h2>
                    <p class="error">Username ou password incorretos.</p>
                    <a href="/login">Tentar novamente</a>
                </div>
            </body>
            </html>
            """
            return HTMLResponse(html, status_code=401)

        # Criar sessão
        session_token = session_manager.create_session(username)

        # Definir cookie seguro
        from fastapi.responses import RedirectResponse
        response = RedirectResponse("/", status_code=302)
        response.set_cookie(
            key="session_token",
            value=session_token,
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="strict",
            max_age=UI_SESSION_TIMEOUT
        )
        return response

    @app.get("/logout")
    async def logout(request: Request):
        """Logout e destrói sessão."""
        session_token = request.cookies.get("session_token")
        if session_token:
            session_manager.destroy_session(session_token)

        from fastapi.responses import RedirectResponse
        response = RedirectResponse("/login", status_code=302)
        response.delete_cookie("session_token")
        return response


# ============================================================================
# SECURITY HEADERS MIDDLEWARE
# ============================================================================

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Adiciona headers de segurança a todas as respostas."""

    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)

        # Headers de segurança
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        response.headers["Pragma"] = "no-cache"

        # Content Security Policy (ajustar conforme necessário)
        csp = "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self';"
        response.headers["Content-Security-Policy"] = csp

        # Strict Transport Security (apenas HTTPS)
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        return response


# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================

def get_current_user(request: Request) -> str:
    """Obtém username do request state (após middleware)."""
    if not hasattr(request.state, "username"):
        raise HTTPException(status_code=401, detail="Not authenticated")
    return request.state.username


def require_csrf(request: Request):
    """Valida token CSRF em requisições state-changing."""
    if request.method not in ("POST", "PUT", "DELETE", "PATCH"):
        return

    csrf_token = request.headers.get("X-CSRF-Token")
    session_token = request.cookies.get("session_token")

    if not csrf_token or not session_token:
        raise HTTPException(status_code=403, detail="CSRF token missing")

    if not csrf_protection.validate_token(csrf_token, session_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")

    # Invalidar token após uso (one-time use)
    csrf_protection.invalidate_token(csrf_token)
