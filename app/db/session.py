from datetime import datetime, timedelta
import os
from sqlalchemy import create_engine, text, update
from sqlalchemy.orm import sessionmaker
from app.config import get_settings
from app.db.models import Article, Base

settings = get_settings()
os.makedirs(settings.data_dir, exist_ok=True)
db_url = settings.sqlalchemy_database_url
connect_args = {"check_same_thread": False} if db_url.startswith("sqlite") else {}
engine = create_engine(db_url, pool_pre_ping=True, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _ensure_column(table: str, col: str, ddl_sqlite: str, ddl_pg: str) -> None:
    with engine.begin() as conn:
        if db_url.startswith("sqlite"):
            cols = [r[1] for r in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()]
            if col not in cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {ddl_sqlite}"))
        else:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {ddl_pg}"))


def init_db() -> None:
    if db_url.startswith("postgresql"):
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=engine)
    _ensure_column("sources", "category", "VARCHAR(48) DEFAULT 'general'", "VARCHAR(48) DEFAULT 'general'")
    _ensure_column("profiles", "categories", "TEXT DEFAULT '[\"ai_tech\",\"chips_hardware\"]'", "JSONB DEFAULT '[\"ai_tech\",\"chips_hardware\"]'::jsonb")
    _ensure_column("profiles", "category_diverse_mode", "BOOLEAN DEFAULT 0", "BOOLEAN DEFAULT FALSE")


def purge_expired_article_text(db) -> int:
    cutoff = datetime.utcnow() - timedelta(days=settings.article_retention_days)
    stmt = update(Article).where(Article.published_at < cutoff, Article.text.is_not(None)).values(text=None)
    res = db.execute(stmt)
    db.commit()
    return res.rowcount or 0
