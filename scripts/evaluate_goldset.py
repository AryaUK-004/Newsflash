from datetime import datetime, timedelta
import json
from pathlib import Path
import numpy as np
from scipy.stats import spearmanr
from sklearn.metrics import normalized_mutual_info_score
from app.llm.verifier import compare_claim_pair, verify_summary_claims
from app.nlp.clustering import cluster_articles
from app.nlp.dedup import is_near_duplicate, normalize_url_hash
from app.nlp.embeddings import compute_embeddings
from app.ranking.scorer import score_cluster


def run_evaluation() -> None:
    gold = json.loads(Path("data/gold_set.json").read_text(encoding="utf-8"))

    # 1. AC-02 Deduplication Precision
    tp_dup, fp_dup = 0, 0
    for p in gold["dedup_pairs"]:
        vecs = compute_embeddings([p["text_a"], p["text_b"]])
        pred_dup = (normalize_url_hash(p["url_a"]) == normalize_url_hash(p["url_b"])) or is_near_duplicate(vecs[1], vecs[0:1], 0.92)
        if pred_dup and p["is_duplicate"]:
            tp_dup += 1
        elif pred_dup and not p["is_duplicate"]:
            fp_dup += 1
    dedup_prec = tp_dup / max(1, tp_dup + fp_dup)

    # 2. AC-03 Clustering NMI
    c_arts = gold["clustering_articles"]
    c_texts = [a["text"] for a in c_arts]
    c_ents = [a["entities"] for a in c_arts]
    c_embs = compute_embeddings(c_texts)
    clusters = cluster_articles(c_texts, c_embs, c_ents, [datetime.utcnow()] * len(c_arts))
    pred_labels = [-1] * len(c_arts)
    for cid, idxs in clusters.items():
        for i in idxs:
            pred_labels[i] = cid
    gold_labels = [a["gold_topic"] for a in c_arts]
    nmi = float(normalized_mutual_info_score(gold_labels, pred_labels))

    # 3. AC-04 Relevance Precision@5 & Spearman Rank Correlation
    profile_vec = compute_embeddings(["AI LLM semiconductors NVIDIA TSMC OpenAI cybersecurity chip"])[0]
    scored_rows = []
    for cand in gold["ranking_candidates"]:
        vec = compute_embeddings([cand["title"]])[0]
        sc = score_cluster(
            vec, profile_vec, cand["title"], cand["entities"],
            ["AI", "LLM", "semiconductors", "cybersecurity"], ["NVIDIA", "OpenAI", "TSMC"], [],
            [cand["cred"]], [datetime.utcnow() - timedelta(hours=cand["age_hours"])],
            {"relevance": 0.40, "entity_prominence": 0.25, "credibility": 0.20, "recency": 0.15},
        )
        scored_rows.append((sc["importance"], cand["human_rank"], cand["relevant"]))
    sys_order = sorted(range(len(scored_rows)), key=lambda i: scored_rows[i][0], reverse=True)
    prec_at_5 = sum(1 for i in sys_order[:5] if scored_rows[i][2]) / 5.0
    sys_ranks = [0] * len(scored_rows)
    for rank_idx, orig_i in enumerate(sys_order, start=1):
        sys_ranks[orig_i] = rank_idx
    human_ranks = [r[1] for r in scored_rows]
    spearman_rho = float(spearmanr(sys_ranks, human_ranks).statistic)

    # 4. AC-06 Contradiction Precision
    tp_c, fp_c = 0, 0
    for pair in gold["contradiction_pairs"]:
        rel = compare_claim_pair(pair["a"], pair["b"])["relation"]
        flagged = rel == "contradiction"
        if flagged and pair["expected_contradiction"]:
            tp_c += 1
        elif flagged and not pair["expected_contradiction"]:
            fp_c += 1
    contra_prec = tp_c / max(1, tp_c + fp_c)

    # 5. AC-10 Unsupported / Hallucinated Claim Catch Rate
    caught, total_bad = 0, 0
    for hc in gold["hallucination_cases"]:
        arts = [{"source_name": "GoldSource", "url": "https://example.com/1", "title": hc["source"], "text": hc["source"]}]
        cites = {"1": {"source": "GoldSource", "url": "https://example.com/1", "title": "Source"}}
        out_txt, status = verify_summary_claims(hc["claim"], arts, cites)
        if hc["should_flag"]:
            total_bad += 1
            if "[unverified]" in out_txt or status != "verified":
                caught += 1
    catch_rate = caught / max(1, total_bad)

    rows = [
        ("AC-02", "Duplicate Removal Precision", f"{dedup_prec:.2f}", ">= 0.95", dedup_prec >= 0.95),
        ("AC-03", "Clustering NMI", f"{nmi:.2f}", ">= 0.60", nmi >= 0.60),
        ("AC-04", "Relevance Precision@5", f"{prec_at_5:.2f}", ">= 0.80", prec_at_5 >= 0.80),
        ("AC-04", "Spearman Rank Correlation", f"{spearman_rho:.2f}", ">= 0.60", spearman_rho >= 0.60),
        ("AC-06", "Contradiction Detection Precision", f"{contra_prec:.2f}", ">= 0.75", contra_prec >= 0.75),
        ("AC-10", "Unsupported Claim Catch Rate", f"{catch_rate*100:.0f}%", ">= 90%", catch_rate >= 0.90),
    ]

    print("\n=== NEWSFLASH SRS GOLD-SET EVALUATION RESULTS ===")
    md_lines = [
        "# Newsflash Evaluation Results (SRS Section 8.0)\n",
        "| SRS ID | Metric | Measured | Target | Status |",
        "| :--- | :--- | :---: | :---: | :---: |",
    ]
    for ac_id, name, val, tgt, passed in rows:
        st = "PASS" if passed else "FAIL"
        print(f"{ac_id} | {name:<34} | {val:<6} | Target {tgt:<7} | {st}")
        md_lines.append(f"| {ac_id} | {name} | **{val}** | {tgt} | {st} |")

    Path("EVALUATION_RESULTS.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print("\nSaved report to ./EVALUATION_RESULTS.md (ready for your SRS/Final Report!)")


if __name__ == "__main__":
    run_evaluation()
