"""PRAGMAs do SQLite e degradação segura quando o FTS5 não está disponível."""
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from core import database, migrations, models
from core.brain import knowledge


def test_sqlite_connections_use_safe_pragmas():
    with database.engine.connect() as connection:
        assert connection.execute(text("PRAGMA foreign_keys")).scalar() == 1
        assert connection.execute(text("PRAGMA busy_timeout")).scalar() == 15000
        if database.engine.url.database != ":memory:":
            assert str(connection.execute(text("PRAGMA journal_mode")).scalar()).lower() == "wal"


def test_knowledge_recall_falls_back_when_fts_is_missing(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'no-fts.db').as_posix()}")
    try:
        migrations.initialize_schema(engine)
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE knowledge_fts"))
        Session = sessionmaker(bind=engine)
        with Session() as db:
            saved = knowledge.remember(db, "O Grafana usa a porta 3000 no servidor do lab.")
            assert saved["saved"]
            # A chamada ao FTS falha, mas não desfaz a transação em curso.
            assert knowledge._fts_available(db) is False
            item = models.KnowledgeItem(kind="fact", text="A memória continua a funcionar sem FTS.",
                                        tags=[], source_refs=[], sha="b" * 64, chars=34, tokens_est=9)
            db.add(item)
            db.flush()
            assert knowledge._fts_available(db) is False
            db.commit()
            assert db.get(models.KnowledgeItem, item.id) is not None
            found = knowledge.recall(db, "grafana")
            assert found["items"] and "Grafana" in found["items"][0]["text"]
    finally:
        engine.dispose()
