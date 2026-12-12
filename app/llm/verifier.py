from functools import lru_cache
import re
from typing import Dict, List, Tuple
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer
from app.config import get_settings
from app.nlp.normalizer import extract_normalized_quantities, normalize_numbers_and_units

settings = get_settings()

_RUMOUR_RE = re.compile(r"\b(reportedly|allegedly|rumoured|rumored|unconfirmed|anonymous source|sources familiar)\b", re.I)
_FORECAST_RE = re.compile(r"\b(will|expected to|projected to|forecast|predicts?|plans? to|could reach|by 202[6-9]|next year)\b", re.I)
_OPINION_RE = re.compile(r"\b(i think|we believe|editorial|argues that|criticized as|should|ought to|reckless|brilliant)\b", re.I)
_GENERIC_STOP = {"year", "today", "2026", "2025", "report", "news", "feature", "company", "model", "latest", "announced", "people", "using", "their", "about", "which", "would", "could", "there", "these", "those"}


def normalize_llm_punctuation(text: str) -> str:
    if not text:
        return ""
    out = text.replace("\u2011", "-").replace("\u2013", "-").replace("\u2014", " - ")
    out = out.replace("\u202f", " ").replace("\xa0", " ")
    out = re.sub(r"【(\d+)】", r"[\1]", out)
    out = re.sub(r"\s+([.,;!?])", r"\1", out)
    return re.sub(r"\s+", " ", out).strip()


@lru_cache
def _load_nli():
    tok = AutoTokenizer.from_pretrained(settings.nli_model)
    mod = AutoModelForSequenceClassification.from_pretrained(settings.nli_model)
    mod.eval()
    return tok, mod


def _nli_probs(premise: str, hypothesis: str) -> Dict[str, float]:
    tok, mod = _load_nli()
    inputs = tok(premise[:900], hypothesis[:350], return_tensors="pt", truncation=True)
    with torch.no_grad():
        probs = torch.softmax(mod(**inputs).logits[0], dim=-1).tolist()
    return {"contradiction": probs[0], "entailment": probs[1], "neutral": probs[2]}


def split_sentences(text: str) -> List[str]:
    clean = normalize_llm_punctuation(text or "")
    clean = re.sub(r"\b(U\.S|U\.K|D\.C|Mr|Ms|Dr|Prof|Inc|Ltd|St)\.", lambda m: m.group(0).replace(".", "<DOT>"), clean)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'\u201c])", clean)
    return [p.replace("<DOT>", ".").strip() for p in parts if len(p.strip()) > 20]


def classify_epistemic_type(sentence: str) -> str:
    if _RUMOUR_RE.search(sentence):
        return "rumour"
    if _OPINION_RE.search(sentence):
        return "opinion"
    if _FORECAST_RE.search(sentence):
        return "forecast"
    return "fact"


def compare_claim_pair(claim_a: str, claim_b: str, threshold: float | None = None) -> Dict:
    thresh = max(0.80, threshold or settings.contradiction_threshold)
    norm_a = normalize_numbers_and_units(normalize_llm_punctuation(claim_a))
    norm_b = normalize_numbers_and_units(normalize_llm_punctuation(claim_b))
    if norm_a.lower() == norm_b.lower():
        return {"relation": "equivalent", "confidence": 1.0}

    tokens_a = set(re.findall(r"[a-z0-9]{4,}", norm_a.lower())) - _GENERIC_STOP
    tokens_b = set(re.findall(r"[a-z0-9]{4,}", norm_b.lower())) - _GENERIC_STOP
    if len(tokens_a & tokens_b) < 3:
        return {"relation": "complementary", "confidence": 0.0}

    qty_a = extract_normalized_quantities(claim_a)
    qty_b = extract_normalized_quantities(claim_b)
    for va, ua in qty_a:
        for vb, ub in qty_b:
            if ua == ub and ua != "NUM":
                if abs(va - vb) <= max(1e-6, 0.02 * max(abs(va), abs(vb))):
                    return {"relation": "equivalent", "confidence": 0.99}
                if abs(va - vb) > 0.15 * max(abs(va), abs(vb)):
                    return {"relation": "contradiction", "confidence": 0.94}

    probs1 = _nli_probs(norm_a, norm_b)
    probs2 = _nli_probs(norm_b, norm_a)
    contra = max(probs1["contradiction"], probs2["contradiction"])
    entail = max(probs1["entailment"], probs2["entailment"])
    if contra >= thresh and contra > entail + 0.40:
        return {"relation": "contradiction", "confidence": round(contra, 3)}
    return {"relation": "complementary", "confidence": round(max(probs1["neutral"], probs2["neutral"]), 3)}


