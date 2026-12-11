# core/models.py

from sqlalchemy import Column, Integer, String, Text, ForeignKey, DateTime, JSON, Boolean, Enum
from sqlalchemy.orm import relationship
from datetime import datetime
import enum
from .database import Base
from .clock import utc_now

# --- Enums para Padronização ---
class TaskStatus(str, enum.Enum):
    TODO = "todo"
    IN_PROGRESS = "in_progress"
    DONE = "done"

class ScriptInterpreter(str, enum.Enum):
    PYTHON = "python3"
    BASH = "bash"

class JobStatus(str, enum.Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    TIMEOUT = "timeout"
    UNCERTAIN = "uncertain"
    NEEDS_REVIEW = "needs_review"

# --- Modelos de Organização ---

class Area(Base):
    __tablename__ = "areas"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True, index=True)
    slug = Column(String, unique=True)
    
    projects = relationship("Project", back_populates="area")

class Project(Base):
    __tablename__ = "projects"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, index=True)
    area_id = Column(Integer, ForeignKey("areas.id"))
    
    area = relationship("Area", back_populates="projects")
    tasks = relationship("Task", back_populates="project")

class Task(Base):
    __tablename__ = "tasks"
    
    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, index=True)
    status = Column(String, default=TaskStatus.TODO)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    
    # Link com Automação
    linked_script_id = Column(Integer, ForeignKey("scripts.id"), nullable=True)
    
    project = relationship("Project", back_populates="tasks")
    script = relationship("Script")

# --- Modelos de Notas ---

class Note(Base):
    __tablename__ = "notes"
    
    id = Column(Integer, primary_key=True, index=True)
    title = Column(String, index=True)
    content = Column(Text, nullable=False)
    area_id = Column(Integer, ForeignKey("areas.id"))
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

class Script(Base):
    __tablename__ = "scripts"
    
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, unique=True, index=True)
    description = Column(Text, nullable=True)
    content = Column(Text, nullable=False) # O código fonte
    interpreter = Column(String, default=ScriptInterpreter.PYTHON)
    
    # Definição de Argumentos (JSON)
    args_schema = Column(JSON, default={})
    cron_schedule = Column(String, nullable=True)
    is_active_automation = Column(Boolean, default=False)
    is_scheduled = Column(Boolean, default=False)
    schedule_interval = Column(Integer, nullable=True)
    
    jobs = relationship("Job", back_populates="script")

class Job(Base):
    __tablename__ = "jobs"
    
    id = Column(Integer, primary_key=True, index=True)
    script_id = Column(Integer, ForeignKey("scripts.id"))
    
    # CORREÇÃO AQUI: run_args recebe (=) a coluna, não subtrai (-)
    run_args = Column(JSON, default={})
    
    status = Column(String, default=JobStatus.PENDING)
    
    started_at = Column(DateTime, default=utc_now)
    finished_at = Column(DateTime, nullable=True)
    
    # Logs de execução
    stdout = Column(Text, nullable=True)
    stderr = Column(Text, nullable=True)
    
    script = relationship("Script", back_populates="jobs")
# core/models.py



class Conversation(Base):
    __tablename__ = "conversations"
    id = Column(Integer, primary_key=True)
    title = Column(String(120), nullable=False)
    created_at = Column(DateTime, default=utc_now)


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False, index=True)
    role = Column(String(20), nullable=False)
    content = Column(Text, nullable=False)
    model = Column(String(200), nullable=True)
    sources = Column(JSON, default=list)


class ConversationProfile(Base):
    __tablename__ = "conversation_profiles"
    conversation_id = Column(Integer, ForeignKey("conversations.id"), primary_key=True)
    profile = Column(String(20), nullable=False)


class PublicDelegation(Base):
    __tablename__ = "public_delegations"
    id = Column(Integer, primary_key=True)
    packet = Column(JSON, nullable=False)
    packet_digest = Column(String(64), nullable=False)
    status = Column(String(20), nullable=False)
    result = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=utc_now)


class SchemaRevision(Base):
    __tablename__ = "schema_revisions"
    version = Column(Integer, primary_key=True)
    applied_at = Column(DateTime, nullable=False, default=utc_now)


