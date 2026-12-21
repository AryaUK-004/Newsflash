from datetime import date, timezone
import json
import os
import re
from typing import List
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
import httpx
from app.config import get_settings
from app.db.models import Briefing, Cluster, Profile, Run, Source
from app.db.session import SessionLocal
from app.delivery.emailer import build_briefing_html
from app.ingestion.pulse import load_or_refresh_pulse
from app.ingestion.sources import CATEGORY_CATALOG
from app.multimodal.audio_briefing import generate_audio_briefing
from app.security import constant_time_compare, create_session_token, require_auth

router = APIRouter(tags=["Web UI"])
templates = Jinja2Templates(directory="app/templates")
settings = get_settings()
IST = ZoneInfo("Asia/Kolkata")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _resolve_youtube_rss(url: str) -> tuple[str, str]:
    clean = url.strip()
    if "feeds/videos.xml" in clean:
        return "youtube_rss", clean
    if "youtube.com/" in clean or "youtu.be/" in clean:
        m = re.search(r"/channel/(UC[A-Za-z0-9_-]{20,})", clean)
        if m:
            return "youtube_rss", f"https://www.youtube.com/feeds/videos.xml?channel_id={m.group(1)}"
        try:
            r = httpx.get(clean, timeout=8.0, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0"})
            m2 = re.search(r'"channelId"\s*:\s*"(UC[A-Za-z0-9_-]{20,})"', r.text) or re.search(r'itemprop="channelId"\s+content="(UC[A-Za-z0-9_-]{20,})"', r.text)
            if m2:
                return "youtube_rss", f"https://www.youtube.com/feeds/videos.xml?channel_id={m2.group(1)}"
        except Exception:
            pass
    return "rss", clean


@router.get("/media/audio/{filename}")
def serve_audio(filename: str, db=Depends(get_db)):
    if not re.fullmatch(r"briefing_\d{4}-\d{2}-\d{2}\.mp3", filename):
        raise HTTPException(404, "Audio not found")
    path = os.path.join(settings.data_dir, "audio", filename)
    if not os.path.exists(path):
        b_date_str = filename.removeprefix("briefing_").removesuffix(".mp3")
        b = db.query(Briefing).filter(Briefing.briefing_date == date.fromisoformat(b_date_str)).first()
        if not b or not b.items:
            raise HTTPException(404, "Briefing audio not available")
        generate_audio_briefing(b_date_str, b.items)
    if not os.path.exists(path):
        raise HTTPException(404, "Audio generation unavailable")
    return FileResponse(path, media_type="audio/mpeg", filename=filename)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request=request, name="login.html", context={"error": None})


@router.post("/login")
def login_submit(request: Request, username: str = Form(...), password: str = Form(...)):
    if constant_time_compare(username, settings.admin_username) and constant_time_compare(password, settings.admin_password):
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie("nf_session", create_session_token(username), httponly=True, samesite="lax")
        return resp
    return templates.TemplateResponse(request=request, name="login.html", context={"error": "Invalid credentials"}, status_code=401)


