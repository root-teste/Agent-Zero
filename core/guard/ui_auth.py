"""UI authentication: login, sessões seguras e proteção CSRF."""
import hashlib
import hmac
import os
import secrets
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware

from ..config import settings
from .rate_limiter import RateLimiter


# ============================================================================
# CONFIGURATION
# ============================================================================

def _env_bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, "true" if default else "false").lower() == "true"


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default
    return max(minimum, min(value, maximum))


UI_AUTH_ENABLED = _env_bool("UI_AUTH_ENABLED", False)
UI_AUTH_USERNAME = os.getenv("UI_AUTH_USERNAME", "admin")
UI_AUTH_PASSWORD_HASH = os.getenv("UI_AUTH_PASSWORD_HASH", "")
UI_SESSION_SECRET = os.getenv("UI_SESSION_SECRET", "")
UI_SESSION_TIMEOUT = _env_int("UI_SESSION_TIMEOUT", 3600, 60, 86400)

HASH_SCHEME = "pbkdf2_sha256"
HASH_ITERATIONS = 310_000
login_limiter = RateLimiter(max_requests=5, window_seconds=300)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _validate_config():
    """Valida configuração quando a autenticação da UI está ativa."""
    if not UI_AUTH_ENABLED:
        return
    if not UI_AUTH_PASSWORD_HASH or not UI_AUTH_PASSWORD_HASH.startswith(HASH_SCHEME + "$"):
        raise RuntimeError(
            "UI_AUTH_ENABLED=true exige UI_AUTH_PASSWORD_HASH no formato pbkdf2_sha256. "
            "Gere com: python -c 'from core.guard.ui_auth import hash_password; print(hash_password(\"sua-senha\"))'"
        )
    if not UI_SESSION_SECRET or len(UI_SESSION_SECRET) < 32:
        raise RuntimeError(
            "UI_AUTH_ENABLED=true exige UI_SESSION_SECRET com 32+ caracteres. "
            "Gere com: python -c 'import secrets; print(secrets.token_urlsafe(32))'"
        )


# ============================================================================
# PASSWORD HASHING
# ============================================================================

def hash_password(password: str, *, iterations: int = HASH_ITERATIONS) -> str:
    """Gera hash PBKDF2-HMAC-SHA256 com salt aleatório."""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("ascii"), iterations
    ).hex()
    return f"{HASH_SCHEME}${iterations}${salt}${digest}"


def verify_password(password: str, password_hash: str) -> bool:
    """Verifica password contra hash PBKDF2 (rejeita hashes legados/fracos)."""
    if not password or not isinstance(password_hash, str):
        return False
    try:
        scheme, iterations_raw, salt, expected = password_hash.split("$", 3)
    except ValueError:
        return False
    if scheme != HASH_SCHEME:
        return False
    try:
        iterations = int(iterations_raw)
    except ValueError:
        return False
    if iterations < 100_000 or iterations > 2_000_000:
        return False
    actual = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("ascii"), iterations
    ).hex()
    return hmac.compare_digest(actual, expected)


# ============================================================================
# SESSION MANAGEMENT
# ============================================================================

class SessionManager:
    """Gestão de sessões com timeout e renovação."""

    def __init__(self):
        self._sessions = {}  # token -> {"user": str, "created": datetime, "expires": datetime}
        self._lock = threading.Lock()

    def _cleanup_locked(self, now: datetime) -> None:
        expired = [token for token, session in self._sessions.items() if now > session["expires"]]
        for token in expired:
            self._sessions.pop(token, None)

    def create_session(self, username: str) -> str:
        """Cria nova sessão e devolve token."""
        token = secrets.token_urlsafe(32)
        now = _now()
        with self._lock:
            self._cleanup_locked(now)
            self._sessions[token] = {
                "user": username,
                "created": now,
                "expires": now + timedelta(seconds=UI_SESSION_TIMEOUT),
            }
        return token

    def validate_session(self, token: str) -> Optional[str]:
        """Valida sessão e devolve username se válida."""
        if not token:
            return None
        now = _now()
        with self._lock:
            session = self._sessions.get(token)
            if session is None:
                return None
            if now > session["expires"]:
                self._sessions.pop(token, None)
                return None
            return session["user"]

    def renew_session(self, token: str) -> bool:
        """Renova sessão se ainda válida."""
        if not token:
            return False
        now = _now()
        with self._lock:
            session = self._sessions.get(token)
            if session is None:
                return False
            if now > session["expires"]:
                self._sessions.pop(token, None)
                return False
            session["expires"] = now + timedelta(seconds=UI_SESSION_TIMEOUT)
            return True

    def destroy_session(self, token: str):
        """Destrói sessão."""
        if token:
            with self._lock:
                self._sessions.pop(token, None)

    def cleanup_expired(self):
        """Remove sessões expiradas."""
        with self._lock:
            self._cleanup_locked(_now())


