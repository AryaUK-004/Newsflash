import asyncio
import json
import os
import re
from typing import Dict, List, Tuple
import edge_tts
from app.config import get_settings

settings = get_settings()

VOICE_ANCHOR = "en-US-AndrewNeural"
VOICE_ANALYST = "en-US-AvaNeural"


def build_two_host_script(briefing_date: str, items: List[dict], gateway=None) -> List[Dict]:
    """Generates a story-indexed 2-host dialogue (Andrew + Ava) so audio, captions & visuals stay locked."""
    clean_items = []
    for idx, it in enumerate(items[:5], start=1):
        clean_sum = re.sub(r"\[\d+\]|\[unverified(?:-citation)?\]|\[FORECAST\]|\[RUMOUR\]|\[OPINION\]", "", it["summary"]).strip()
        clean_items.append(f"[{idx}] {it['label']}: {clean_sum} (Contradictions: {len(it.get('contradictions', []))})")

    if gateway is not None:
        try:
            prompt = (
                f"Create a crisp 10-line morning podcast dialogue between ANDREW (Anchor) and AVA (Fact-Checker) for {briefing_date}. "
                f"Cover all {len(clean_items)} stories in order, mention any contradiction, and keep total length under 230 words.\n"
                f"Prefix EVERY line with its story number [1]..[{len(clean_items)}] and speaker, e.g.:\n"
                f"[1] ANDREW: ...\n[1] AVA: ...\n[2] ANDREW: ...\n\n" + "\n".join(clean_items)
            )
            raw = gateway.complete("You write crisp 2-host news briefing scripts.", prompt, max_tokens=550)
            if raw:
                turns = []
                last_idx = 0
                for line in raw.splitlines():
                    m = re.match(r"^(?:\[(\d+)\]\s*)?(ANDREW|AVA)\s*:\s*(.+)$", line.strip(), re.I)
                    if m:
                        s_idx = int(m.group(1)) - 1 if m.group(1) else last_idx
                        s_idx = max(0, min(len(items) - 1, s_idx))
                        last_idx = s_idx
                        spk = "Andrew" if m.group(2).upper() == "ANDREW" else "Ava"
                        turns.append({
                            "story_index": s_idx,
                            "speaker": spk,
                            "voice": VOICE_ANCHOR if spk == "Andrew" else VOICE_ANALYST,
                            "text": m.group(3).strip(),
                        })
                if len(turns) >= 4:
                    return turns
        except Exception:
            pass

    turns: List[Dict] = [
        {"story_index": 0, "speaker": "Andrew", "voice": VOICE_ANCHOR, "text": f"Good morning. Welcome to Newsflash for {briefing_date}."}
    ]
    for idx, it in enumerate(items[:5]):
        clean_sum = re.sub(r"\[\d+\]|\[unverified(?:-citation)?\]|\[FORECAST\]|\[RUMOUR\]|\[OPINION\]", "", it["summary"]).strip()
        speaker = "Andrew" if idx % 2 == 0 else "Ava"
        voice = VOICE_ANCHOR if speaker == "Andrew" else VOICE_ANALYST
        turns.append({"story_index": idx, "speaker": speaker, "voice": voice, "text": f"Story {idx + 1}: {it['label']}. {clean_sum}"})
        if it.get("contradictions"):
            turns.append({"story_index": idx, "speaker": "Ava", "voice": VOICE_ANALYST, "text": "Note: our NLI checker flagged conflicting claims between outlets on this story."})
    turns.append({"story_index": max(0, len(items[:5]) - 1), "speaker": "Andrew", "voice": VOICE_ANCHOR, "text": "That wraps today's Newsflash briefing."})
    return turns


async def _render_two_host_mp3_timed(turns: List[Dict], out_path: str) -> List[Dict]:
    byte_sizes: List[int] = []
    with open(out_path, "wb") as f:
        for turn in turns:
            buf = bytearray()
            comm = edge_tts.Communicate(turn["text"], voice=turn["voice"])
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    buf.extend(chunk["data"])
            f.write(buf)
            byte_sizes.append(len(buf))

    total_bytes = max(1, sum(byte_sizes))
    cum = 0
    timed_turns: List[Dict] = []
    for turn, bsize in zip(turns, byte_sizes):
        start_pct = cum / total_bytes
        cum += bsize
        end_pct = cum / total_bytes
        timed_turns.append({
            "story_index": turn["story_index"],
            "speaker": turn["speaker"],
            "text": turn["text"],
            "start_pct": round(start_pct, 5),
            "end_pct": round(end_pct, 5),
        })
    return timed_turns


def generate_audio_briefing(briefing_date: str, items: List[dict], gateway=None) -> Tuple[str | None, List[Dict]]:
    if not settings.enable_multimodal_audio or not items:
        return None, []
    audio_dir = os.path.join(settings.data_dir, "audio")
    os.makedirs(audio_dir, exist_ok=True)
    out_path = os.path.join(audio_dir, f"briefing_{briefing_date}.mp3")
    script_path = os.path.join(audio_dir, f"script_{briefing_date}.json")

    turns = build_two_host_script(briefing_date, items, gateway=gateway)
    try:
        timed_turns = asyncio.run(_render_two_host_mp3_timed(turns, out_path))
        with open(script_path, "w", encoding="utf-8") as f:
            json.dump(timed_turns, f)
        return f"/media/audio/briefing_{briefing_date}.mp3", timed_turns
    except Exception:
        return None, []
