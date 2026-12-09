"""Offline engine tests: sourced synthetic fixtures, never live API evidence."""
import builtins
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.decision import build_store, decide, validate_decision
from src.models import Evidence, EvidenceStore, Extraction, Fraud, Issue, Consistency
from src.policy import load_clauses

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "synthetic-dataset"
CONTRACT = DATA / "contracts" / "auto-policy-synthetic.md"


@pytest.fixture(scope="module")
def clauses():
    return load_clauses(CONTRACT)


def _claims():
    return json.loads((DATA / "claims.json").read_text())


def _policies():
    return json.loads((DATA / "policies.json").read_text())


def build_fixture_store(index: int) -> EvidenceStore:
    """Normalize the supplied fixture without any model or OCR call."""
    claim = _claims()[index]
    policy = _policies()[index]
    evidences = [
        Evidence(
            evidence_id="ev-form-incident", source_type="form",
            source_ref=f"synthetic-dataset/claims.json#/{index}",
            claim=json.dumps(claim["incident"]), confidence=1,
            attributes={
                "incident_date": claim["incident"]["date"],
                "incident_type": claim["incident"]["type"],
                "description": claim["incident"]["description"],
                "declared_amount": claim["estimated_amount_eur"],
                "policy_id": claim["policy_id"],
            },
        ),
        Evidence(
            evidence_id="ev-policy-facts", source_type="contract",
            source_ref=f"synthetic-dataset/policies.json#/{index}",
            claim=json.dumps(policy), confidence=1,
            attributes={key: policy[key] for key in
                        ("policy_id", "effective_from", "effective_to", "coverage", "deductible_eur")},
        ),
    ]
    for attachment in claim["attachments"]:
        if not attachment.endswith("repair-estimate.txt"):
            continue
        path = (DATA / attachment).resolve()
        text = path.read_text(encoding="utf-8")
        amount = re.search(r"Montant total TTC: (\d+(?:\.\d+)?) EUR", text)
        estimate_date = re.search(r"Date du devis: (\d{4}-\d{2}-\d{2})", text)
        if amount and estimate_date:
            evidences.append(Evidence(
                evidence_id="ev-document-estimate", source_type="pdf",
                source_ref=f"{path.name}#L1-L6", claim=text, confidence=1,
                attributes={"amount_eur": amount.group(1), "estimate_date": estimate_date.group(1)},
            ))
    extraction = Extraction(evidences=evidences)
    return build_store(_claim(index), extraction)


class _Claim:
    def __init__(self, index):
        self.claim_id = _claims()[index]["claim_id"]


def _claim(index=0):
    return _Claim(index)


def _decide(index=0, *, clauses, issues=()):
    store = build_fixture_store(index)
    decision = decide(store, clauses, issues)
    return store, validate_decision(decision, store, clauses, issues)


def _changed(store: EvidenceStore, field: str, value) -> EvidenceStore:
    """Create a separate synthetic input; never a production reassessment."""
    data = store.model_dump()
    item = next(item for item in data["evidences"] if field in item["attributes"])
    item["attributes"][field] = value
    return EvidenceStore.model_validate(data)


def _without(store: EvidenceStore, field: str) -> EvidenceStore:
    data = store.model_dump()
    data["evidences"] = [item for item in data["evidences"] if field not in item["attributes"]]
    return EvidenceStore.model_validate(data)


@pytest.mark.parametrize("index", range(4))
def test_public_cases_match_unchanged_labels(index, clauses):
    label = json.loads((DATA / "expected-results.json").read_text())[index]
    store, decision = _decide(index, clauses=clauses)
    assert (decision.coverage, decision.route, decision.fraud_risk) == (
        label["coverage_decision"], label["route"], label["fraud_risk"])
    assert set(label["required_citations"]) <= set(decision.cited_clauses)
    assert decision.eligible_amount_eur == (Decimal("1550.00") if index == 0 else None)
    if index == 1:
        assert decision.assessment_status == "incomplete"
        assert decision.fraud_score == 0
        assert "C-03" in decision.cited_clauses
    if index == 2:
        assert decision.fraud_score == 0.9
        assert "not an accusation" in decision.explanation
        assert {"C-01", "C-04"} <= set(decision.cited_clauses)
    if index == 3:
        assert store.fraud.score == 0
        assert store.consistency.status == "consistent"
        assert "ev-document-estimate" not in decision.cited_evidence_ids


@pytest.mark.parametrize("amount,expected", [("0", "0.00"), ("100", "0.00"), ("300", "0.00"),
                                            ("300.01", "0.01"), ("1850.35", "1550.35")])
def test_exact_money_and_deductible_floor(amount, expected, clauses):
    store = _changed(_changed(build_fixture_store(0), "declared_amount", amount), "amount_eur", amount)
    decision = decide(store, clauses)
    assert decision.coverage == "covered"
    assert decision.eligible_amount_eur == Decimal(expected)


