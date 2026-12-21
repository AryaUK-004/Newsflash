from datetime import datetime, timedelta
import numpy as np
from app.llm.verifier import classify_epistemic_type, compare_claim_pair, validate_and_resolve_citations, verify_summary_claims
from app.nlp.clustering import cluster_articles
from app.nlp.dedup import analyze_source_independence, content_sha256, is_near_duplicate, normalize_url_hash
from app.nlp.normalizer import normalize_numbers_and_units
from app.nlp.temporal import extract_publication_and_event_dates


def test_01_same_event_vs_same_topic():
    e1 = np.array([0.8, 0.6, 0.0], dtype=np.float32)
    e2 = np.array([0.79, 0.61, 0.0], dtype=np.float32)
    e3 = np.array([0.6, 0.5, 0.62], dtype=np.float32)
    clusters = cluster_articles(
        ["EU AI Act passed", "EU Parliament adopts AI Act", "US Congress debates AI bill"],
        np.vstack([e1, e2, e3]),
        entities_list=[["EU", "AI Act"], ["EU", "AI Act"], ["US Congress", "Washington"]],
        event_dates=[datetime(2026, 12, 8), datetime(2026, 12, 8), datetime(2026, 12, 8)],
    )
    assert len(clusters) == 2


def test_02_exact_duplicates_and_syndication():
    assert normalize_url_hash("https://a.com/x?utm_source=x") == normalize_url_hash("https://a.com/x/")
    assert content_sha256("Hello, World!") == content_sha256("hello world")
    v = np.array([1.0, 0.0], dtype=np.float32)
    assert is_near_duplicate(np.array([0.99, 0.05], dtype=np.float32), v.reshape(1, -1), 0.92)


def test_03_publication_date_vs_event_date():
    pub = datetime(2026, 12, 8)
    _, ev_dt, retro = extract_publication_and_event_dates("Report published today reveals breach occurred on November 10, 2026.", pub)
    assert ev_dt.month == 11 and ev_dt.day == 10 and retro is True


def test_04_independent_vs_copied_reporting():
    res = analyze_source_independence([
        {"source_name": "Site A", "text": "Reporting by Reuters: Chipmaker Alpha opened a new plant in Ohio on Monday."},
        {"source_name": "Site B", "text": "Reuters - Chipmaker Alpha opened a new plant in Ohio on Monday."},
        {"source_name": "Site C", "text": "Local officials in Columbus confirmed the plant creates 400 manufacturing jobs."},
    ])
    assert res["independent_count"] == 2 and res["syndicated_or_copied_count"] == 1


def test_05_numerical_values_and_units_normalized():
    assert normalize_numbers_and_units("$1.5 billion") == normalize_numbers_and_units("$1,500 million")
    assert normalize_numbers_and_units("10 km") == normalize_numbers_and_units("10,000 meters")


def test_06_contradiction_vs_complementary():
    eq = compare_claim_pair("Alpha invested $1.5 billion in Texas.", "Alpha invested $1,500 million in Texas.")
    assert eq["relation"] == "equivalent"
    contra = compare_claim_pair("Alpha invested $1.5 billion in Texas.", "Alpha invested $4.2 billion in Texas.")
    assert contra["relation"] == "contradiction"
    comp = compare_claim_pair("Alpha invested $1.5 billion in Texas.", "Engineers in Austin welcomed the new regional transit budget.")
    assert comp["relation"] == "complementary"


def test_07_epistemic_classification():
    assert classify_epistemic_type("Reportedly, two executives may step down.") == "rumour"
    assert classify_epistemic_type("Revenue is expected to grow by 20% next year.") == "forecast"
    assert classify_epistemic_type("We believe this policy is reckless.") == "opinion"
    assert classify_epistemic_type("The company shipped 12,000 servers in Q3.") == "fact"


def test_08_and_09_hallucination_and_citation_resolution(monkeypatch):
    monkeypatch.setattr("app.llm.verifier._nli_probs", lambda p, h: {"entailment": 0.85, "contradiction": 0.02, "neutral": 0.13})
    arts = [{"source_name": "BBC", "url": "https://bbc.com/1", "text": "Alpha invested $1.5 billion in Texas."}]
    cites = {"1": {"source": "BBC", "url": "https://bbc.com/1", "title": "Alpha"}}
    txt, status = verify_summary_claims("Alpha invested $9.9 billion in Texas [1] and signed a deal [99].", arts, cites)
    assert "[unverified]" in txt and "[unverified-citation]" in txt and status == "partially_verified"
    cleaned, missing = validate_and_resolve_citations("Confirmed [1] and fake [99].", cites)
    assert "[1]" in cleaned and missing == ["99"]
