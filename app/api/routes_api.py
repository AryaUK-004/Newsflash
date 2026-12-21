from datetime import date, datetime, timedelta
import os
import re
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
import httpx
from pydantic import BaseModel
from app.config import get_settings
from app.db.models import Article, Briefing, Cluster, Feedback, Profile, Run, Source
from app.db.session import SessionLocal
from app.delivery.emailer import build_briefing_html, send_email
from app.ingestion.pulse import load_or_refresh_pulse
from app.llm.gateway import LLMGateway
from app.multimodal.exporter import export_briefing_pdf
from app.security import require_auth, sanitize_article_for_llm, verify_action_token

router = APIRouter(tags=["API"])
settings = get_settings()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class FeedbackIn(BaseModel):
    briefing_id: int
    item_id: str
    rating: int


class AskIn(BaseModel):
    question: str


@router.get("/health")
def health():
    return {"status": "ok", "service": "newsflash-PGCP-AI-007"}


@router.get("/pulse")
def get_pulse(refresh: bool = False):
    return load_or_refresh_pulse(force=refresh)


@router.post("/ask")
def ask_analyst(payload: AskIn, _user: str = Depends(require_auth), db=Depends(get_db)):
    q = payload.question.strip()
    if len(q) < 3:
        raise HTTPException(400, "Please enter a longer question.")
    q_words = set(re.findall(r"[a-z0-9]{3,}", q.lower()))
    recent = db.query(Article).filter(Article.published_at >= datetime.utcnow() - timedelta(days=7)).order_by(Article.published_at.desc()).limit(200).all()

    scored = []
    for a in recent:
        blob = f"{a.title} {a.summary} {' '.join(a.entities or [])}".lower()
        overlap = sum(1 for w in q_words if w in blob)
        if overlap > 0:
            scored.append((overlap, a))
    scored.sort(key=lambda x: x[0], reverse=True)
    top_arts = [a for _, a in scored[:5]] or recent[:4]
    if not top_arts:
        return {"answer": "No recent articles available yet. Trigger an agent run first.", "citations": {}}

    cites = {str(i): {"source": a.source.name if a.source else "Source", "title": a.title, "url": a.url} for i, a in enumerate(top_arts, start=1)}
    context_block = "\n\n".join(
        f"[{i}] ({cites[str(i)]['source']}) {a.title}\n<article_data>{sanitize_article_for_llm(a.text or a.summary, 600)}</article_data>"
        for i, a in enumerate(top_arts, start=1)
    )
    gw = LLMGateway()
    ans = gw.complete(
        "You are Newsflash Intelligence Analyst. Answer concisely in 2-4 sentences using ONLY facts inside <article_data>. Cite every claim with [1], [2], etc.",
        f"Question: {q}\n\n{context_block}",
        max_tokens=320,
    )
    if not ans:
        ans = " ".join(f"{a.title} [{i}]." for i, a in enumerate(top_arts[:3], start=1))
    return {"answer": ans, "citations": cites, "provider": gw.last_provider}


@router.get("/briefings/latest")
def get_latest_briefing(db=Depends(get_db)):
    b = db.query(Briefing).order_by(Briefing.briefing_date.desc()).first()
    return {"id": b.id, "briefing_date": b.briefing_date.isoformat(), "verification_status": b.verification_status, "audio_path": b.audio_path, "items": b.items} if b else {"briefing_date": None, "items": []}


@router.post("/email/test")
def send_test_email(_user: str = Depends(require_auth), db=Depends(get_db)):
    b = db.query(Briefing).order_by(Briefing.briefing_date.desc()).first()
    p = db.query(Profile).first()
    if not b or not b.items:
        raise HTTPException(400, "No briefing generated yet. Run the agent first.")
    if not p or not p.email:
        raise HTTPException(400, "No email address in Domain Profile.")
    pdf_path = export_briefing_pdf(b.briefing_date.isoformat(), b.items)
    html_msg = build_briefing_html(b.id, b.briefing_date.isoformat(), b.items, p.email, b.verification_status, b.audio_path)
    sent, info = send_email(p.email, f"Newsflash Daily Briefing - {b.briefing_date.isoformat()}", html_msg, attachment_path=pdf_path)
    if not sent:
        raise HTTPException(400, info)
    return {"status": "sent", "detail": info, "to": p.email}