class JobExecution(Base):
    __tablename__ = "job_executions"
    job_id = Column(Integer, ForeignKey("jobs.id"), primary_key=True)
    payload = Column(JSON, nullable=False)
    payload_digest = Column(String(64), nullable=False)
    worker_id = Column(String(100), nullable=True)
    token_digest = Column(String(64), nullable=True)
    lease_until = Column(DateTime, nullable=True, index=True)
    report_digest = Column(String(64), nullable=True)




class AgentTask(Base):
    """Acao proposta pelo agente. So acoes de escrita aprovadas pelo utilizador sao executadas.

    Estados: proposed -> running -> done | failed; proposed -> rejected; running sem fim -> uncertain.
    """
    __tablename__ = "agent_tasks"
    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True, index=True)
    title = Column(String(200), nullable=False)
    tool_id = Column(String(60), nullable=False)
    reason = Column(String(300), nullable=False, default="")
    status = Column(String(20), nullable=False, index=True)
    result = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    decided_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    # Ações do agente da sessão (node.exec, node.fix...): os argumentos EXATOS que foram aprovados.
    arguments = Column(JSON, nullable=True)
    risk = Column(String(20), nullable=True)



class AgentSchedule(Base):
    """Agendamento de uma consulta ou a??o. Prop?e-se, aprova-se, e s? ent?o corre por calend?rio.

    Estados: proposed -> active (aprovado) | rejected; active <-> paused; active|paused -> cancelled.
    """
    __tablename__ = "agent_schedules"
    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True, index=True)
    title = Column(String(200), nullable=False)
    tool_id = Column(String(60), nullable=False)
    reason = Column(String(300), nullable=False, default="")
    interval_minutes = Column(Integer, nullable=False)
    status = Column(String(20), nullable=False, index=True)
    next_run_at = Column(DateTime, nullable=True, index=True)
    last_run_at = Column(DateTime, nullable=True)
    last_status = Column(String(20), nullable=True)
    last_result = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    decided_at = Column(DateTime, nullable=True)


class AgentScheduleReview(Base):
    __tablename__ = "agent_schedule_reviews"
    id = Column(Integer, primary_key=True)
    schedule_id = Column(Integer, ForeignKey("agent_schedules.id"), nullable=False, index=True)
    occurrence_at = Column(DateTime, nullable=True)
    note = Column(String(300), nullable=False)
    reviewed_at = Column(DateTime, nullable=False, default=utc_now)


class IntegrationScope(Base):
    __tablename__ = "integration_scopes"
    id = Column(String(36), primary_key=True)
    connection_id = Column(String(36), nullable=False, index=True)
    album_id = Column(String(36), nullable=False)
    title = Column(String(200), nullable=False)
    active = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class SourceEvidence(Base):
    __tablename__ = "source_evidence"
    id = Column(String(64), primary_key=True)
    scope_id = Column(String(36), ForeignKey("integration_scopes.id"), nullable=False, index=True)
    asset_id = Column(String(36), nullable=False)
    payload = Column(JSON, nullable=False)
    digest = Column(String(64), nullable=False)
    active = Column(Integer, nullable=False, default=1)
    observed_at = Column(DateTime, nullable=False, default=utc_now)


class ChangeProposal(Base):
    __tablename__ = "change_proposals"
    id = Column(String(36), primary_key=True)
    kind = Column(String(30), nullable=False)
    payload = Column(JSON, nullable=False)
    digest = Column(String(64), nullable=False)
    status = Column(String(30), nullable=False, index=True)
    result = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)


class Objective(Base):
    __tablename__ = "objectives"
    id = Column(Integer, primary_key=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=False, index=True)
    title = Column(String(200), nullable=False)
    goal = Column(Text, nullable=False)
    criterion = Column(String(500), nullable=False)
    status = Column(String(30), nullable=False, default="ready", index=True)
    plan = Column(JSON, nullable=False)
    events = Column(JSON, nullable=False, default=list)
    stop_reason = Column(String(60), nullable=True)
    review_note = Column(String(500), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)
    updated_at = Column(DateTime, nullable=False, default=utc_now)


