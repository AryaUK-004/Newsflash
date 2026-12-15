import asyncio
import calendar
from datetime import datetime, timezone
import json
import os
from typing import Dict, List
from zoneinfo import ZoneInfo
import feedparser
import httpx
from app.config import get_settings

IST = ZoneInfo("Asia/Kolkata")

PULSE_FEEDS = {
    "global": [
        {"category": "World", "source": "BBC World", "url": "https://feeds.bbci.co.uk/news/world/rss.xml"},
        {"category": "Business", "source": "BBC Business", "url": "https://feeds.bbci.co.uk/news/business/rss.xml"},
        {"category": "Sports", "source": "BBC Sport", "url": "https://feeds.bbci.co.uk/sport/rss.xml"},
        {"category": "Science", "source": "NASA", "url": "https://www.nasa.gov/rss/dyn/breaking_news.rss"},
    ],
    "india": [
        {"category": "National", "source": "The Hindu", "url": "https://www.thehindu.com/news/national/feeder/default.rss"},
        {"category": "Policy", "source": "PIB India", "url": "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3"},
        {"category": "Strategic", "source": "Vantage / Global", "url": "https://news.google.com/rss/search?q=Firstpost+Vantage+OR+Palki+Sharma&hl=en-IN&gl=IN&ceid=IN:en"},
        {"category": "Business", "source": "The Hindu Biz", "url": "https://www.thehindu.com/business/feeder/default.rss"},
        {"category": "Sports", "source": "India Sports", "url": "https://news.google.com/rss/headlines/section/topic/SPORTS?hl=en-IN&gl=IN&ceid=IN:en"},
    ],
}


def _fmt_ist(dt_utc: datetime) -> tuple[str, str]:
    dt_ist = dt_utc.replace(tzinfo=timezone.utc).astimezone(IST)
    mins = max(0, int((datetime.utcnow() - dt_utc).total_seconds() // 60))
    age = f"{mins}m ago" if mins < 60 else (f"{mins // 60}h ago" if mins < 1440 else f"{mins // 1440}d ago")
    return dt_ist.strftime("%d %b, %I:%M %p IST"), age


async def _fetch_feed(client: httpx.AsyncClient, cfg: Dict) -> List[Dict]:
    try:
        r = await client.get(cfg["url"], timeout=8.0, follow_redirects=True)
        parsed = feedparser.parse(r.text)
        out = []
        for e in parsed.entries[:6]:
            t = e.get("published_parsed") or e.get("updated_parsed")
            dt_utc = datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc).replace(tzinfo=None) if t else datetime.utcnow()
            ts_str, age = _fmt_ist(dt_utc)
            out.append({
                "title": e.get("title", "").split(" - ")[0].strip(),
                "url": e.get("link", ""),
                "source": cfg["source"],
                "category": cfg["category"],
                "time_ist": ts_str,
                "age": age,
                "ts_sort": dt_utc.timestamp(),
            })
        return out
    except Exception:
        return []


async def refresh_pulse_async() -> Dict[str, List[Dict]]:
    async with httpx.AsyncClient(headers={"User-Agent": "NewsflashAcademicBot/1.0"}) as client:
        g_res = await asyncio.gather(*(_fetch_feed(client, c) for c in PULSE_FEEDS["global"]))
        i_res = await asyncio.gather(*(_fetch_feed(client, c) for c in PULSE_FEEDS["india"]))

    def _dedup_sort(groups):
        seen, merged = set(), []
        for lst in groups:
            for item in lst:
                k = item["title"][:45].lower()
                if item["title"] and k not in seen:
                    seen.add(k)
                    merged.append(item)
        merged.sort(key=lambda x: x["ts_sort"], reverse=True)
        return merged[:9]

    data = {"global": _dedup_sort(g_res), "india": _dedup_sort(i_res), "updated_ist": datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")}
    pulse_file = os.path.join(get_settings().data_dir, "pulse_latest.json")
    os.makedirs(os.path.dirname(pulse_file), exist_ok=True)
    with open(pulse_file, "w", encoding="utf-8") as f:
        json.dump(data, f)
    return data


def load_or_refresh_pulse(force: bool = False) -> Dict[str, List[Dict]]:
    pulse_file = os.path.join(get_settings().data_dir, "pulse_latest.json")
    if not force and os.path.exists(pulse_file):
        try:
            with open(pulse_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    try:
        return asyncio.run(refresh_pulse_async())
    except Exception:
        return {"global": [], "india": [], "updated_ist": ""}