def detect_contradictions(articles: List[Dict], threshold: float | None = None) -> List[Dict]:
    contradictions, leads = [], []
    for art in articles[:6]:
        sents = split_sentences(art.get("text") or art.get("summary") or "")
        if sents and classify_epistemic_type(sents[0]) == "fact":
            leads.append({"source": art["source_name"], "url": art["url"], "claim": sents[0]})
    for i in range(len(leads)):
        for j in range(i + 1, len(leads)):
            if leads[i]["source"] == leads[j]["source"]:
                continue
            try:
                res = compare_claim_pair(leads[i]["claim"], leads[j]["claim"], threshold)
                if res["relation"] == "contradiction":
                    contradictions.append({"claim_a": leads[i]["claim"], "source_a": leads[i]["source"], "url_a": leads[i]["url"], "claim_b": leads[j]["claim"], "source_b": leads[j]["source"], "url_b": leads[j]["url"], "confidence": res["confidence"]})
            except Exception:
                continue
    return contradictions


def validate_and_resolve_citations(summary_text: str, citations: Dict[str, Dict]) -> Tuple[str, List[str]]:
    summary_text = normalize_llm_punctuation(summary_text)
    unresolved: List[str] = []
    valid_keys = {k for k, v in citations.items() if v.get("url", "").startswith(("http://", "https://"))}

    def _check(m: re.Match) -> str:
        key = m.group(1)
        if key in valid_keys:
            return f"[{key}]"
        unresolved.append(key)
        return "[unverified-citation]"

    return re.sub(r"\[(\d+)\]", _check, summary_text), unresolved


def _build_evidence_windows(articles: List[Dict], cited_indices: List[int]) -> List[str]:
    ordered = []
    for idx in cited_indices:
        if 1 <= idx <= len(articles):
            ordered.append(articles[idx - 1])
    for a in articles[:5]:
        if a not in ordered:
            ordered.append(a)

    windows: List[str] = []
    for a in ordered:
        full = normalize_numbers_and_units(normalize_llm_punctuation(f"{a.get('title', '')}. {a.get('text') or a.get('summary') or ''}".strip()))
        if not full:
            continue
        for start in range(0, min(len(full), 2500), 450):
            chunk = full[start : start + 750]
            if len(chunk) > 20:
                windows.append(chunk)
    return windows


def verify_summary_claims(summary_text: str, articles: List[Dict], citations: Dict[str, Dict] | None = None) -> Tuple[str, str]:
    summary_text = normalize_llm_punctuation(summary_text)
    sentences = split_sentences(summary_text)
    if not sentences:
        return summary_text, "unverified"

    all_windows = _build_evidence_windows(articles, [])
    corpus_full = " ".join(all_windows)
    source_qtys = extract_normalized_quantities(corpus_full)
    corpus_tokens = set(re.findall(r"[a-z0-9]{4,}", corpus_full.lower())) - _GENERIC_STOP

    verified_sents, unsupported_count = [], 0
    for sent in sentences:
        cited_nums = [int(n) for n in re.findall(r"\[(\d+)\]", sent)]
        windows = _build_evidence_windows(articles, cited_nums) if cited_nums else all_windows

        clean_sent = re.sub(r"\[\d+\]", "", sent).strip()
        norm_sent = normalize_numbers_and_units(clean_sent)
        ep_tag = classify_epistemic_type(clean_sent)

        sent_qtys = [(sv, su) for sv, su in extract_normalized_quantities(clean_sent) if su != "NUM" or sv >= 10]
        num_ok = all(any(abs(sv - cv) <= max(1e-6, 0.02 * abs(cv)) for cv, cu in source_qtys if cu == su or "NUM" in (cu, su)) for sv, su in sent_qtys)

        clauses = [c.strip() for c in re.split(r",?\s+(?:and|while|as)\s+|;\s+", norm_sent) if len(c.strip()) > 18] or [norm_sent]
        best_entail, min_contra = 0.0, 1.0
        for target in [norm_sent] + clauses:
            for win in windows[:8]:
                try:
                    probs = _nli_probs(win, target)
                    if probs["entailment"] > best_entail:
                        best_entail = probs["entailment"]
                        min_contra = probs["contradiction"]
                    if best_entail >= 0.50 and min_contra < 0.30:
                        break
                except Exception:
                    continue
            if best_entail >= 0.50 and min_contra < 0.30:
                break

        sent_tokens = set(re.findall(r"[a-z0-9]{4,}", norm_sent.lower())) - _GENERIC_STOP
        overlap_ratio = len(sent_tokens & corpus_tokens) / max(1, len(sent_tokens))

        # Grounded if: numbers match AND no contradiction AND (strong NLI entailment OR high source-token grounding without contradiction)
        grounded = num_ok and min_contra < 0.45 and (best_entail >= 0.25 or (min_contra < 0.15 and overlap_ratio >= 0.40))
        if grounded:
            verified_sents.append(f"[{ep_tag.upper()}] {sent}" if ep_tag != "fact" else sent)
        else:
            unsupported_count += 1
            verified_sents.append(f"{sent} [unverified]")

    joined = " ".join(verified_sents)
    if citations is not None:
        joined, unresolved = validate_and_resolve_citations(joined, citations)
        if unresolved:
            unsupported_count += len(unresolved)
    return joined, ("verified" if unsupported_count == 0 else "partially_verified")
