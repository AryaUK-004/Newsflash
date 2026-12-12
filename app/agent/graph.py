import asyncio
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo
import feedparser
import httpx
from langgraph.graph import END, StateGraph
import numpy as np
from app.agent.state import AgentState
from app.config import get_settings
from app.db.models import Article, Briefing, Cluster, Profile, Run, Source
from app.db.session import SessionLocal, init_db, purge_expired_article_text
from app.delivery.emailer import build_briefing_html, send_email, send_telegram_briefing
from app.ingestion.extractor import clean_news_text, extract_full_content
from app.ingestion.fetcher import _parse_rss_dt, fetch_source_items
from app.ingestion.pulse import refresh_pulse_async
from app.ingestion.sources import CATEGORY_CATALOG
from app.llm.gateway import LLMGateway
from app.llm.synthesizer import generate_cluster_label, synthesize_verified_briefing_item
from app.llm.verifier import detect_contradictions
from app.multimodal.audio_briefing import generate_audio_briefing
from app.multimodal.exporter import export_briefing_pdf, export_static_html
from app.nlp.clustering import cluster_articles
from app.nlp.dedup import analyze_source_independence, is_near_duplicate, normalize_url_hash
from app.nlp.embeddings import compute_embeddings, extract_entities
from app.nlp.temporal import extract_publication_and_event_dates
from app.ranking.feedback_trainer import refit_ranking_weights
from app.ranking.scorer import find_story_continuation, score_cluster

settings = get_settings()
IST = ZoneInfo("Asia/Kolkata")


def _diversify_by_source(articles: List[Dict], limit: int = 5) -> List[Dict]:
    seen_sources = set()
    primary, secondary = [], []
    for a in articles:
        sname = a.get("source_name", "Unknown")
        if sname not in seen_sources:
            seen_sources.add(sname)
            primary.append(a)
        else:
            secondary.append(a)
    return (primary + secondary)[:limit]