@router.post("/feedback")
def submit_feedback(payload: FeedbackIn, _user: str = Depends(require_auth), db=Depends(get_db)):
    if payload.rating not in (1, -1):
        raise HTTPException(400, "Rating must be 1 or -1")
    b = db.get(Briefing, payload.briefing_id)
    snap = next((it.get("breakdown", {}) for it in (b.items if b else []) if it["id"] == payload.item_id), {})
    db.add(Feedback(briefing_id=payload.briefing_id, briefing_item_id=payload.item_id, rating=payload.rating, features_snapshot=snap))
    db.commit()
    return {"status": "recorded"}


@router.get("/feedback/email", response_class=HTMLResponse)
def feedback_from_email(token: str = Query(...), db=Depends(get_db)):
    data = verify_action_token(token)
    if data.get("action") != "feedback":
        raise HTTPException(400, "Invalid action")
    b = db.get(Briefing, data["briefing_id"])
    snap = next((it.get("breakdown", {}) for it in (b.items if b else []) if it["id"] == data["item_id"]), {})
    db.add(Feedback(briefing_id=data["briefing_id"], briefing_item_id=data["item_id"], rating=data["rating"], features_snapshot=snap))
    db.commit()
    return "<h3>Thank you! Your feedback has been recorded for weekly ranking optimization.</h3>"


@router.get("/unsubscribe", response_class=HTMLResponse)
def unsubscribe_email(token: str = Query(...), db=Depends(get_db)):
    data = verify_action_token(token)
    if data.get("action") != "unsubscribe":
        raise HTTPException(400, "Invalid token")
    p = db.query(Profile).filter(Profile.email == data["email"]).first()
    if p:
        p.subscribed = False
        db.commit()
    return "<h3>You have been unsubscribed from Newsflash daily emails.</h3>"


@router.post("/runs/trigger")
def trigger_agent_run(bg: BackgroundTasks, _user: str = Depends(require_auth)):
    s = get_settings()
    if s.github_token and s.github_repo:
        r = httpx.post(
            f"https://api.github.com/repos/{s.github_repo}/actions/workflows/daily_agent.yml/dispatches",
            headers={"Authorization": f"Bearer {s.github_token}", "Accept": "application/vnd.github+json"},
            json={"ref": "main"},
            timeout=10.0,
        )
        if r.status_code in (200, 201, 204):
            return {"status": "dispatched_github_actions"}
    from app.agent.graph import execute_daily_run
    bg.add_task(execute_daily_run)
    return {"status": "scheduled_local"}


@router.get("/briefings/{b_date}/pdf")
def download_pdf(b_date: date, _user: str = Depends(require_auth), db=Depends(get_db)):
    b = db.query(Briefing).filter(Briefing.briefing_date == b_date).first()
    if not b:
        raise HTTPException(404, "Briefing not found")
    path = export_briefing_pdf(b_date.isoformat(), b.items)
    if not os.path.exists(path):
        raise HTTPException(500, "PDF error")
    return FileResponse(path, media_type="application/pdf", filename=f"newsflash_{b_date}.pdf")


@router.get("/runs")
def list_runs(_user: str = Depends(require_auth), db=Depends(get_db)):
    return [{"id": r.id, "date": r.run_date.isoformat(), "status": r.status, "llm_calls": r.llm_calls, "provider": r.llm_provider_used, "errors": r.errors} for r in db.query(Run).order_by(Run.id.desc()).limit(20).all()]


@router.get("/sources")
def list_sources(_user: str = Depends(require_auth), db=Depends(get_db)):
    return [{"id": s.id, "name": s.name, "type": s.type, "enabled": s.enabled, "credibility": s.credibility} for s in db.query(Source).all()]


@router.get("/clusters/today")
def today_clusters(_user: str = Depends(require_auth), db=Depends(get_db)):
    return [{"id": c.id, "label": c.label, "importance": c.importance, "relevance": c.relevance, "breakdown": c.score_breakdown} for c in db.query(Cluster).order_by(Cluster.importance.desc()).limit(25).all()]
