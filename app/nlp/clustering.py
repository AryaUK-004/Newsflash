from collections import defaultdict
from datetime import datetime
from typing import Dict, List, Set
from bertopic import BERTopic
from hdbscan import HDBSCAN
import numpy as np
from sklearn.feature_extraction.text import CountVectorizer
from umap import UMAP


def _split_topic_into_events(
    indices: List[int],
    embeddings: np.ndarray,
    entities_list: List[List[str]] | None,
    event_dates: List[datetime] | None,
) -> List[List[int]]:
    if len(indices) <= 1:
        return [indices]

    subgroups: List[List[int]] = []
    for idx in indices:
        ents_i: Set[str] = {e.lower() for e in entities_list[idx]} if entities_list else set()
        dt_i = event_dates[idx] if event_dates else None
        placed = False
        for grp in subgroups:
            rep = grp[0]
            ents_r: Set[str] = {e.lower() for e in entities_list[rep]} if entities_list else set()
            dt_r = event_dates[rep] if event_dates else None
            cos = float(np.dot(embeddings[idx], embeddings[rep]) / ((np.linalg.norm(embeddings[idx]) * np.linalg.norm(embeddings[rep])) + 1e-12))
            shared_ents = len(ents_i & ents_r)
            date_close = True if (dt_i is None or dt_r is None) else abs((dt_i - dt_r).total_seconds()) <= 3 * 86400
            if date_close and ((shared_ents >= 1 and cos >= 0.58) or cos >= 0.88):
                grp.append(idx)
                placed = True
                break
        if not placed:
            subgroups.append([idx])
    return subgroups


def cluster_articles(
    texts: List[str],
    embeddings: np.ndarray,
    entities_list: List[List[str]] | None = None,
    event_dates: List[datetime] | None = None,
) -> Dict[int, List[int]]:
    n = len(texts)
    if n == 0:
        return {}
    if n < 6:
        raw_groups = {0: list(range(n))}
    else:
        umap_model = UMAP(n_neighbors=min(10, max(2, n - 1)), n_components=min(5, max(2, n - 2)), min_dist=0.0, metric="cosine", random_state=42)
        hdbscan_model = HDBSCAN(min_cluster_size=2, metric="euclidean", prediction_data=False)
        topic_model = BERTopic(umap_model=umap_model, hdbscan_model=hdbscan_model, vectorizer_model=CountVectorizer(stop_words="english", ngram_range=(1, 2)), nr_topics=None, calculate_probabilities=False)
        topics, _ = topic_model.fit_transform(texts, embeddings=embeddings)
        grouped: Dict[int, List[int]] = defaultdict(list)
        for idx, tid in enumerate(topics):
            if tid != -1:
                grouped[int(tid)].append(idx)
        raw_groups = dict(grouped) if grouped else {0: list(range(min(8, n)))}

    event_clusters: Dict[int, List[int]] = {}
    eid = 0
    for _, member_indices in raw_groups.items():
        for sub in _split_topic_into_events(member_indices, embeddings, entities_list, event_dates):
            event_clusters[eid] = sub
            eid += 1
    return event_clusters
