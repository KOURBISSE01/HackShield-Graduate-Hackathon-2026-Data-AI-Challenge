"""Consumer-visible checks that evaluation artifacts match the shipped labels."""
import json
from pathlib import Path

from scripts.evaluate import evaluate

ROOT = Path(__file__).resolve().parents[1]


def test_evaluation_matches_public_labels_and_writes_example(tmp_path):
    summary = evaluate(tmp_path)
    labels = json.loads((ROOT / "data/synthetic-dataset/expected-results.json").read_text())
    assert summary["sample_count"] == len(labels)
    assert summary["coverage_accuracy"] == 1.0
    assert summary["routing_accuracy"] == 1.0
    assert summary["all_required_clauses_present"] is True
    assert summary["all_cited_evidence_ids_resolve"] is True
    assert summary["automatic_decision_errors"] == 0
    for row, label in zip(summary["cases"], labels):
        assert row["claim_id"] == label["claim_id"]
        assert row["coverage"] == label["coverage_decision"]
        assert row["route"] == label["route"]

    example = json.loads((tmp_path / "example-decision.json").read_text())
    assert example["decision"]["coverage"] == "covered"
    assert example["decision"]["eligible_amount_eur"] == "1550.00"
    assert example["decision"]["cited_clauses"] == ["C-01", "C-05"]
    assert example["decision"]["clause_sources"]["C-01"].startswith(
        "data/synthetic-dataset/contracts/auto-policy-synthetic.md#L")
    assert example["decision"]["policy_source_ref"] == "synthetic-dataset/policies.json#/0"
    assert (tmp_path / "evaluation.json").exists()
