from functools import lru_cache
from typing import List
import numpy as np
from sentence_transformers import SentenceTransformer
import spacy
from app.config import get_settings

settings = get_settings()


@lru_cache
def get_embedder() -> SentenceTransformer:
    return SentenceTransformer(settings.text_embedding_model)


@lru_cache
def get_nlp():
    try:
        return spacy.load("en_core_web_sm")
    except OSError:
        return spacy.blank("en")


def compute_embeddings(texts: List[str]) -> np.ndarray:
    if not texts:
        return np.empty((0, 384), dtype=np.float32)
    vecs = get_embedder().encode(texts, normalize_embeddings=True, show_progress_bar=False)
    return np.asarray(vecs, dtype=np.float32)


def extract_entities(text: str) -> List[str]:
    nlp = get_nlp()
    if "ner" not in nlp.pipe_names:
        return []
    doc = nlp(text[:2500])
    seen, result = set(), []
    for ent in doc.ents:
        if ent.label_ in {"PERSON", "ORG", "GPE", "PRODUCT"}:
            val = ent.text.strip()
            if len(val) > 1 and val.lower() not in seen:
                seen.add(val.lower())
                result.append(val)
    return result[:20]
