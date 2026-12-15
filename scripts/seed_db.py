from app.config import get_settings
from app.db.models import Profile, Source
from app.db.session import SessionLocal, init_db
from app.ingestion.sources import DEFAULT_SOURCES


def ensure_seeded() -> None:
    init_db()
    db = SessionLocal()
    try:
        for src in DEFAULT_SOURCES:
            existing = db.query(Source).filter(Source.name == src["name"]).first()
            if not existing:
                db.add(Source(**src))
            elif existing.category in (None, "", "general"):
                existing.category = src.get("category", "general")
        if not db.query(Profile).first():
            db.add(Profile(
                email=get_settings().admin_email or "student@example.com",
                keywords=["AI", "LLM", "semiconductors", "cybersecurity"],
                entities=["OpenAI", "NVIDIA", "Anthropic", "Google"],
                muted_keywords=["celebrity gossip"],
                categories=["ai_tech", "chips_hardware", "politics_policy", "climate_energy", "sports"],
                category_diverse_mode=True,
                description="AI research, foundation models, chip supply chains, and tech policy.",
                delivery_time="07:00",
            ))
        db.commit()
    finally:
        db.close()


if __name__ == "__main__":
    ensure_seeded()
    print(f"Seeded {len(DEFAULT_SOURCES)} multi-category sources and default profile.")
