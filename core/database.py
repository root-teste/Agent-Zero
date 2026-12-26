# core/database.py
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base
from sqlalchemy.orm import sessionmaker
from .config import settings

# Define o arquivo do banco de dados local
SQLALCHEMY_DATABASE_URL = settings.DATABASE_URL
_IS_SQLITE = SQLALCHEMY_DATABASE_URL.startswith("sqlite:")

# Cria a engine de conexão
# check_same_thread=False é necessário apenas para SQLite
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False, "timeout": 15} if _IS_SQLITE else {},
    pool_pre_ping=not _IS_SQLITE,
)

if _IS_SQLITE:
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        try:
            # Integridade referencial e espera por locks de escritores concorrentes.
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=15000")
            if ":memory:" not in SQLALCHEMY_DATABASE_URL:
                # WAL permite leitores durante a escrita (API/sentinela/nós em processos separados).
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
        finally:
            cursor.close()

# Cria a sessão que será usada nas requisições
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Classe base para os modelos herdarem
Base = declarative_base()

# Função utilitária para obter o banco de dados (Dependency Injection)
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
