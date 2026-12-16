from datetime import datetime
from typing import Dict, List, Optional
import numpy as np


def cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    val = float(np.dot(a, b) / ((np.linalg.norm(a) * np.linalg.norm(b)) + 1e-12))
    return max(0.0, min(1.0, (val + 1.0) / 2.0 if val < 0 else val))


def score_cluster(
    cluster_centroid: np.ndarray,
    profile_vec: np.ndarray,
    cluster_text: str,
    cluster_entities: List[str],
    profile_keywords: List[str],
    profile_entities: List[str],
    muted_keywords: List[str],
    source_credibilities: List[float],
    event_dates: List[datetime],
    weights: Dict[str, float],
    independent_sources_count: int | None = None,
) -> Dict:
    lower_text = cluster_text.lower()
    if any(m.lower() in lower_text for m in muted_keywords if m.strip()):
        return {"relevance": 0.0, "importance": -1.0, "muted": True, "breakdown": {}}

    emb_sim = cosine_sim(cluster_centroid, profile_vec)
    targets = [k.lower() for k in (profile_keywords + profile_entities) if k.strip()]
    kw_match = min(1.0, sum(1 for t in targets if t in lower_text or any(t in e.lower() for e in cluster_entities)) / max(1, min(len(targets), 4))) if targets else 0.5
    relevance = 0.6 * emb_sim + 0.4 * kw_match
    entity_prominence = min(1.0, len(set(cluster_entities)) / 8.0)
    avg_cred = sum(source_credibilities) / max(1, len(source_credibilities))

    now = datetime.utcnow()
    mean_age = sum(max(0.0, (now - dt).total_seconds() / 3600.0) for dt in event_dates) / max(1, len(event_dates))
    indep_cnt = independent_sources_count if independent_sources_count is not None else len(source_credibilities)
    recency_coverage = 0.6 * max(0.0, 1.0 - (mean_age / 48.0)) + 0.4 * min(1.0, indep_cnt / 4.0)

    importance = (
        weights.get("relevance", 0.40) * relevance
        + weights.get("entity_prominence", 0.25) * entity_prominence
        + weights.get("credibility", 0.20) * avg_cred
        + weights.get("recency", 0.15) * recency_coverage
    )
    return {
        "relevance": round(relevance, 4),
        "importance": round(importance, 4),
        "muted": False,
        "breakdown": {
            "embedding_similarity": round(emb_sim, 3),
            "keyword_entity_match": round(kw_match, 3),
            "relevance": round(relevance, 3),
            "entity_prominence": round(entity_prominence, 3),
            "source_credibility": round(avg_cred, 3),
            "recency_coverage": round(recency_coverage, 3),
            "independent_sources": indep_cnt,
        },
    }


def find_story_continuation(centroid: np.ndarray, prior_clusters: List[Dict], threshold: float = 0.84) -> Optional[str]:
    best_label, best_sim = None, threshold
    for pc in prior_clusters:
        if pc.get("centroid"):
            sim = cosine_sim(centroid, np.array(pc["centroid"], dtype=np.float32))
            if sim > best_sim:
                best_sim, best_label = sim, pc["label"]
    return best_label