@pytest.mark.parametrize("field", ["incident_type", "incident_date", "description", "policy_id",
                                  "declared_amount", "estimate_date", "amount_eur"])
def test_missing_necessary_evidence_cannot_approve(field, clauses):
    decision = decide(_without(build_fixture_store(0), field), clauses)
    assert (decision.coverage, decision.route) == ("undetermined", "human_review")
    assert decision.eligible_amount_eur is None
    assert decision.evidence_requests


@pytest.mark.parametrize("incident_date,coverage", [("2025-12-31", "not_covered"), ("2026-01-01", "covered"),
                                                   ("2026-12-31", "covered"), ("2027-01-01", "not_covered")])
def test_policy_period_inclusive_boundaries(incident_date, coverage, clauses):
    store = _changed(_changed(build_fixture_store(0), "incident_date", incident_date),
                     "estimate_date", incident_date)
    decision = decide(store, clauses)
    assert decision.coverage == coverage
    assert decision.route == "automatic"


def test_policy_without_collision_coverage_declines(clauses):
    store = _changed(build_fixture_store(0), "coverage", ["third_party_liability"])
    decision = decide(store, clauses)
    assert (decision.coverage, decision.route) == ("not_covered", "automatic")


def test_wrong_policy_is_not_accepted(clauses):
    data = build_fixture_store(0).model_dump()
    policy = next(item for item in data["evidences"] if item["source_type"] == "contract")
    policy["attributes"]["policy_id"] = "POL-SYN-AUTO-999"
    decision = decide(EvidenceStore.model_validate(data), clauses)
    assert decision.route == "human_review"
    assert any("policy" in request.lower() for request in decision.evidence_requests)


@pytest.mark.parametrize("code", ["invalid_input", "low_quality", "extraction_failed", "citation_invalid"])
def test_explicit_pipeline_failure_prevents_automatic_decision(code, clauses):
    decision = decide(build_fixture_store(0), clauses, [Issue(code=code, message="Document processing failed")])
    assert (decision.coverage, decision.route) == ("undetermined", "human_review")
    assert decision.assessment_status == "incomplete"
    assert any(code in reason for reason in decision.blockers)


@pytest.mark.parametrize("status", ["ambiguous", "inconsistent"])
def test_uncorroborated_consistency_flag_requires_review_not_accusation(status, clauses):
    data = build_fixture_store(0).model_dump()
    data["consistency"] = {"status": status, "issues": ["Manual verification needed"]}
    decision = decide(EvidenceStore.model_validate(data), clauses)
    assert decision.route == "human_review"
    assert decision.fraud_risk == "unknown"


def test_single_timing_discrepancy_is_medium_risk(clauses):
    store = _changed(build_fixture_store(0), "estimate_date", "2026-11-16")
    decision = decide(store, clauses)
    assert (decision.route, decision.fraud_risk, decision.fraud_score) == ("human_review", "medium", 0.45)


def test_amount_mismatch_and_predating_estimate_reach_fraud_review(clauses):
    store = _changed(build_fixture_store(2), "estimate_date", "2026-11-24")
    decision = decide(store, clauses)
    assert (decision.route, decision.fraud_risk) == ("fraud_review", "high")
    assert decision.fraud_score == 0.9
    assert "C-04" in decision.cited_clauses


def test_sourced_damage_conflict_reaches_fraud_review(clauses):
    """A sourced damage observation contradicting the event is a risk signal, not an approval."""
    data = build_fixture_store(0).model_dump()
    form = next(item for item in data["evidences"] if item["source_type"] == "form")
    form["attributes"]["damage_consistent"] = False
    decision = decide(EvidenceStore.model_validate(data), clauses)
    assert (decision.coverage, decision.route) == ("undetermined", "fraud_review")
    assert (decision.fraud_risk, decision.fraud_score) == ("high", 0.85)
    assert any("damage" in signal.lower() for signal in decision.fraud_signals)


def test_low_confidence_or_form_as_repair_document_requires_review(clauses):
    data = build_fixture_store(0).model_dump()
    data["evidences"][0]["confidence"] = 0.2
    assert decide(EvidenceStore.model_validate(data), clauses).route == "human_review"
    data = build_fixture_store(0).model_dump()
    next(item for item in data["evidences"] if "amount_eur" in item["attributes"])["source_type"] = "form"
    assert decide(EvidenceStore.model_validate(data), clauses).route == "human_review"


def test_missing_clause_never_silently_disappears(clauses):
    registry = dict(clauses)
    del registry["C-05"]
    decision = decide(build_fixture_store(0), registry)
    assert decision.route == "human_review"
    assert "C-05" not in decision.cited_clauses
    assert any("C-05" in blocker for blocker in decision.blockers)


