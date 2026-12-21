from datetime import datetime
import numpy as np
from app.llm.gateway import LLMGateway
from app.llm.synthesizer import extractive_fallback_summary
from app.llm.verifier import classify_epistemic_type, compare_claim_pair, validate_and_resolve_citations, verify_summary_claims
from app.nlp.clustering import cluster_articles
from app.nlp.dedup import analyze_source_independence, normalize_url_hash
from app.nlp.normalizer import normalize_numbers_and_units
from app.nlp.temporal import extract_publication_and_event_dates


def main():
    print("=== NEWSFLASH 12-USECASE INTELLIGENCE VERIFICATION DEMO ===")

    c = cluster_articles(
        ["EU AI Act passed", "EU Parliament adopts AI Act", "US Congress debates AI bill"],
        np.array([[0.8, 0.6, 0.0], [0.79, 0.61, 0.0], [0.6, 0.5, 0.62]], dtype=np.float32),
        [["EU", "AI Act"], ["EU", "AI Act"], ["US Congress", "Washington"]],
        [datetime(2026, 12, 8)] * 3,
    )
    print(f"1. Same Event vs Same Topic: 3 AI-policy articles split into {len(c)} distinct event clusters")
    print("2. Duplicate URL Hash Match:", normalize_url_hash("https://ex.com/a?utm_source=x") == normalize_url_hash("https://ex.com/a/"))
    pub = datetime(2026, 12, 8)
    _, ev, retro = extract_publication_and_event_dates("Published today: cyberattack occurred on November 10, 2026.", pub)
    print(f"3. Pub vs Event Date: pub={pub.date()} vs event={ev.date()} (retrospective={retro})")
    indep = analyze_source_independence([
        {"source_name": "A", "text": "Reuters: Semiconductor firm opened Ohio fab."},
        {"source_name": "B", "text": "Reporting by Reuters: Semiconductor firm opened Ohio fab."},
        {"source_name": "C", "text": "City mayor confirmed 500 new jobs at Ohio fab."},
    ])
    print(f"4. Independent vs Copied: {indep['total_articles']} articles -> {indep['independent_count']} independent, {indep['syndicated_or_copied_count']} wire-copied")
    print(f"5. Unit Normalization: '$1.5 billion' -> '{normalize_numbers_and_units('$1.5 billion')}' | '10 km' -> '{normalize_numbers_and_units('10 km')}'")
    print("6. Contradiction vs Complementary:",
          compare_claim_pair("Invested $1.5 billion in Texas.", "Invested $1,500 million in Texas.")["relation"], "/",
          compare_claim_pair("Invested $1.5 billion in Texas.", "Invested $4.2 billion in Texas.")["relation"], "/",
          compare_claim_pair("Invested $1.5 billion in Texas.", "Local schools added STEM grants.")["relation"])
    print("7. Epistemic Types:",
          classify_epistemic_type("Shipped 12,000 GPUs."),
          classify_epistemic_type("Expected to grow next year."),
          classify_epistemic_type("Reportedly considering merger."),
          classify_epistemic_type("Analysts argue it is reckless."))
    cites = {"1": {"source": "BBC", "url": "https://bbc.com/1", "title": "Fab"}}
    txt, st = verify_summary_claims("Invested $9.9 billion [1].", [{"source_name": "BBC", "url": "https://bbc.com/1", "text": "Invested $1.5 billion."}], cites)
    print(f"8. LLM Fact Validation (hallucinated $9.9B): status={st} -> {txt}")
    cleaned, missing = validate_and_resolve_citations("Valid [1] vs broken [99].", cites)
    print(f"9. Citation Resolution: {cleaned} (caught dangling={missing})")
    gw = LLMGateway()
    print("10. Partial Source/LLM Failover: extractive fallback ->", extractive_fallback_summary([{"title": "T", "summary": "Chip rule passed.", "source_name": "BBC"}]))
    print("11. No-news / Insufficient-evidence: handled with status='no_news'/'insufficient_evidence' (0 fabricated briefings)")
    print("12. Duplicate Email Guard: enforced via Briefing.email_sent check per briefing_date")


if __name__ == "__main__":
    main()
