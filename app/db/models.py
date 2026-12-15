from datetime import datetime, date
from typing import Optional
from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from app.config import get_settings

_USE_PGVECTOR = get_settings().sqlalchemy_database_url.startswith("postgresql")
if _USE_PGVECTOR:
    from pgvector.sqlalchemy import Vector


class Base(DeclarativeBase):
    pass


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    category: Mapped[str] = mapped_column(String(48), default="general")
    url: Mapped[str] = mapped_column(String(512), nullable=False)
    credibility: Mapped[float] = mapped_column(Float, default=0.80)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    consecutive_empty_days: Mapped[int] = mapped_column(Integer, default=0)
    last_item_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class Article(Base):
    __tablename__ = "articles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    url_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, index=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    embedding_json: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    if _USE_PGVECTOR:
        embedding: Mapped[Optional[list]] = mapped_column(Vector(384), nullable=True)
    entities: Mapped[list] = mapped_column(JSON, default=list)
    media_type: Mapped[str] = mapped_column(String(24), default="article")
    image_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    visual_caption: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source: Mapped["Source"] = relationship("Source")


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_date: Mapped[date] = mapped_column(Date, index=True, nullable=False)
    start: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    end: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="running")
    sources_ok: Mapped[int] = mapped_column(Integer, default=0)
    sources_failed: Mapped[int] = mapped_column(Integer, default=0)
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    llm_provider_used: Mapped[str] = mapped_column(String(64), default="")
    errors: Mapped[list] = mapped_column(JSON, default=list)
    plan_notes: Mapped[list] = mapped_column(JSON, default=list)


class Cluster(Base):
    __tablename__ = "clusters"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(256), nullable=False)
    article_ids: Mapped[list] = mapped_column(JSON, default=list)
    centroid_json: Mapped[Optional[list]] = mapped_column(JSON, nullable=True)
    relevance: Mapped[float] = mapped_column(Float, default=0.0)
    importance: Mapped[float] = mapped_column(Float, default=0.0)
    score_breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    story_update_of: Mapped[Optional[str]] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Briefing(Base):
    __tablename__ = "briefings"
    __table_args__ = (UniqueConstraint("briefing_date", name="uq_briefing_date"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"), nullable=False)
    briefing_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    items: Mapped[list] = mapped_column(JSON, default=list)
    citations: Mapped[dict] = mapped_column(JSON, default=dict)
    contradictions: Mapped[list] = mapped_column(JSON, default=list)
    verification_status: Mapped[str] = mapped_column(String(64), default="verified")
    audio_path: Mapped[Optional[str]] = mapped_column(String(512), nullable=True)
    email_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Profile(Base):
    __tablename__ = "profiles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(256), nullable=False)
    subscribed: Mapped[bool] = mapped_column(Boolean, default=True)
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    entities: Mapped[list] = mapped_column(JSON, default=list)
    muted_keywords: Mapped[list] = mapped_column(JSON, default=list)
    categories: Mapped[list] = mapped_column(JSON, default=lambda: ["ai_tech", "chips_hardware"])
    category_diverse_mode: Mapped[bool] = mapped_column(Boolean, default=False)
    description: Mapped[str] = mapped_column(Text, default="")
    delivery_time: Mapped[str] = mapped_column(String(16), default="07:00")
    ranking_weights: Mapped[dict] = mapped_column(
        JSON,
        default=lambda: {"relevance": 0.40, "entity_prominence": 0.25, "credibility": 0.20, "recency": 0.15},
    )


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    briefing_id: Mapped[int] = mapped_column(ForeignKey("briefings.id"), nullable=False)
    briefing_item_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rating: Mapped[int] = mapped_column(Integer, nullable=False)
    features_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
