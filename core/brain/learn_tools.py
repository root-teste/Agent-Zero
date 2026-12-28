"""Learning tools - second brain (Obsidian) search and summarization."""
import sqlite3
from pathlib import Path
from datetime import datetime, timezone

from ..config import settings


class LearnUnavailable(Exception):
    pass


def _get_memory_db() -> sqlite3.Connection | None:
    """Get connection to memory database (read-only)."""
    if not settings.SECOND_BRAIN_ROOT:
        return None
    
    base = Path(settings.SECOND_BRAIN_ROOT).resolve()
    memory_path = (base / "90-Config/memoria.sqlite").resolve()
    
    # Security: ensure path is within allowed base
    if not memory_path.is_relative_to(base) or not memory_path.is_file():
        return None
    
    try:
        # Read-only connection
        conn = sqlite3.connect(f"file:{memory_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn
    except Exception:
        return None


def _fts_terms(query: str) -> str | None:
    import re
    words = [w for w in re.findall(r"[0-9A-Za-zÀ-ÿ_]+", query or "") if len(w) > 2][:10]
    return " OR ".join(f'"{w}"' for w in words) if words else None


def learn_notes(query: str = "", limit: int = 10):
    """Busca no índice do segundo cérebro (FTS5 `memory`: title, body, source, path, ref). Leitura."""
    conn = _get_memory_db()
    if not conn:
        return {"available": False, "error": "Memory database not configured or not accessible"}
    try:
        limit = max(1, min(int(limit), 20))
        terms = _fts_terms(query)
        if terms:
            rows = conn.execute(
                "SELECT title, path, source, snippet(memory, 1, '', '', ' … ', 40) AS preview "
                "FROM memory WHERE memory MATCH ? ORDER BY bm25(memory, 4.0, 1.0) LIMIT ?",
                (terms, limit)).fetchall()
        else:
            rows = conn.execute("SELECT title, path, source, substr(body, 1, 240) AS preview "
                                "FROM memory LIMIT ?", (limit,)).fetchall()
        notes = [{"title": r["title"] or "Sem título", "path": r["path"], "source": r["source"],
                  "content_preview": (r["preview"] or "")[:400]} for r in rows]
        return {"available": True, "source": "Second brain (Obsidian SQLite)", "classification": "internal",
                "external_delegation": False, "observed_at": datetime.now(timezone.utc).isoformat(),
                "query": query, "total_results": len(notes), "notes": notes}
    except Exception as e:  # noqa: BLE001
        return {"available": False, "error": f"Search failed: {type(e).__name__}"}
    finally:
        conn.close()


def learn_summarize(text: str, max_tokens: int = 200):
    """Summarize a long text using local model.
    
    Args:
        text: Text to summarize
        max_tokens: Maximum tokens in summary (default: 200)
    
    Returns:
        Summary of the text
    """
    if not settings.LOCAL_MODEL_ENABLED:
        return {
            "available": False,
            "error": "Local model not enabled"
        }
    
    try:
        from ..llm.local_model import generate_stream
        
        prompt = f"""Resuma o seguinte texto em no máximo {max_tokens} tokens, mantendo os pontos principais:

{text}

Resumo:"""
        
        # Generate summary (simplified - in production, use streaming)
        # For now, return a placeholder
        return {
            "available": False,
            "error": "Summarization not yet implemented (requires streaming integration)",
            "text_length": len(text),
            "max_tokens": max_tokens
        }
    
    except Exception as e:
        return {
            "available": False,
            "error": f"Summarization failed: {type(e).__name__}"
        }


def learn_recommend(context: str, limit: int = 5):
    """Recommend related notes based on context.
    
    Args:
        context: Context or topic
        limit: Maximum number of recommendations (default: 5)
    
    Returns:
        List of recommended notes
    """
    # Simple keyword-based recommendation
    conn = _get_memory_db()
    if not conn:
        return {
            "available": False,
            "error": "Memory database not configured"
        }
    
    try:
        # Extract keywords from context (simple split)
        keywords = [word.strip(".,!?;:") for word in context.split() if len(word) > 3]
        keywords = keywords[:5]  # Limit to 5 keywords
        
        if not keywords:
            return {
                "available": True,
                "context": context,
                "total_recommendations": 0,
                "recommendations": []
            }
        
        # Search for notes containing keywords
        recommendations = []
        notes_table = "notes"  # Assume default table name
        
        # Try to find the right table
        cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [row[0] for row in cursor.fetchall()]
        for table in tables:
            if "note" in table.lower() or "memoria" in table.lower():
                notes_table = table
                break
        
        for keyword in keywords:
            sql = f"""
                SELECT * FROM {notes_table}
                WHERE title LIKE ? OR content LIKE ?
                LIMIT 2
            """
            cursor = conn.execute(sql, (f"%{keyword}%", f"%{keyword}%"))
            rows = cursor.fetchall()
            
            for row in rows:
                note_dict = dict(row)
                recommendations.append({
                    "id": note_dict.get("id"),
                    "title": note_dict.get("title", "Untitled"),
                    "matched_keyword": keyword,
                    "relevance": "high" if keyword in (note_dict.get("title") or "") else "medium"
                })
        
        # Remove duplicates and limit
        seen = set()
        unique_recs = []
        for rec in recommendations:
            if rec["id"] not in seen:
                seen.add(rec["id"])
                unique_recs.append(rec)
                if len(unique_recs) >= limit:
                    break
        
        observed_at = datetime.now(timezone.utc).isoformat()
        
        return {
            "available": True,
            "source": "Second brain (keyword matching)",
            "classification": "internal",
            "external_delegation": False,
            "observed_at": observed_at,
            "context": context,
            "keywords_used": keywords,
            "total_recommendations": len(unique_recs),
            "recommendations": unique_recs
        }
    
    except Exception as e:
        return {
            "available": False,
            "error": f"Recommendation failed: {type(e).__name__}"
        }
    finally:
        if conn:
            conn.close()


def learn_flashcards(topic: str, count: int = 10):
    """Generate flashcards for a topic using local model.
    
    Args:
        topic: Topic to generate flashcards for
        count: Number of flashcards to generate (default: 10)
    
    Returns:
        List of flashcards (question/answer pairs)
    """
    if not settings.LOCAL_MODEL_ENABLED:
        return {
            "available": False,
            "error": "Local model not enabled"
        }
    
    try:
        # Placeholder - in production, integrate with local model
        return {
            "available": False,
            "error": "Flashcard generation not yet implemented (requires LLM integration)",
            "topic": topic,
            "requested_count": count
        }
    
    except Exception as e:
        return {
            "available": False,
            "error": f"Flashcard generation failed: {type(e).__name__}"
        }
