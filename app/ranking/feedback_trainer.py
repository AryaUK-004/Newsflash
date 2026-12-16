from typing import Dict, List
import numpy as np
from sklearn.linear_model import LogisticRegression
from app.db.models import Feedback, Profile


def refit_ranking_weights(db) -> Dict[str, float]:
    rows: List[Feedback] = db.query(Feedback).all()
    if len(rows) < 8:
        return {}
    X, y = [], []
    for r in rows:
        snap = r.features_snapshot or {}
        if snap:
            X.append([float(snap.get("relevance", 0.5)), float(snap.get("entity_prominence", 0.5)), float(snap.get("source_credibility", 0.5)), float(snap.get("recency_coverage", 0.5))])
            y.append(1 if r.rating > 0 else 0)
    if len(set(y)) < 2 or len(X) < 8:
        return {}
    clf = LogisticRegression(C=1.0, max_iter=500).fit(np.array(X), np.array(y))
    normed = np.clip(clf.coef_[0], 0.05, 2.0)
    normed = normed / np.sum(normed)
    new_weights = {"relevance": round(float(normed[0]), 3), "entity_prominence": round(float(normed[1]), 3), "credibility": round(float(normed[2]), 3), "recency": round(float(normed[3]), 3)}
    profile = db.query(Profile).first()
    if profile:
        profile.ranking_weights = new_weights
        db.commit()
    return new_weights
