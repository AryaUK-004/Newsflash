from datetime import date
from typing import Dict, List, TypedDict


class AgentState(TypedDict):
    run_id: int
    run_date: date
    already_sent_today: bool
    healthy_sources: List[Dict]
    ingested_article_ids: List[int]
    clusters_ranked: List[Dict]
    briefing_items: List[Dict]
    audio_path: str | None
    sources_ok: int
    sources_failed: int
    errors: List[str]
    plan_notes: List[str]
    status: str
