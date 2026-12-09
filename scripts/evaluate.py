"""Reproducible local fixture evaluation; never uses expected labels at inference."""
import argparse
import json
import math
import statistics
from pathlib import Path
from src.intake import load_cases
from src.extraction import validate_provenance
from src.pipeline import run_claim

ROOT = Path(__file__).resolve().parents[1]


def evaluate(output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    expected = {r["claim_id"]: r for r in json.loads((ROOT / "data/synthetic-dataset/expected-results.json").read_text())}
    annotations = json.loads((ROOT / "data/synthetic-dataset/extraction-labels.json").read_text())
    routes = ("automatic", "human_review", "fraud_review")
    confusion = {expected: {observed: 0 for observed in routes} for expected in routes}
    field_matches = field_count = failed_claims = verified_claims = 0
    unique_documents = set()
    rows = []
    times = []
    for claim in load_cases(ROOT / "data"):
        result = run_claim(claim, "local")
        decision = result.decision
        label = expected[claim.claim_id]
        (output / f"{claim.claim_id}.json").write_text(result.model_dump_json(indent=2))
        times.append(result.elapsed_seconds)
        evidence_ids = {e.evidence_id for e in result.store.evidences}
        validate_provenance(claim, result.store.evidences)
        verified_claims += 1
        confusion[label["route"]][decision.route] += 1
        failed_claims += any(i.blocking for i in result.issues)
        extracted = {e.attributes.get("document_sha256"): e.attributes
                     for e in result.store.evidences if e.source_type == "pdf"}
        for attachment in claim.attachments:
            truth = annotations["documents"].get(attachment.name)
            if truth is None:
                continue
            unique_documents.add(attachment.sha256)
            for field, value in truth.items():
                field_count += 1
                field_matches += extracted.get(attachment.sha256, {}).get(field) == value
        rows.append({"claim_id": claim.claim_id, "coverage": decision.coverage,
                     "route": decision.route, "eligible_amount_eur": str(decision.eligible_amount_eur) if decision.eligible_amount_eur is not None else None,
                     "coverage_correct": decision.coverage == label["coverage_decision"],
                     "route_correct": decision.route == label["route"],
                     "required_clauses_present": set(label["required_citations"]) <= set(decision.cited_clauses),
                     "cited_evidence_ids_valid": all(i in evidence_ids for i in decision.cited_evidence_ids),
                     "fraud_score": decision.fraud_score,
                     "assessment_status": decision.assessment_status,
                     "elapsed_seconds": result.elapsed_seconds})
    n = len(rows)
    summary = {"protocol": "Four public development cases; deterministic local extraction; no API calls. Not held-out evaluation.",
               "sample_count": n, "mode": "local", "coverage_accuracy": sum(r["coverage_correct"] for r in rows) / n,
               "routing_accuracy": sum(r["route_correct"] for r in rows) / n,
               "review_rate": sum(r["route"] != "automatic" for r in rows) / n,
               "all_required_clauses_present": all(r["required_clauses_present"] for r in rows),
               "all_cited_evidence_ids_resolve": all(r["cited_evidence_ids_valid"] for r in rows),
               "source_grounding": {"verified_claims": verified_claims, "claim_count": n,
                                    "method": "Resolve retained JSON pointers and document lines, quotes and values before decision; not authenticity or legal-semantic validation"},
               "route_confusion_matrix": confusion,
               "automatic_decision_errors": sum(r["route"] == "automatic" and not (r["route_correct"] and r["coverage_correct"]) for r in rows),
               "blocking_issue_claim_rate": failed_claims / n,
               "extraction": {"field_exact_match": field_matches / field_count if field_count else None,
                              "correct_fields": field_matches, "labeled_fields": field_count,
                              "unique_labeled_documents": len(unique_documents),
                              "protocol": annotations["protocol"]},
               "mean_latency_seconds": statistics.mean(times),
               "p95_latency_seconds": sorted(times)[math.ceil(.95 * n) - 1],
               "p95_method": "nearest rank; n=4 is too small for a reliable tail estimate",
               "api_cost_usd": "0", "api_live_verified": False,
               "fraud_precision_recall_f1": None,
               "fraud_metrics_reason": "Review-risk labels are not adjudicated fraud ground truth",
               "confidence_note": "Fixed rule confidence and heuristic fraud scores are not calibrated probabilities",
               "cases": rows}
    (output / "evaluation.json").write_text(json.dumps(summary, indent=2))
    example = run_claim(load_cases(ROOT / "data")[0], "local")
    (output / "example-decision.json").write_text(example.model_dump_json(indent=2))
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "results")
    args = parser.parse_args()
    print(json.dumps(evaluate(args.output), indent=2))