def _human_age(dt: datetime) -> str:
    mins = max(0, int((datetime.utcnow() - dt).total_seconds() // 60))
    if mins < 60:
        return f"{mins}m ago"
    hrs = mins // 60
    if hrs < 24:
        return f"{hrs}h ago"
    return f"{hrs // 24}d ago"


def _fmt_ist(dt: datetime) -> str:
    return dt.replace(tzinfo=timezone.utc).astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


def _extract_worker(task: Dict) -> Dict:
    text, img = extract_full_content(task["url"], task["summary"], task["media_type"], task.get("image_url"))
    clean_sum = clean_news_text(task["summary"])
    return {**task, "text": text, "summary": clean_sum, "image_url": img}


def _infer_cluster_category(members: List[Article]) -> str:
    text_blob = " ".join(f"{m.title} {m.summary}" for m in members).lower()
    src_cats = [m.source.category for m in members if m.source and m.source.category in CATEGORY_CATALOG]
    best_cat, best_pts = (Counter(src_cats).most_common(1)[0][0] if src_cats else "ai_tech"), 0
    for cid, meta in CATEGORY_CATALOG.items():
        pts = sum(2 for kw in meta["keywords"] if kw in text_blob) + sum(1 for sc in src_cats if sc == cid)
        if pts > best_pts:
            best_pts, best_cat = pts, cid
    return best_cat


def _select_top_five(candidates: List[Dict], selected_cats: List[str], diverse_mode: bool) -> List[Dict]:
    if not candidates:
        return []
    candidates.sort(key=lambda x: x["score"]["importance"], reverse=True)
    if not diverse_mode or not selected_cats:
        return candidates[:5]

    chosen: List[Dict] = []
    used_ids = set()
    # First pass: pick #1 highest-scoring story from each checked category
    for cat in selected_cats:
        if len(chosen) >= 5:
            break
        match = next((c for c in candidates if c["category"] == cat and id(c) not in used_ids), None)
        if match:
            chosen.append(match)
            used_ids.add(id(match))
    # Second pass: fill remaining slots (if < 5 categories selected or a category had 0 news) from selected categories, then overall
    for c in candidates:
        if len(chosen) >= 5:
            break
        if id(c) not in used_ids and c["category"] in selected_cats:
            chosen.append(c)
            used_ids.add(id(c))
    for c in candidates:
        if len(chosen) >= 5:
            break
        if id(c) not in used_ids:
            chosen.append(c)
            used_ids.add(id(c))
    return chosen


def build_agent_graph(gateway: LLMGateway):
    def observe_node(state: AgentState) -> AgentState:
        print("[1/6] Observing sources, IST date & retention...")
        db = SessionLocal()
        try:
            today = state["run_date"]
            existing = db.query(Briefing).filter(Briefing.briefing_date == today).first()
            sources = db.query(Source).filter(Source.enabled.is_(True)).all()
            healthy, notes = [], list(state["plan_notes"])
            for s in sources:
                if s.consecutive_empty_days >= 7:
                    s.enabled = False
                    notes.append(f"Auto-disabled stale source: {s.name}")
                else:
                    healthy.append({"id": s.id, "name": s.name, "type": s.type, "category": s.category, "url": s.url, "credibility": s.credibility})
            run = Run(run_date=today, status="running", plan_notes=notes)
            db.add(run)
            db.commit()
            db.refresh(run)
            purged = purge_expired_article_text(db)
            if purged:
                notes.append(f"Purged text from {purged} articles >30d")
            if today.weekday() == 6:
                new_w = refit_ranking_weights(db)
                if new_w:
                    notes.append(f"Re-fitted weights: {new_w}")
            return {**state, "run_id": run.id, "already_sent_today": bool(existing and existing.email_sent), "healthy_sources": healthy, "plan_notes": notes}
        finally:
            db.close()

    def plan_node(state: AgentState) -> AgentState:
        notes = list(state["plan_notes"])
        notes.append(f"Planned {len(state['healthy_sources'])} multi-category sources + Global/India Pulse within {gateway.max_calls} LLM calls.")
        return {**state, "plan_notes": notes}

    def act_node(state: AgentState) -> AgentState:
        db = SessionLocal()
        errors, ok_cnt, fail_cnt, ingested_ids = list(state["errors"]), 0, 0, []
        try:
            cutoff = datetime.utcnow() - timedelta(days=3)
            recent_vecs = [a.embedding_json for a in db.query(Article).filter(Article.published_at >= cutoff, Article.embedding_json.is_not(None)).all()]
            existing_mat = np.array(recent_vecs, dtype=np.float32) if recent_vecs else np.empty((0, 384), dtype=np.float32)

            print(f"[2/6] Fetching {len(state['healthy_sources'])} multi-category feeds + Global/India Pulse...")
            async def _fetch_all():
                feeds = asyncio.gather(*(fetch_source_items(s) for s in state["healthy_sources"]), return_exceptions=True)
                pulse = refresh_pulse_async()
                return await asyncio.gather(feeds, pulse, return_exceptions=True)

            results, _pulse = asyncio.run(_fetch_all())
            pending_extract = []
            for src, res in zip(state["healthy_sources"], results):
                src_row = db.get(Source, src["id"])
                if isinstance(res, Exception):
                    fail_cnt += 1
                    errors.append(f"{src['name']}: {res}")
                    continue
                ok_cnt += 1
                if not res:
                    if src_row:
                        src_row.consecutive_empty_days += 1
                    continue
                if src_row:
                    src_row.consecutive_empty_days = 0
                    src_row.last_item_at = datetime.utcnow()
                for item in res[:7]:
                    uhash = normalize_url_hash(item["url"])
                    if db.query(Article.id).filter(Article.url_hash == uhash).first():
                        continue
                    pending_extract.append({"source_id": src["id"], "title": item["title"], "url": item["url"], "url_hash": uhash, "summary": item["summary"], "media_type": item["media_type"], "image_url": item.get("image_url"), "published_at": item["published_at"]})

            print(f"[2/6] Extracting content for {len(pending_extract)} new articles (12 parallel workers)...")
            new_records = []
            if pending_extract:
                with ThreadPoolExecutor(max_workers=12) as pool_exec:
                    for rec in pool_exec.map(_extract_worker, pending_extract):
                        if len(rec["text"].strip()) >= 30 or len(rec["summary"]) >= 25:
                            new_records.append(rec)

            if new_records:
                print(f"[3/6] Computing embeddings & NER for {len(new_records)} articles...")
                vecs = compute_embeddings([f"{r['title']}. {r['text'][:600]}" for r in new_records])
                for r, vec in zip(new_records, vecs):
                    if is_near_duplicate(vec, existing_mat, settings.dedup_cosine_threshold):
                        continue
                    art = Article(source_id=r["source_id"], title=r["title"], url=r["url"], url_hash=r["url_hash"], published_at=r["published_at"], summary=r["summary"], text=r["text"], embedding_json=vec.tolist(), entities=extract_entities(f"{r['title']}. {r['text'][:1000]}"), media_type=r["media_type"], image_url=r["image_url"])
                    if hasattr(Article, "embedding"):
                        art.embedding = vec.tolist()
                    db.add(art)
                    db.flush()
                    ingested_ids.append(art.id)
                    existing_mat = np.vstack([existing_mat, vec]) if existing_mat.size else vec.reshape(1, -1)
            db.commit()

            pool = db.query(Article).filter(Article.published_at >= datetime.utcnow() - timedelta(hours=24), Article.embedding_json.is_not(None)).all()
            if len(pool) < 12:
                pool = db.query(Article).filter(Article.published_at >= datetime.utcnow() - timedelta(hours=36), Article.embedding_json.is_not(None)).all()
            if not pool:
                return {**state, "sources_ok": ok_cnt, "sources_failed": fail_cnt, "errors": errors, "status": "no_news"}

            print(f"[3/6] Clustering & ranking {len(pool)} fresh articles...")
            embs = np.array([a.embedding_json for a in pool], dtype=np.float32)
            event_dates = [extract_publication_and_event_dates(f"{a.title}. {a.summary}", a.published_at)[1] for a in pool]
            grouped = cluster_articles([f"{a.title}. {a.summary}" for a in pool], embs, [a.entities or [] for a in pool], event_dates)

            profile = db.query(Profile).first()
            selected_cats = list(profile.categories or []) if profile else ["ai_tech", "chips_hardware"]
            diverse_mode = bool(profile.category_diverse_mode) if profile else False
            cat_kw_boost = [kw for cid in selected_cats for kw in CATEGORY_CATALOG.get(cid, {}).get("keywords", [])[:4]]
            p_desc = profile.description if profile else "AI, technology, science"
            p_kw = list(dict.fromkeys((profile.keywords if profile else ["AI", "LLM"]) + (cat_kw_boost if diverse_mode else [])))
            p_ent = profile.entities if profile else []
            p_muted = profile.muted_keywords if profile else []
            p_weights = profile.ranking_weights if profile else {}
            profile_vec = compute_embeddings([f"{p_desc} {' '.join(p_kw)} {' '.join(p_ent)}"])[0]

            today_start = datetime.combine(state["run_date"], datetime.min.time())
            prior = [{"label": c.label, "centroid": c.centroid_json} for c in db.query(Cluster).filter(Cluster.created_at < today_start, Cluster.created_at >= today_start - timedelta(days=5)).all()]

            candidates = []
            for _, indices in grouped.items():
                members = [pool[i] for i in indices]
                m_dicts = [{"id": m.id, "title": m.title, "url": m.url, "source_name": m.source.name if m.source else "Unknown", "summary": m.summary, "text": m.text or m.summary, "image_url": m.image_url, "media_type": m.media_type, "published_at": m.published_at} for m in members]
                diversified = _diversify_by_source(m_dicts, limit=5)
                indep = analyze_source_independence(diversified)
                centroid = np.mean(embs[indices], axis=0)
                member_ev_dates = [event_dates[i] for i in indices]
                cat_id = _infer_cluster_category(members)
                sc = score_cluster(centroid, profile_vec, " ".join(f"{m.title} {m.summary}" for m in members), [e for m in members for e in (m.entities or [])], p_kw, p_ent, p_muted, [m.source.credibility for m in members if m.source], member_ev_dates, p_weights, independent_sources_count=indep["independent_count"])
                if sc["muted"] or sc["importance"] < 0.20:
                    continue
                if selected_cats and cat_id in selected_cats:
                    sc["importance"] = round(min(1.0, sc["importance"] + 0.08), 4)
                candidates.append({"members": members, "articles": indep["articles"], "centroid": centroid, "score": sc, "member_ev_dates": member_ev_dates, "indep_count": indep["independent_count"], "category": cat_id})

            top5 = _select_top_five(candidates, selected_cats, diverse_mode)
            scored = []
            for cand in top5:
                members, sc, centroid = cand["members"], cand["score"], cand["centroid"]
                label = generate_cluster_label(gateway, [m.title for m in members])
                cont = find_story_continuation(centroid, prior)
                cat_label = CATEGORY_CATALOG.get(cand["category"], {}).get("label", "General")
                sc["breakdown"]["category"] = cat_label
                c_row = Cluster(run_id=state["run_id"], label=label, article_ids=[m.id for m in members], centroid_json=centroid.tolist(), relevance=sc["relevance"], importance=sc["importance"], score_breakdown=sc["breakdown"], story_update_of=cont)
                db.add(c_row)
                db.flush()
                latest_pub = max(m.published_at for m in members)
                latest_ev = max(cand["member_ev_dates"])
                scored.append({
                    "cluster_id": c_row.id,
                    "label": label,
                    "category": cand["category"],
                    "category_label": cat_label,
                    "importance": sc["importance"],
                    "relevance": sc["relevance"],
                    "breakdown": sc["breakdown"],
                    "story_update_of": cont,
                    "independent_sources": cand["indep_count"],
                    "centroid": centroid.tolist(),
                    "latest_published_at": f"{_fmt_ist(latest_pub)} ({_human_age(latest_pub)})",
                    "event_date": latest_ev.strftime("%d %b %Y"),
                    "articles": cand["articles"],
                })
            db.commit()
            return {**state, "ingested_article_ids": ingested_ids, "clusters_ranked": scored, "sources_ok": ok_cnt, "sources_failed": fail_cnt, "errors": errors, "status": state["status"] if scored else "insufficient_evidence"}
        finally:
            db.close()

    def route_evidence_hunt(state: AgentState) -> str:
        if any(cl.get("independent_sources", 1) <= 1 for cl in state.get("clusters_ranked", [])):
            return "hunt_evidence"
        return "deliver"

    def hunt_evidence_node(state: AgentState) -> AgentState:
        print("[4/6] Autonomous Evidence Hunter: searching corroboration for single-source stories...")
        notes = list(state["plan_notes"])
        updated, hunted_count = [], 0
        for cl in state["clusters_ranked"]:
            if cl.get("independent_sources", 1) > 1 or hunted_count >= 2:
                updated.append(cl)
                continue
            hunted_count += 1
            query = quote_plus(" ".join(cl["label"].split()[:6]))
            rss_url = f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
            try:
                r = httpx.get(rss_url, timeout=8.0, follow_redirects=True, headers={"User-Agent": "NewsflashAcademicBot/1.0"})
                parsed = feedparser.parse(r.text)
                existing_urls = {a["url"] for a in cl["articles"]}
                extra_arts = []
                for entry in parsed.entries[:4]:
                    link = entry.get("link", "").strip()
                    title = entry.get("title", "").split(" - ")[0].strip()
                    source_title = entry.get("source", {}).get("title", "Corroborating Outlet") if hasattr(entry, "source") else "Corroborating Outlet"
                    if not link or link in existing_urls or not title:
                        continue
                    extra_arts.append({"id": 0, "title": title, "url": link, "source_name": source_title, "summary": clean_news_text(entry.get("summary", title)), "text": clean_news_text(entry.get("summary", title)), "image_url": None, "media_type": "article", "published_at": _parse_rss_dt(entry)})
                if extra_arts:
                    cl_vec = np.array(cl["centroid"], dtype=np.float32)
                    ex_vecs = compute_embeddings([f"{a['title']}. {a['summary']}" for a in extra_arts])
                    added = 0
                    for a, ev in zip(extra_arts, ex_vecs):
                        cos = float(np.dot(cl_vec, ev) / ((np.linalg.norm(cl_vec) * np.linalg.norm(ev)) + 1e-12))
                        if cos >= 0.50 and len(cl["articles"]) < 5:
                            cl["articles"].append(a)
                            added += 1
                    if added:
                        cl["independent_sources"] = len({a["source_name"] for a in cl["articles"]})
                        cl["breakdown"]["independent_sources"] = cl["independent_sources"]
                        notes.append(f"Evidence Hunter added {added} corroborating source(s) for '{cl['label']}'")
            except Exception as exc:
                notes.append(f"Evidence Hunter skipped '{cl['label']}': {str(exc)[:80]}")
            updated.append(cl)
        return {**state, "clusters_ranked": updated, "plan_notes": notes}

    def deliver_node(state: AgentState) -> AgentState:
        print(f"[5/6] Synthesizing, NLI-verifying & generating 2-Host Podcast for {len(state['clusters_ranked'])} stories...")
        db = SessionLocal()
        try:
            if not state["clusters_ranked"]:
                return {**state, "briefing_items": [], "audio_path": None, "status": state["status"] if state["status"] in ("no_news", "insufficient_evidence") else "insufficient_evidence"}

            items, all_cites, all_contra, statuses = [], {}, [], []
            for idx, cl in enumerate(state["clusters_ranked"], start=1):
                cites = {str(i): {"source": a["source_name"], "title": a["title"], "url": a["url"], "published_at": _fmt_ist(a["published_at"]) if a.get("published_at") else "", "age": _human_age(a["published_at"]) if a.get("published_at") else ""} for i, a in enumerate(cl["articles"][:5], start=1)}
                summary, v_status = synthesize_verified_briefing_item(gateway, cl["label"], cl["articles"], cites)
                contra = detect_contradictions(cl["articles"])
                statuses.append(v_status)
                all_contra.extend(contra)
                all_cites[f"item_{idx}"] = cites
                items.append({
                    "id": f"item_{idx}",
                    "cluster_id": cl["cluster_id"],
                    "label": cl["label"],
                    "category": cl.get("category", "general"),
                    "category_label": cl.get("category_label", "General"),
                    "story_update_of": cl.get("story_update_of"),
                    "importance": cl["importance"],
                    "relevance": cl["relevance"],
                    "breakdown": cl["breakdown"],
                    "independent_sources": cl.get("independent_sources", len(cites)),
                    "latest_published_at": cl["latest_published_at"],
                    "event_date": cl["event_date"],
                    "summary": summary,
                    "verification_status": v_status,
                    "citations": cites,
                    "contradictions": contra,
                    "images": [a["image_url"] for a in cl["articles"] if a.get("image_url")][:3],
                })

            b_date = state["run_date"]
            audio_path, _turns = generate_audio_briefing(b_date.isoformat(), items, gateway=gateway)
            export_static_html(b_date.isoformat(), items)
            pdf_path = export_briefing_pdf(b_date.isoformat(), items)
            overall = "verified" if all(s == "verified" for s in statuses) else ("extractive_fallback" if all(s == "extractive_fallback" for s in statuses) else "partially_verified")
            row = db.query(Briefing).filter(Briefing.briefing_date == b_date).first()
            if row:
                row.items, row.citations, row.contradictions, row.verification_status, row.audio_path, row.created_at = items, all_cites, all_contra, overall, audio_path, datetime.utcnow()
            else:
                row = Briefing(run_id=state["run_id"], briefing_date=b_date, items=items, citations=all_cites, contradictions=all_contra, verification_status=overall, audio_path=audio_path)
                db.add(row)
            db.commit()
            db.refresh(row)

            profile = db.query(Profile).first()
            if profile and profile.subscribed and not state["already_sent_today"] and items:
                html_msg = build_briefing_html(row.id, b_date.isoformat(), items, profile.email, overall, audio_path)
                sent, info = send_email(profile.email, f"Newsflash Daily Briefing - {b_date.isoformat()}", html_msg, attachment_path=pdf_path)
                print(f"[5/6] Email delivery to {profile.email}: {info}")
                if sent:
                    row.email_sent = True
                    db.commit()
                send_telegram_briefing(b_date.isoformat(), items)
            return {**state, "briefing_items": items, "audio_path": audio_path, "status": "success"}
        finally:
            db.close()

    def reflect_node(state: AgentState) -> AgentState:
        print(f"[6/6] Reflecting & logging run (LLM calls={gateway.calls_used}, provider={gateway.last_provider})...")
        db = SessionLocal()
        try:
            run = db.get(Run, state["run_id"])
            if run:
                run.end, run.status, run.sources_ok, run.sources_failed, run.llm_calls, run.llm_provider_used, run.errors, run.plan_notes = datetime.utcnow(), state["status"], state["sources_ok"], state["sources_failed"], gateway.calls_used, gateway.last_provider, state["errors"] + gateway.provider_errors[:5], state["plan_notes"]
                db.commit()
            return state
        finally:
            db.close()

    g = StateGraph(AgentState)
    g.add_node("observe", observe_node)
    g.add_node("plan", plan_node)
    g.add_node("act", act_node)
    g.add_node("hunt_evidence", hunt_evidence_node)
    g.add_node("deliver", deliver_node)
    g.add_node("reflect", reflect_node)
    g.set_entry_point("observe")
    g.add_edge("observe", "plan")
    g.add_edge("plan", "act")
    g.add_conditional_edges("act", route_evidence_hunt, {"hunt_evidence": "hunt_evidence", "deliver": "deliver"})
    g.add_edge("hunt_evidence", "deliver")
    g.add_edge("deliver", "reflect")
    g.add_edge("reflect", END)
    return g.compile()


def execute_daily_run() -> AgentState:
    init_db()
    today_ist = datetime.now(IST).date()
    return build_agent_graph(LLMGateway()).invoke({"run_id": 0, "run_date": today_ist, "already_sent_today": False, "healthy_sources": [], "ingested_article_ids": [], "clusters_ranked": [], "briefing_items": [], "audio_path": None, "sources_ok": 0, "sources_failed": 0, "errors": [], "plan_notes": [], "status": "running"})
