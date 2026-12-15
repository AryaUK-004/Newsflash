import asyncio
import calendar
from datetime import datetime, timezone
import hashlib
import json
import os
import time
from typing import Dict, List
import feedparser
import httpx
from app.config import get_settings

settings = get_settings()
CACHE_DIR = os.path.join(settings.data_dir, "cache")
os.makedirs(CACHE_DIR, exist_ok=True)


def _cache_path(url: str) -> str:
    return os.path.join(CACHE_DIR, f"{hashlib.sha256(url.encode()).hexdigest()[:24]}.json")


def _parse_rss_dt(entry) -> datetime:
    t = entry.get("published_parsed") or entry.get("updated_parsed")
    if t:
        try:
            return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc).replace(tzinfo=None)
        except Exception:
            pass
    return datetime.utcnow()


def _parse_iso_dt(val: str | None) -> datetime:
    if val:
        try:
            return datetime.fromisoformat(val.replace("Z", "+00:00")).astimezone(timezone.utc).replace(tzinfo=None)
        except Exception:
            pass
    return datetime.utcnow()


async def _get_with_backoff(client: httpx.AsyncClient, url: str, params: dict | None = None, min_delay: float = 0.0) -> str:
    cache_file = _cache_path(f"{url}:{params}")
    if os.path.exists(cache_file) and (time.time() - os.path.getmtime(cache_file)) < 300:
        with open(cache_file, "r", encoding="utf-8") as f:
            return json.load(f)["body"]
    if min_delay > 0:
        await asyncio.sleep(min_delay)
    for attempt in range(3):
        try:
            resp = await client.get(url, params=params, timeout=15.0, follow_redirects=True)
            resp.raise_for_status()
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump({"body": resp.text}, f)
            return resp.text
        except Exception:
            if attempt == 2:
                raise
            await asyncio.sleep(2 ** attempt)
    return ""


async def fetch_source_items(source_dict: Dict) -> List[Dict]:
    stype, url = source_dict["type"], source_dict["url"]
    items: List[Dict] = []
    async with httpx.AsyncClient(headers={"User-Agent": "NewsflashAcademicBot/1.0"}) as client:
        if stype in ("rss", "youtube_rss") or (stype == "guardian" and not settings.guardian_api_key) or (stype == "nyt" and not settings.nyt_api_key):
            parsed = feedparser.parse(await _get_with_backoff(client, url))
            for entry in parsed.entries[:40]:
                img = entry.media_thumbnail[0].get("url") if entry.get("media_thumbnail") else None
                items.append({
                    "title": entry.get("title", "").strip(),
                    "url": entry.get("link", "").strip(),
                    "summary": entry.get("summary", entry.get("description", ""))[:1000],
                    "published_at": _parse_rss_dt(entry),
                    "media_type": "video" if stype == "youtube_rss" else "article",
                    "image_url": img,
                })
        elif stype == "guardian" and settings.guardian_api_key:
            raw = await _get_with_backoff(client, "https://content.guardianapis.com/search", params={"api-key": settings.guardian_api_key, "show-fields": "trailText,thumbnail", "page-size": 25})
            for r in json.loads(raw).get("response", {}).get("results", []):
                items.append({"title": r.get("webTitle", ""), "url": r.get("webUrl", ""), "summary": r.get("fields", {}).get("trailText", ""), "published_at": _parse_iso_dt(r.get("webPublicationDate")), "media_type": "article", "image_url": r.get("fields", {}).get("thumbnail")})
        elif stype == "hn":
            ids = json.loads(await _get_with_backoff(client, url))[:20]
            story_jsons = await asyncio.gather(*(_get_with_backoff(client, f"https://hacker-news.firebaseio.com/v0/item/{sid}.json") for sid in ids), return_exceptions=True)
            for raw_s in story_jsons:
                if isinstance(raw_s, Exception) or not raw_s:
                    continue
                data = json.loads(raw_s)
                if data and data.get("url"):
                    pub = datetime.fromtimestamp(data["time"], tz=timezone.utc).replace(tzinfo=None) if data.get("time") else datetime.utcnow()
                    items.append({"title": data.get("title", ""), "url": data["url"], "summary": data.get("title", ""), "published_at": pub, "media_type": "article", "image_url": None})
        elif stype == "arxiv":
            parsed = feedparser.parse(await _get_with_backoff(client, url, min_delay=3.0))
            for entry in parsed.entries[:20]:
                items.append({"title": entry.get("title", "").replace("\n", " ").strip(), "url": entry.get("link", "").strip(), "summary": entry.get("summary", "").replace("\n", " ").strip(), "published_at": _parse_rss_dt(entry), "media_type": "paper", "image_url": None})
        elif stype == "gdelt":
            raw = await _get_with_backoff(client, url, min_delay=5.0)
            for art in json.loads(raw).get("articles", [])[:25]:
                sd = art.get("seendate", "")
                try:
                    pub = datetime.strptime(sd, "%Y%m%dT%H%M%SZ") if sd else datetime.utcnow()
                except Exception:
                    pub = datetime.utcnow()
                items.append({"title": art.get("title", ""), "url": art.get("url", ""), "summary": art.get("title", ""), "published_at": pub, "media_type": "article", "image_url": art.get("socialimage")})
    valid = [i for i in items if i["title"] and i["url"]]
    valid.sort(key=lambda x: x["published_at"], reverse=True)
    return valid
