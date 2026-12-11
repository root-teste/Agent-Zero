"""Revisões aditivas explícitas. Não altera nem apaga colunas existentes."""
from sqlalchemy import inspect, select

from . import models
from .clock import utc_now

LATEST = 11
KNOWN = (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11)


def _create_revision_1(connection):
    baseline = [table for table in models.Base.metadata.sorted_tables
                if table.name not in ("schema_revisions", "job_executions", "agent_tasks", "agent_schedules", "agent_schedule_reviews", "integration_scopes", "source_evidence", "change_proposals", "objectives", "inference_measurements", "observations",
                                      "nodes", "node_commands", "knowledge_items")]
    models.Base.metadata.create_all(connection, tables=baseline)


def _create_table(model):
    def apply(connection):
        model.__table__.create(connection, checkfirst=True)
    return apply


def _create_integrations(connection):
    for model in (models.IntegrationScope, models.SourceEvidence, models.ChangeProposal):
        model.__table__.create(connection, checkfirst=True)


def _create_objectives(connection):
    for model in (models.Objective, models.InferenceMeasurement):
        model.__table__.create(connection, checkfirst=True)


STEPS = {
    1: _create_revision_1,
    2: _create_table(models.JobExecution),
    3: _create_table(models.AgentTask),
    4: _create_table(models.AgentSchedule),
    5: _create_table(models.AgentScheduleReview),
    6: _create_integrations,
    7: _create_objectives,
    8: _create_table(models.Observation),
    9: lambda connection: [m.__table__.create(connection, checkfirst=True) for m in (models.Node, models.NodeCommand)],
    10: lambda connection: _create_knowledge(connection),
    11: lambda connection: _agent_task_arguments(connection),
}


def _agent_task_arguments(connection):
    """Rev 11: tarefas propostas guardam os argumentos exatos e o risco (fila de aprovações do painel)."""
    from sqlalchemy import inspect, text
    columns = {column["name"] for column in inspect(connection).get_columns("agent_tasks")}
    if "arguments" not in columns:
        connection.execute(text("ALTER TABLE agent_tasks ADD COLUMN arguments JSON"))
    if "risk" not in columns:
        connection.execute(text("ALTER TABLE agent_tasks ADD COLUMN risk VARCHAR(20)"))


def _create_knowledge(connection):
    from sqlalchemy import text
    models.KnowledgeItem.__table__.create(connection, checkfirst=True)
    if connection.dialect.name == "sqlite":
        # Índice de texto completo (conteúdo externo: não duplica o texto).
        connection.execute(text(
            "CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5("
            "text, tags, content='knowledge_items', content_rowid='id', tokenize='unicode61 remove_diacritics 2')"))


def initialize_schema(engine):
    with engine.begin() as connection:
        models.SchemaRevision.__table__.create(connection, checkfirst=True)
        applied = set(connection.execute(select(models.SchemaRevision.version)).scalars())
        if any(version not in KNOWN for version in applied):
            raise RuntimeError("Banco com revisão desconhecida; atualização recusada sem modificar os dados.")
        # Cada revisão só pode existir se a anterior também existir.
        if applied and any(version > 1 and (version - 1) not in applied for version in applied):
            raise RuntimeError("Histórico de revisões inconsistente")
        for version in KNOWN:
            if version in applied:
                continue
            STEPS[version](connection)
            connection.execute(models.SchemaRevision.__table__.insert().values(version=version, applied_at=utc_now()))
            applied.add(version)
        inspector = inspect(connection)
        for table in models.Base.metadata.sorted_tables:
            if not inspector.has_table(table.name):
                raise RuntimeError("Banco incompleto para esta revisão; recuperar/verificar antes de iniciar.")
            existing = {column["name"] for column in inspector.get_columns(table.name)}
            if not set(table.columns.keys()).issubset(existing):
                raise RuntimeError("Colunas incompatíveis com esta revisão; migração específica necessária.")