@router.get("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie("nf_session")
    return resp


@router.get("/", response_class=HTMLResponse)
def todays_briefing(request: Request, refresh_pulse: int = 0, _user: str = Depends(require_auth), db=Depends(get_db)):
    b = db.query(Briefing).order_by(Briefing.briefing_date.desc()).first()
    pulse = load_or_refresh_pulse(force=bool(refresh_pulse))
    generated_ist, podcast_script = "", []
    if b:
        if b.created_at:
            generated_ist = b.created_at.replace(tzinfo=timezone.utc).astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")
        sp = os.path.join(settings.data_dir, "audio", f"script_{b.briefing_date.isoformat()}.json")
        if b.items and not os.path.exists(sp):
            generate_audio_briefing(b.briefing_date.isoformat(), b.items)
        if os.path.exists(sp):
            try:
                podcast_script = json.load(open(sp, "r", encoding="utf-8"))
            except Exception:
                pass
    return templates.TemplateResponse(
        request=request,
        name="briefing.html",
        context={"briefing": b, "pulse": pulse, "generated_ist": generated_ist, "podcast_script": podcast_script},
    )


@router.get("/email/preview", response_class=HTMLResponse)
def email_preview(_user: str = Depends(require_auth), db=Depends(get_db)):
    b = db.query(Briefing).order_by(Briefing.briefing_date.desc()).first()
    p = db.query(Profile).first()
    if not b or not b.items:
        return HTMLResponse("<h3>No briefing generated yet. Run the agent first.</h3>")
    return HTMLResponse(build_briefing_html(b.id, b.briefing_date.isoformat(), b.items, p.email if p else "student@example.com", b.verification_status, b.audio_path))


@router.get("/item/{briefing_id}/{item_id}", response_class=HTMLResponse)
def item_detail(request: Request, briefing_id: int, item_id: str, _user: str = Depends(require_auth), db=Depends(get_db)):
    b = db.get(Briefing, briefing_id)
    item = next((i for i in (b.items if b else []) if i["id"] == item_id), None)
    return templates.TemplateResponse(request=request, name="item_detail.html", context={"briefing": b, "item": item})


@router.get("/profile", response_class=HTMLResponse)
def profile_page(request: Request, _user: str = Depends(require_auth), db=Depends(get_db)):
    p = db.query(Profile).first()
    return templates.TemplateResponse(request=request, name="profile.html", context={"profile": p, "catalog": CATEGORY_CATALOG, "saved": False})


@router.post("/profile", response_class=HTMLResponse)
def profile_save(
    request: Request,
    email: str = Form(...),
    keywords: str = Form(""),
    entities: str = Form(""),
    muted_keywords: str = Form(""),
    categories: List[str] = Form([]),
    category_diverse_mode: bool = Form(False),
    description: str = Form(""),
    delivery_time: str = Form("07:00"),
    _user: str = Depends(require_auth),
    db=Depends(get_db),
):
    p = db.query(Profile).first()
    if p:
        p.email = email.strip()
        p.keywords = [k.strip() for k in keywords.split(",") if k.strip()]
        p.entities = [e.strip() for e in entities.split(",") if e.strip()]
        p.muted_keywords = [m.strip() for m in muted_keywords.split(",") if m.strip()]
        p.categories = categories or ["ai_tech"]
        p.category_diverse_mode = bool(category_diverse_mode)
        p.description = description.strip()
        p.delivery_time = delivery_time.strip()
        db.commit()
    return templates.TemplateResponse(request=request, name="profile.html", context={"profile": p, "catalog": CATEGORY_CATALOG, "saved": True})


@router.post("/profile/delete")
def profile_delete(_user: str = Depends(require_auth), db=Depends(get_db)):
    db.query(Profile).delete()
    db.commit()
    return RedirectResponse("/logout", status_code=303)


@router.get("/sources", response_class=HTMLResponse)
def sources_page(request: Request, _user: str = Depends(require_auth), db=Depends(get_db)):
    sources = db.query(Source).order_by(Source.category, Source.id).all()
    return templates.TemplateResponse(request=request, name="sources.html", context={"sources": sources, "catalog": CATEGORY_CATALOG})


@router.post("/sources/add")
def source_add(name: str = Form(...), url: str = Form(...), category: str = Form("general"), credibility: float = Form(0.75), _user: str = Depends(require_auth), db=Depends(get_db)):
    stype, resolved_url = _resolve_youtube_rss(url)
    db.add(Source(name=name.strip(), type=stype, category=category, url=resolved_url, credibility=credibility, enabled=True))
    db.commit()
    return RedirectResponse("/sources", status_code=303)


@router.post("/sources/{source_id}/toggle")
def source_toggle(source_id: int, _user: str = Depends(require_auth), db=Depends(get_db)):
    s = db.get(Source, source_id)
    if s:
        s.enabled = not s.enabled
        db.commit()
    return RedirectResponse("/sources", status_code=303)


@router.get("/archive", response_class=HTMLResponse)
def archive_page(request: Request, q_date: str = "", _user: str = Depends(require_auth), db=Depends(get_db)):
    query = db.query(Briefing).order_by(Briefing.briefing_date.desc())
    if q_date:
        try:
            query = query.filter(Briefing.briefing_date == date.fromisoformat(q_date))
        except ValueError:
            pass
    return templates.TemplateResponse(request=request, name="archive.html", context={"briefings": query.limit(30).all(), "q_date": q_date})


@router.get("/runs", response_class=HTMLResponse)
def runs_page(request: Request, _user: str = Depends(require_auth), db=Depends(get_db)):
    runs = db.query(Run).order_by(Run.id.desc()).limit(20).all()
    return templates.TemplateResponse(request=request, name="runs.html", context={"runs": runs})


@router.get("/explorer", response_class=HTMLResponse)
def explorer_page(request: Request, _user: str = Depends(require_auth), db=Depends(get_db)):
    clusters = db.query(Cluster).order_by(Cluster.importance.desc()).limit(30).all()
    return templates.TemplateResponse(request=request, name="explorer.html", context={"clusters": clusters})
