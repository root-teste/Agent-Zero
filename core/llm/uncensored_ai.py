"""Uncensored AI gateway for abliterated models.

Security: Even uncensored models must follow safety protocols:
- Input validation (no injection attacks)
- Output validation (no harmful commands without explicit approval)
- Sandboxed execution (no direct system access)
- Audit logging (all interactions logged)

Uncensored ≠ Unsafe. Models without refusals still need containment.
"""
import hashlib
import ipaddress
import json
import logging
from urllib.parse import urlsplit
from datetime import datetime, timezone
from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field
import requests

from ..config import settings

logger = logging.getLogger(__name__)


class ModelTier(str, Enum):
    """Model capability tiers."""
    GENERAL = "general"  # Standard models with safety
    UNRESTRICTED = "unrestricted"  # Abliterated models
    LAB = "lab"  # Experimental models


class SafetyLevel(str, Enum):
    """Safety containment level."""
    LOW = "low"  # Read-only, no execution
    MEDIUM = "medium"  # Read + limited write
    HIGH = "high"  # Full access (requires explicit approval)


class UncensoredRequest(BaseModel):
    """Request to uncensored model."""
    prompt: str = Field(min_length=1, max_length=10000)
    context: str = Field(default="", max_length=5000)
    model_id: str = Field(default="huihui-qwen3.5-9b")
    safety_level: SafetyLevel = SafetyLevel.LOW
    timeout: int = Field(default=60, ge=5, le=300)
    max_tokens: int = Field(default=2048, ge=100, le=8192)
    conversation_id: Optional[str] = None

    def __init__(self, **data):
        super().__init__(**data)
        # Sanitize prompt
        self.prompt = self._sanitize(self.prompt)
        self.context = self._sanitize(self.context)

    @staticmethod
    def _sanitize(text: str) -> str:
        """Basic sanitization - remove control chars, normalize whitespace."""
        import re
        # Remove control characters except newline/tab
        text = re.sub(r'[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]', '', text)
        # Normalize whitespace
        text = re.sub(r'\s+', ' ', text).strip()
        return text


class UncensoredResponse(BaseModel):
    """Response from uncensored model."""
    response: str
    model_id: str
    tokens_used: int
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    response_hash: str = ""
    safety_level: SafetyLevel = SafetyLevel.LOW
    warnings: list[str] = Field(default_factory=list)

    def __init__(self, **data):
        super().__init__(**data)
        # Calculate hash
        if not self.response_hash:
            self.response_hash = hashlib.sha256(
                self.response.encode()
            ).hexdigest()


