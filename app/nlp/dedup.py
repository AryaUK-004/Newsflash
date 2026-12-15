import hashlib
import re
from typing import Dict, List, Set
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
import numpy as np

_WIRE_PATTERNS = [
    (r"\b(reuters)\b", "wire:reuters"),
    (r"\b(associated press|\(ap\)|ap news)\b", "wire:ap"),
    (r"\b(agence france-presse|\bafp\b)\b", "wire:afp"),
    (r"\b(press trust of india|\bpti\b)\b", "wire:pti"),
]


def normalize_url_hash(url: str) -> str:
    parsed = urlparse(url.strip())
    clean_qs = [(k, v) for k, v in parse_qsl(parsed.query) if not k.lower().startswith(("utm_", "fbclid", "gclid", "ref"))]
    normalized = urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), "", urlencode(clean_qs), ""))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def content_sha256(text: str) -> str:
    cleaned = re.sub(r"\W+", " ", (text or "").lower()).strip()
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()


def _shingles(text: str, k: int = 4) -> Set[str]:
    words = re.findall(r"[a-z0-9]+", (text or "").lower())
    if len(words) < k:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}


def shingle_jaccard(text_a: str, text_b: str) -> float:
    sa, sb = _shingles(text_a), _shingles(text_b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def detect_wire_signature(text: str) -> str | None:
    lower = (text or "").lower()
    for pat, label in _WIRE_PATTERNS:
        if re.search(pat, lower):
            return label
    return None


def is_near_duplicate(vec: np.ndarray, existing_matrix: np.ndarray, threshold: float = 0.92) -> bool:
    if existing_matrix.size == 0:
        return False
    norms = np.linalg.norm(existing_matrix, axis=1) * (np.linalg.norm(vec) + 1e-12)
    sims = np.dot(existing_matrix, vec) / np.maximum(norms, 1e-12)
    return bool(np.max(sims) > threshold)


def analyze_source_independence(articles: List[Dict]) -> Dict:
    """Distinguishes independent reporting from syndicated/copied wire reports."""
    groups: List[Dict] = []
    for art in articles:
        body = f"{art.get('title', '')} {art.get('text') or art.get('summary') or ''}"
        wire = detect_wire_signature(body)
        matched = False
        for g in groups:
            if wire and g["wire"] == wire:
                g["members"].append(art)
                matched = True
                break
            if shingle_jaccard(body, g["rep_body"]) >= 0.55:
                g["members"].append(art)
                matched = True
                break
        if not matched:
            groups.append({"wire": wire, "rep_body": body, "members": [art]})

    annotated = []
    for gid, g in enumerate(groups, start=1):
        for idx, m in enumerate(g["members"]):
            annotated.append({**m, "origin_group": gid, "is_independent_origin": idx == 0})

    return {
        "independent_count": len(groups),
        "total_articles": len(articles),
        "syndicated_or_copied_count": max(0, len(articles) - len(groups)),
        "articles": annotated,
    }
