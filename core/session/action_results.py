"""Resultado confirmado pelo handler não é o mesmo que ausência de exceção."""
from ..toolbox import tools


def assess(tool_id, outcome):
    writing = tool_id in tools.WRITE_TOOLS
    if (not isinstance(outcome, dict) or not isinstance(outcome.get("result"), dict)
            or outcome.get("tool_id", tool_id) != tool_id):
        return ("uncertain" if writing else "failed"), {"erro": "Resultado não confirmado."}
    result = outcome["result"]
    details = {"observed_at": outcome.get("observed_at"), "verified": False}
    if writing:
        if tool_id != "backup.create":
            return "uncertain", {**details, "erro": "A ação não tem uma verificação de resultado definida."}
        # Apenas metadados necessários; nunca guardar paths/segredos no resultado da tarefa.
        details["result"] = {key: result[key] for key in ("status", "size_bytes", "created_at", "backup_id") if key in result}
        status = result.get("status")
        if status == "ok" and result.get("integrity_verified") is True and type(result.get("size_bytes")) is int and result["size_bytes"] > 0:
            details["verified"] = True
            return "done", details
        if status in ("failed", "skipped"):
            return status, {**details, "erro": "O backup falhou." if status == "failed" else "O backup não foi realizado."}
        return "uncertain", {**details, "erro": "Não foi possível confirmar a integridade do backup."}
    if result.get("available") is False or result.get("status") in ("failed", "skipped"):
        return "failed", {**details, "erro": "A consulta não confirmou um resultado disponível."}
    return "done", {**details, "verified": True, "result": result}