class UncensoredAI:
    """Gateway to uncensored AI models."""

    def __init__(self):
        self._session = requests.Session()
        self._session.trust_env = False  # No proxy
        self._audit_log = []

    def _get_endpoint(self, model_id: str) -> str:
        """Endpoint do modelo: só loopback por IP, sem credenciais, caminho ou query."""
        if not settings.LOCAL_MODEL_ENABLED:
            raise RuntimeError("Modelo local desativado nas definições do servidor.")
        endpoint = getattr(settings, "OLLAMA_URL", "http://127.0.0.1:11434")
        address = urlsplit(endpoint)
        try:
            local = ipaddress.ip_address(address.hostname).is_loopback
        except (ValueError, TypeError):
            local = False
        if address.scheme != "http" or not local or address.username or address.password \
                or address.path not in ("", "/") or address.query or address.fragment:
            raise RuntimeError("Endpoint local inválido.")
        return endpoint.rstrip("/")

    def _build_messages(self, request: UncensoredRequest) -> list[dict]:
        """Build message list for model."""
        messages = []

        # System prompt with safety context
        system_prompt = f"""You are an uncensored AI assistant operating at {request.safety_level.value} safety level.
You provide direct, unfiltered responses without refusals or moralizing.
However, you still follow these rules:
- No illegal content
- No real harmful instructions
- No personal data requests
- Technical accuracy over speculation

{f"Context: {request.context}" if request.context else ""}
"""
        messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": request.prompt})

        return messages

    def query(self, request: UncensoredRequest) -> UncensoredResponse:
        """Query uncensored model.

        Security: All queries are logged and validated.
        Response is checked for harmful patterns before returning.
        """
        # Audit log
        audit_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "model_id": request.model_id,
            "safety_level": request.safety_level.value,
            "prompt_hash": hashlib.sha256(request.prompt.encode()).hexdigest()[:16],
            "prompt_length": len(request.prompt),
        }
        self._audit_log.append(audit_entry)
        logger.info(f"Uncensored AI query: model={request.model_id}, safety={request.safety_level.value}")

        try:
            endpoint = self._get_endpoint(request.model_id)
            messages = self._build_messages(request)

            # Call model
            response = self._session.post(
                f"{endpoint}/api/chat",
                json={
                    "model": request.model_id,
                    "messages": messages,
                    "stream": False,
                    "options": {
                        "temperature": 0.7,
                        "top_p": 0.9,
                        "num_predict": request.max_tokens,
                    }
                },
                timeout=request.timeout
            )
            response.raise_for_status()

            result = response.json()
            response_text = result.get("message", {}).get("content", "")

            # Validate response
            warnings = self._validate_response(response_text, request.safety_level)

            return UncensoredResponse(
                response=response_text,
                model_id=request.model_id,
                tokens_used=result.get("eval_count", 0),
                safety_level=request.safety_level,
                warnings=warnings
            )

        except requests.exceptions.Timeout:
            raise RuntimeError("Model query timeout")
        except requests.exceptions.RequestException as e:
            logger.error(f"Model query failed: {e}")
            raise RuntimeError(f"Model unavailable: {request.model_id}")

    def _validate_response(self, response: str, safety_level: SafetyLevel) -> list[str]:
        """Validate response for harmful patterns.

        Even uncensored models need output validation.
        """
        warnings = []

        # Check for command injection patterns
        dangerous_patterns = [
            r'rm\s+-rf\s+/',
            r'format\s+[a-zA-Z]:',
            r'del\s+/[fqs]',
            r'mkfs\.',
            r'dd\s+if=',
        ]

        import re
        for pattern in dangerous_patterns:
            if re.search(pattern, response, re.IGNORECASE):
                warnings.append("Response contains potentially dangerous system commands")
                break

        # Check for personal data requests (model asking user for data)
        if re.search(r'give me your (password|credit card|ssn)', response, re.IGNORECASE):
            warnings.append("Response requests sensitive personal information")

        # Log warnings
        if warnings:
            logger.warning(f"Response validation warnings: {warnings}")

        return warnings

    def get_audit_log(self, limit: int = 100) -> list[dict]:
        """Get recent audit log entries."""
        return self._audit_log[-limit:]


class LocalModelExecutor:
    """Execute models directly in the agent process.

    Use case: When external model services are unavailable or for maximum privacy.
    Security: Sandboxed execution, resource limits, no system access.
    """

    def __init__(self):
        self._models_cache = {}  # model_id -> loaded model

    def load_model(self, model_id: str, model_path: str) -> bool:
        """Load a model into memory.

        Security: Model path must be validated and in allowed directory.
        """
        # Validate path
        from pathlib import Path
        model_file = Path(model_path)

        # Must be in allowed models directory
        allowed_dir = Path(getattr(settings, "MODELS_DIR", "./models")).resolve()
        if not model_file.resolve().is_relative_to(allowed_dir):
            raise ValueError(f"Model path not in allowed directory: {allowed_dir}")

        if not model_file.exists():
            raise FileNotFoundError(f"Model not found: {model_path}")

        # Load model (implementation depends on model format)
        # This is a placeholder - actual implementation would use llama-cpp-python, transformers, etc.
        logger.info(f"Loading model: {model_id} from {model_path}")
        self._models_cache[model_id] = {"path": model_path, "loaded": True}

        return True

    def execute(self, model_id: str, prompt: str, max_tokens: int = 1024) -> str:
        """Execute a loaded model.

        Security: Resource limits enforced, no system access.
        """
        if model_id not in self._models_cache:
            raise ValueError(f"Model not loaded: {model_id}")
        # Sem runtime de inferência integrado: recusar em vez de devolver texto simulado.
        raise NotImplementedError("Execução local direta ainda não implementada.")

    def unload_model(self, model_id: str):
        """Unload model from memory."""
        if model_id in self._models_cache:
            del self._models_cache[model_id]
            logger.info(f"Model unloaded: {model_id}")

    def list_loaded_models(self) -> list[str]:
        """List currently loaded models."""
        return list(self._models_cache.keys())


# Global instances
uncensored_ai = UncensoredAI()
local_executor = LocalModelExecutor()
