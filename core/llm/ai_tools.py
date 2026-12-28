"""AI model tools - list available models from Ollama and 9Router."""
import json
import requests
from datetime import datetime, timezone

from ..config import settings


class AIUnavailable(Exception):
    pass


def _get_ollama_models() -> list[dict]:
    """Get models from local Ollama instance."""
    if not settings.LOCAL_MODEL_ENABLED:
        return []
    
    try:
        response = requests.get(
            f"{settings.OLLAMA_URL}/api/tags",
            timeout=(3, 10)
        )
        
        if response.status_code != 200:
            return []
        
        data = response.json()
        models = []
        
        for model in data.get("models", []):
            models.append({
                "name": model.get("name", "unknown"),
                "size": model.get("size", 0),
                "size_gb": round(model.get("size", 0) / (1024**3), 2),
                "digest": model.get("digest", "")[:12],
                "modified_at": model.get("modified_at", ""),
                "source": "ollama"
            })
        
        return models
    except Exception:
        return []


def _get_ninerouter_models() -> list[dict]:
    """Get models from 9Router (local AI gateway)."""
    # 9Router is on Servidor-2 at 10.20.0.90:20128
    # But we access it via tunnel at localhost:20128
    try:
        response = requests.get(
            "http://127.0.0.1:20128/v1/models",
            timeout=(3, 10)
        )
        
        if response.status_code != 200:
            return []
        
        data = response.json()
        models = []
        
        for model in data.get("data", []):
            model_id = model.get("id", "unknown")
            owned_by = model.get("owned_by", "unknown")
            
            # Extract capabilities if available
            capabilities = model.get("capabilities", {})
            
            models.append({
                "name": model_id,
                "provider": owned_by,
                "context_length": model.get("context_length", 0),
                "max_output": model.get("max_completion_tokens", 0),
                "vision": capabilities.get("vision", False),
                "tools": capabilities.get("tools", False),
                "reasoning": capabilities.get("reasoning", False),
                "source": "9router"
            })
        
        return models
    except Exception:
        return []


def ai_models():
    """List all available AI models (Ollama + 9Router).
    
    Returns:
        Dictionary with model lists from both sources.
    """
    all_models = []
    
    # 1. Ollama models (local)
    ollama_models = _get_ollama_models()
    all_models.extend(ollama_models)
    
    # 2. 9Router models (local gateway)
    ninerouter_models = _get_ninerouter_models()
    all_models.extend(ninerouter_models)
    
    # Add metadata
    observed_at = datetime.now(timezone.utc).isoformat()
    
    # Calculate statistics
    ollama_count = len(ollama_models)
    ninerouter_count = len(ninerouter_models)
    total_size_gb = sum(m.get("size_gb", 0) for m in ollama_models)
    
    # Group by source
    by_source = {
        "ollama": ollama_models,
        "9router": ninerouter_models
    }
    
    return {
        "available": True,
        "source": "Ollama API + 9Router API",
        "classification": "internal",
        "external_delegation": False,
        "observed_at": observed_at,
        "total_models": len(all_models),
        "ollama_models": ollama_count,
        "ninerouter_models": ninerouter_count,
        "total_size_gb": round(total_size_gb, 2),
        "by_source": by_source,
        "models": all_models
    }


def ai_metrics():
    """Get AI usage metrics and statistics.
    
    Returns information about:
    - Model usage patterns
    - Estimated token consumption
    - Queue status
    """
    from . import inference_metrics
    
    observed_at = datetime.now(timezone.utc).isoformat()
    
    try:
        # Get metrics from inference_metrics module
        metrics = inference_metrics.get_summary()
        
        return {
            "available": True,
            "source": "inference_metrics",
            "classification": "internal",
            "external_delegation": False,
            "observed_at": observed_at,
            "metrics": metrics
        }
    except Exception as e:
        return {
            "available": False,
            "error": f"Metrics unavailable: {type(e).__name__}"
        }


def ai_queue():
    """Get AI processing queue status.
    
    Returns information about:
    - Pending tasks
    - Running tasks
    - Completed tasks
    """
    from ..ops import queue_service
    
    observed_at = datetime.now(timezone.utc).isoformat()
    
    try:
        # Get queue status
        status = queue_service.get_status()
        
        return {
            "available": True,
            "source": "queue_service",
            "classification": "internal",
            "external_delegation": False,
            "observed_at": observed_at,
            "queue_status": status
        }
    except Exception as e:
        return {
            "available": False,
            "error": f"Queue status unavailable: {type(e).__name__}"
        }
