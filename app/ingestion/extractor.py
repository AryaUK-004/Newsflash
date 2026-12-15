import re
from typing import Optional, Tuple
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser
from bs4 import BeautifulSoup
import httpx
import trafilatura
from youtube_transcript_api import YouTubeTranscriptApi

_ROBOTS_CACHE: dict[str, RobotFileParser | None] = {}
USER_AGENT = "NewsflashAcademicBot/1.0"
_PROMO_LINE_RE = re.compile(
    r"(?i)(check out|sign up|sponsored by|subscribe|patreon|discord\.gg|follow us|https?://\S+|click here|use code|promo code)"
)


def clean_news_text(raw: str) -> str:
    if not raw:
        return ""
    plain = BeautifulSoup(raw, "html.parser").get_text(" ")
    plain = re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf]", " ", plain)
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", plain) if s.strip()]
    kept = [s for s in sents if not _PROMO_LINE_RE.search(s) and len(s) > 15]
    text = " ".join(kept) if kept else re.sub(r"https?://\S+", "", plain)
    return re.sub(r"\s+", " ", text).strip()


def _extract_youtube_id(url: str) -> Optional[str]:
    m = re.search(r"(?:v=|youtu\.be/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else None


def is_allowed_by_robots(url: str) -> bool:
    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    if base not in _ROBOTS_CACHE:
        rp = RobotFileParser()
        try:
            resp = httpx.get(f"{base}/robots.txt", timeout=5.0, headers={"User-Agent": USER_AGENT})
            if resp.status_code == 200:
                rp.parse(resp.text.splitlines())
                _ROBOTS_CACHE[base] = rp
            else:
                _ROBOTS_CACHE[base] = None
        except Exception:
            _ROBOTS_CACHE[base] = None
    cached = _ROBOTS_CACHE[base]
    return True if cached is None else cached.can_fetch(USER_AGENT, url)


def extract_full_content(url: str, fallback_summary: str, media_type: str = "article", existing_img: Optional[str] = None) -> Tuple[str, Optional[str]]:
    clean_fallback = clean_news_text(fallback_summary)
    if media_type == "video":
        vid = _extract_youtube_id(url)
        if vid:
            try:
                # youtube-transcript-api >= 1.2.0 API
                fetched = YouTubeTranscriptApi().fetch(vid, languages=["en"])
                raw_segs = fetched.to_raw_data() if hasattr(fetched, "to_raw_data") else fetched
                transcript_text = " ".join(seg["text"] if isinstance(seg, dict) else seg.text for seg in raw_segs)
                transcript_text = re.sub(r"\s+", " ", transcript_text).strip()[:6000]
                thumb = existing_img or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
                if len(transcript_text) > 80:
                    return transcript_text, thumb
            except Exception:
                pass
        return clean_fallback, existing_img

    if not is_allowed_by_robots(url):
        return clean_fallback, existing_img
    try:
        resp = httpx.get(url, timeout=10.0, follow_redirects=True, headers={"User-Agent": USER_AGENT})
        if resp.status_code != 200:
            return clean_fallback, existing_img
        extracted = trafilatura.extract(resp.text, include_comments=False, include_tables=False)
        img_url = existing_img
        if not img_url:
            og = BeautifulSoup(resp.text, "html.parser").find("meta", property="og:image")
            if og and og.get("content"):
                img_url = og["content"]
        text = clean_news_text(extracted or "")
        return (text[:8000], img_url) if len(text) >= 120 else (clean_fallback, img_url)
    except Exception:
        return clean_fallback, existing_img