session_manager = SessionManager()


# ============================================================================
# CSRF PROTECTION
# ============================================================================

class CSRFProtection:
    """Proteção CSRF com tokens assinados e vinculados à sessão."""

    def __init__(self):
        self._tokens = {}  # token -> expires
        self._lock = threading.Lock()

    def _cleanup_locked(self, now: datetime) -> None:
        expired = [token for token, expires in self._tokens.items() if now > expires]
        for token in expired:
            self._tokens.pop(token, None)

    def _signature(self, session_token: str, raw: str) -> str:
        return hmac.new(
            UI_SESSION_SECRET.encode("utf-8"),
            f"{session_token}:{raw}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:32]

    def generate_token(self, session_token: str) -> str:
        """Gera token CSRF para uma sessão."""
        if not session_token:
            raise ValueError("sessão ausente")
        raw = secrets.token_urlsafe(32)
        token = f"{raw}.{self._signature(session_token, raw)}"
        now = _now()
        with self._lock:
            self._cleanup_locked(now)
            self._tokens[token] = now + timedelta(minutes=30)
        return token

    def validate_token(self, csrf_token: str, session_token: str) -> bool:
        """Valida token CSRF e assinatura vinculada à sessão."""
        if not csrf_token or not session_token:
            return False
        parts = csrf_token.split(".")
        if len(parts) != 2:
            return False
        raw, signature = parts
        expected = self._signature(session_token, raw)
        if not hmac.compare_digest(signature, expected):
            self.invalidate_token(csrf_token)
            return False
        now = _now()
        with self._lock:
            expires = self._tokens.get(csrf_token)
            if expires is None or now > expires:
                self._tokens.pop(csrf_token, None)
                return False
        return True

    def invalidate_token(self, csrf_token: str):
        """Invalida token após uso."""
        with self._lock:
            self._tokens.pop(csrf_token, None)


csrf_protection = CSRFProtection()


# ============================================================================
# AUTHENTICATION MIDDLEWARE
# ============================================================================

class UIAuthMiddleware(BaseHTTPMiddleware):
    """Middleware de autenticação para UI."""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path in ("/login", "/logout", "/favicon.ico") or path.startswith(("/_stcore/", "/static/")):
            return await call_next(request)
        if path == "/health":
            return await call_next(request)

        if not UI_AUTH_ENABLED:
            return await call_next(request)

        session_token = request.cookies.get("session_token")
        username = session_manager.validate_session(session_token)

        if not username:
            # Navegação de browser vai para o login; clientes de API seguem para receber 401.
            if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
                return RedirectResponse("/login", status_code=302)
            return await call_next(request)

        session_manager.renew_session(session_token)
        request.state.username = username
        request.state.session_token = session_token

        if request.method in ("POST", "PUT", "DELETE", "PATCH") and not request.headers.get("x-api-key"):
            csrf_token = request.headers.get("X-CSRF-Token")
            if not csrf_token or not csrf_protection.validate_token(csrf_token, session_token):
                return JSONResponse({"error": "CSRF token inválido ou ausente"}, status_code=403)
            csrf_protection.invalidate_token(csrf_token)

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
        return HTMLResponse(html)

    @app.post("/login")
    async def login(request: Request):
        """Processa login."""
        client_host = request.client.host if request.client else "unknown"
        allowed, retry_after = login_limiter.check(client_host)
        if not allowed:
            return HTMLResponse(
                "<h1>Muitas tentativas</h1><p>Tente novamente mais tarde.</p>",
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )
        form = await request.form()
        username = str(form.get("username", ""))
        password = str(form.get("password", ""))

        valid_user = hmac.compare_digest(username, UI_AUTH_USERNAME)
        valid_password = verify_password(password, UI_AUTH_PASSWORD_HASH)
        if not (valid_user and valid_password):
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

        session_token = session_manager.create_session(username)
        response = RedirectResponse("/", status_code=302)
        response.set_cookie(
            key="session_token",
            value=session_token,
            httponly=True,
            secure=request.url.scheme == "https",
            samesite="strict",
            max_age=UI_SESSION_TIMEOUT,
            path="/",
        )
        return response

    @app.get("/auth/csrf")
    async def csrf_token(request: Request):
        """Gera token CSRF para uma sessão autenticada."""
        session_token = request.cookies.get("session_token")
        if not session_manager.validate_session(session_token):
            raise HTTPException(status_code=401, detail="Não autenticado")
        return {"csrf_token": csrf_protection.generate_token(session_token)}

    @app.get("/logout")
    async def logout(request: Request):
        """Logout e destrói sessão."""
        session_token = request.cookies.get("session_token")
        if session_token:
            session_manager.destroy_session(session_token)

        response = RedirectResponse("/login", status_code=302)
        response.delete_cookie("session_token", path="/")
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
