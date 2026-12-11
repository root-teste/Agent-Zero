import pytest
from sqlalchemy import create_engine, inspect, select

from core import migrations, models


def test_existing_data_preserved_and_migration_idempotent(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}")
    try:
        baseline = [table for table in models.Base.metadata.sorted_tables if table.name not in ("schema_revisions", "job_executions", "agent_tasks", "agent_schedules", "agent_schedule_reviews", "integration_scopes", "source_evidence", "change_proposals")]
        models.Base.metadata.create_all(engine, tables=baseline)
        with engine.begin() as db:
            db.execute(models.Note.__table__.insert().values(title="synthetic", content="preserve-me", area_id=None))
        migrations.initialize_schema(engine)
        migrations.initialize_schema(engine)
        with engine.connect() as db:
            assert db.execute(select(models.Note.content)).scalar_one() == "preserve-me"
            assert set(db.execute(select(models.SchemaRevision.version)).scalars()) == set(migrations.KNOWN)
        assert "job_executions" in inspect(engine).get_table_names()
    finally:
        engine.dispose()


def test_unknown_future_schema_refused_before_creating_other_tables(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'future.db').as_posix()}")
    try:
        models.SchemaRevision.__table__.create(engine)
        with engine.begin() as db:
            db.execute(models.SchemaRevision.__table__.insert().values(version=99))
        before = inspect(engine).get_table_names()
        with pytest.raises(RuntimeError, match="desconhecida"):
            migrations.initialize_schema(engine)
        assert inspect(engine).get_table_names() == before
    finally:
        engine.dispose()


def test_missing_table_is_not_silently_recreated_after_revision(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'damaged.db').as_posix()}")
    try:
        migrations.initialize_schema(engine)
        models.JobExecution.__table__.drop(engine)
        with pytest.raises(RuntimeError, match="incompleto"):
            migrations.initialize_schema(engine)
        assert "job_executions" not in inspect(engine).get_table_names()
    finally:
        engine.dispose()