@pytest.mark.parametrize("citation", ["ev-invented", "C-99"])
def test_invalid_citation_rejected(citation, clauses):
    store = build_fixture_store(0)
    decision = decide(store, clauses)
    forged = decision.model_copy(update={"citations": [*decision.citations, citation]})
    with pytest.raises(ValueError, match="invalid citations"):
        validate_decision(forged, store, clauses)


def test_condition_citations_cannot_bypass_validation(clauses):
    store = build_fixture_store(0)
    decision = decide(store, clauses)
    conditions = [item.model_copy() for item in decision.conditions]
    conditions[0].evidence_ids.append("ev-invented")
    forged = decision.model_copy(update={"conditions": conditions})
    with pytest.raises(ValueError, match="Condition"):
        validate_decision(forged, store, clauses)


def test_duplicate_ids_and_unresolved_sources_rejected(clauses):
    data = build_fixture_store(0).model_dump()
    data["evidences"].append(data["evidences"][0])
    with pytest.raises(ValidationError, match="Duplicate evidence IDs"):
        EvidenceStore.model_validate(data)
    data = build_fixture_store(0).model_dump()
    data["sources"] = {}
    with pytest.raises(ValidationError, match="Unresolved source"):
        EvidenceStore.model_validate(data)


@pytest.mark.parametrize("field,value", [("incident_date", "bad-date"), ("estimate_date", "2026-13-01")])
def test_invalid_dates_require_review_without_fraud_signal(field, value, clauses):
    decision = decide(_changed(build_fixture_store(0), field, value), clauses)
    assert decision.route == "human_review"
    assert decision.fraud_score == 0
    assert decision.assessment_status == "incomplete"


def test_irrelevant_document_does_not_change_decision(clauses):
    data = build_fixture_store(0).model_dump()
    data["evidences"].append({
        "evidence_id": "ev-garage-phone", "source_type": "pdf",
        "source_ref": "notes.txt#L1", "claim": "garage phone", "confidence": 1,
        "attributes": {"garage_phone": "fictional contact"},
    })
    data["sources"]["notes.txt#L1"] = "garage phone"
    decision = decide(EvidenceStore.model_validate(data), clauses)
    assert decision.coverage == "covered"
    assert decision.eligible_amount_eur == Decimal("1550.00")


def test_arbiter_operates_without_raw_files_or_api_key(monkeypatch, clauses):
    store = build_fixture_store(0)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    def denied(*args, **kwargs):
        raise AssertionError("Arbiter must not read raw attachments")

    monkeypatch.setattr(builtins, "open", denied)
    monkeypatch.setattr(Path, "open", denied)
    decision = decide(store, clauses)
    assert (decision.coverage, decision.eligible_amount_eur) == ("covered", Decimal("1550.00"))


def test_actual_clause_text_and_policy_provenance_are_loaded(clauses):
    store, decision = _decide(0, clauses=clauses)
    assert clauses["C-02"].text == (
        "Mechanical failure without an insured collision is excluded from `collision_damage` coverage.")
    assert clauses["C-02"].source_ref.endswith("#L7")
    assert decision.policy_source_ref == "synthetic-dataset/policies.json#/0"


def test_empty_duplicate_contract_rejected(tmp_path):
    path = tmp_path / "contract.md"
    path.write_text("# Empty contract", encoding="utf-8")
    with pytest.raises(ValueError, match="No supported"):
        load_clauses(path)
    path.write_text("## Clause C-01\nOne\n## Clause C-01\nTwo", encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        load_clauses(path)


def test_equivalent_money_and_paraphrased_description_are_not_fraud(clauses):
    store = _changed(build_fixture_store(0), "amount_eur", "1850.0")
    data = store.model_dump()
    form = next(item for item in data["evidences"] if item["source_type"] == "form")
    form["attributes"]["description"] = "Parking collision on the left side."
    decision = decide(EvidenceStore.model_validate(data), clauses)
    assert (decision.route, decision.fraud_risk) == ("automatic", "low")


def test_appended_unsupported_explanation_is_rejected(clauses):
    store = build_fixture_store(0)
    decision = decide(store, clauses)
    forged = decision.model_copy(update={"explanation": decision.explanation + "\nThe evidence proves fraud."})
    with pytest.raises(ValueError, match="deterministic output"):
        validate_decision(forged, store, clauses)


def test_duplicate_evidence_ids_rejected_at_store_boundary():
    evidence = Evidence(evidence_id="ev-form-incident", source_type="form",
                        source_ref="claim.json#", claim="{}", confidence=1)
    with pytest.raises(ValidationError, match="Duplicate evidence IDs"):
        EvidenceStore(claim_id="duplicate", evidences=[evidence, evidence],
                      fraud=Fraud(score=0), consistency=Consistency(status="consistent"))
