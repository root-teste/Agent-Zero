"""Fixed aggregate PostgreSQL diagnostics; no arbitrary SQL or query text export."""
from urllib.parse import urlsplit
from ..guard import private_connections


class PostgresUnavailable(Exception):
    pass


def diagnose():
    import psycopg
    config = private_connections.load("postgres")
    parts = urlsplit(private_connections.private_url(config["url"], config.get("allow_http", False)))
    try:
        with psycopg.connect(host=parts.hostname, hostaddr=parts.hostname, port=parts.port or 5432,
                             dbname=config["database"], user=config["username"], password=config["password"],
                             connect_timeout=3, sslmode="disable" if config.get("allow_http") else "verify-full",
                             options="-c default_transaction_read_only=on -c statement_timeout=3000 -c lock_timeout=1000 -c search_path=pg_catalog",
                             application_name="agent-zero-readonly", autocommit=False) as db:
            # Refuse privileged accounts even if the operator pasted one accidentally.
            role = db.execute("SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname=current_user").fetchone()
            if role is None or any(role):
                raise PostgresUnavailable("Use uma conta dedicada sem privilégios administrativos.")
            readonly = db.execute("SHOW transaction_read_only").fetchone()[0] == "on"
            if not readonly:
                raise PostgresUnavailable("A conexão não confirmou somente leitura.")
            stats = db.execute("SELECT numbackends,xact_commit,xact_rollback,blks_read,blks_hit,deadlocks,temp_files,temp_bytes,stats_reset FROM pg_stat_database WHERE datname=current_database()").fetchone()
            activity = db.execute("SELECT COALESCE(state,'unknown'),count(*) FROM pg_stat_activity WHERE datname=current_database() GROUP BY state").fetchall()
            locks = db.execute("SELECT count(*) FROM pg_locks WHERE NOT granted").fetchone()[0]
            tables = db.execute("SELECT count(*),COALESCE(sum(n_live_tup),0),COALESCE(sum(n_dead_tup),0),COALESCE(sum(seq_scan),0),COALESCE(sum(idx_scan),0) FROM pg_stat_user_tables").fetchone()
            db.rollback()
        if stats is None:
            raise PostgresUnavailable("Estatísticas indisponíveis para esta conta.")
        keys = ("connections", "commits", "rollbacks", "blocks_read", "blocks_hit", "deadlocks", "temp_files", "temp_bytes", "stats_reset")
        result = dict(zip(keys, stats))
        result["stats_reset"] = stats[-1].isoformat() if stats[-1] else None
        result["cache_hit_ratio"] = stats[4] / (stats[3] + stats[4]) if stats[3] + stats[4] else None
        return {"status": "ok", "read_only_verified": readonly, "database": result,
                "activity": {state: int(count) for state, count in activity}, "waiting_locks_cluster": locks,
                "tables": dict(zip(("count", "live_rows_estimate", "dead_rows_estimate", "sequential_scans", "index_scans"), [int(v) for v in tables])),
                "limitations": "Contadores cumulativos e estimativas; compare amostras. Sem textos SQL ou reparos automáticos."}
    except psycopg.Error:
        raise PostgresUnavailable("Diagnóstico PostgreSQL indisponível; verifique a conexão e as permissões locais.") from None