class InferenceMeasurement(Base):
    __tablename__ = "inference_measurements"
    id = Column(Integer, primary_key=True)
    objective_id = Column(Integer, ForeignKey("objectives.id"), nullable=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"), nullable=True, index=True)
    model = Column(String(120), nullable=False)
    outcome = Column(String(30), nullable=False)
    streamed = Column(Boolean, nullable=False)
    transport_attempts = Column(Integer, nullable=False, default=0)
    wall_ms = Column(Integer, nullable=False)
    prompt_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    prompt_eval_ns = Column(Integer, nullable=True)
    eval_ns = Column(Integer, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)

class Observation(Base):
    """Último resultado conhecido de uma consulta, com validade. Evita repetir o que já se sabe."""
    __tablename__ = "observations"
    key = Column(String(200), primary_key=True)
    value = Column(JSON, nullable=False)
    observed_at = Column(DateTime, nullable=False)
    ttl_seconds = Column(Integer, nullable=False)


class Node(Base):
    """Aparelho do lab com daemon az-node (pull) ou alcançável por SSH (push)."""
    __tablename__ = "nodes"
    id = Column(String(64), primary_key=True)              # ex.: "vm-sv1" (mesmo id do inventário)
    name = Column(String(120), nullable=False)
    os_family = Column(String(20), nullable=False, default="linux")   # linux | windows | darwin
    address = Column(String(120), nullable=True)            # IP/host LAN ou Tailscale
    ssh_target = Column(String(160), nullable=True)         # ex.: "root@10.20.0.109"
    transport_pref = Column(String(20), nullable=False, default="auto")  # auto | daemon | ssh
    token_digest = Column(String(64), nullable=True)        # sha256 da credencial do daemon
    enroll_digest = Column(String(64), nullable=True)       # sha256 do código de uso único
    enroll_expires_at = Column(DateTime, nullable=True)
    enrolled_at = Column(DateTime, nullable=True)
    last_seen = Column(DateTime, nullable=True)
    capabilities = Column(JSON, nullable=False, default=dict)
    status = Column(String(20), nullable=False, default="known")      # known | enrolling | enrolled | revoked
    created_at = Column(DateTime, nullable=False, default=utc_now)


class NodeCommand(Base):
    """Comando para um nó. Só sai da fila depois de aprovado conforme o risco."""
    __tablename__ = "node_commands"
    id = Column(Integer, primary_key=True)
    node_id = Column(String(64), ForeignKey("nodes.id"), nullable=False, index=True)
    argv = Column(JSON, nullable=False)
    risk = Column(String(20), nullable=False)
    transport = Column(String(10), nullable=False, default="daemon")  # daemon | ssh
    status = Column(String(20), nullable=False, default="queued", index=True)
    # queued -> leased -> done | failed | timeout | uncertain ; rejected
    requested_by = Column(String(60), nullable=False, default="session")
    timeout_s = Column(Integer, nullable=False, default=60)
    approved_at = Column(DateTime, nullable=True)
    lease_until = Column(DateTime, nullable=True)
    exit_code = Column(Integer, nullable=True)
    stdout = Column(Text, nullable=True)
    stderr = Column(Text, nullable=True)
    digest = Column(String(64), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utc_now)
    finished_at = Column(DateTime, nullable=True)


class KnowledgeItem(Base):
    """Conhecimento compactado (fatos/procedimentos/episódios). Privado e local."""
    __tablename__ = "knowledge_items"
    id = Column(Integer, primary_key=True)
    kind = Column(String(20), nullable=False, index=True)    # fact | procedure | episode | summary
    text = Column(Text, nullable=False)
    tags = Column(JSON, nullable=False, default=list)
    source_refs = Column(JSON, nullable=False, default=list)
    sha = Column(String(64), nullable=False, unique=True)
    importance = Column(Integer, nullable=False, default=2)   # 1..5
    tier = Column(String(10), nullable=False, default="hot", index=True)  # hot | warm | cold
    uses = Column(Integer, nullable=False, default=0)
    last_used = Column(DateTime, nullable=True)
    chars = Column(Integer, nullable=False, default=0)
    tokens_est = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, default=utc_now)
