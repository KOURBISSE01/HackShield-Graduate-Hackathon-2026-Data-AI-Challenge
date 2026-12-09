"""Offline decision tests: sourced synthetic inputs, never live API evidence."""
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import re

import pytest
from pydantic import ValidationError

from src.decision import build_store, decide, validate_decision
from src.models import ClaimInput, Consistency, Evidence, EvidenceStore, Extraction, Fraud, Issue

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "synthetic-dataset"


@pytest.fixture
def clauses():
    text = (DATA / "contracts" / "auto-policy-synthetic.md").read_text()
    return {
        match.group(1): match.group(2).strip()
        for match in re.finditer(r"^## Clause (C-\d+) - [^\n]+\n\n(.*?)(?=\n## |\Z)", text, re.M | re.S)
    }


def _evidence(evidence_id, source_type, attributes, source_ref=None, confidence=1):
    return Evidence(
        evidence_id=evidence_id, source_type=source_type,
        source_ref=source_ref or f"{evidence_id}.txt#L1",
        claim=json.dumps(attributes), confidence=confidence, attributes=attributes,
    )


def _claim():
    return ClaimInput(
        claim_id="not-a-special-case", incident_date=date(2026, 11, 17),
        incident_type="collision", description="Collision while parking.",
        declared_amount=Decimal("1850"), policy={},
    )


def _extraction(*, declared="1850", amount="1850", deductible="300", estimate_date="2026-11-18", incident_type="collision"):
    return Extraction(evidences=[
        _evidence("ev-form-incident", "form", {
            "incident_type": incident_type, "incident_date": "2026-11-17",
            "description": "Collision while parking." if incident_type == "collision" else "Engine failure without a collision.",
            "declared_amount": declared,
        }),
        _evidence("ev-policy-facts", "contract", {
            "policy_id": "POL-TEST", "effective_from": "2026-01-01",
            "effective_to": "2026-12-31", "coverage": ["collision_damage"],
            "deductible_eur": deductible,
        }),
        _evidence("ev-document-estimate", "pdf", {"amount_eur": amount, "estimate_date": estimate_date}),
    ])


def _decision(clauses, extraction=None, issues=None):
    extraction = extraction or _extraction()
    store = build_store(_claim(), extraction, clauses)
    decision = decide(store, clauses, issues or [])
    return store, validate_decision(decision, store, clauses, issues=issues)


@pytest.mark.parametrize("index", range(4))
def test_supplied_synthetic_cases(index, clauses):
    claims = json.loads((DATA / "claims.json").read_text())
    policies = {item["policy_id"]: item for item in json.loads((DATA / "policies.json").read_text())}
    expectations = json.loads((DATA / "expected-results.json").read_text())
    source, expected = claims[index], expectations[index]
    policy = policies[source["policy_id"]]
    incident = source["incident"]
    claim = ClaimInput(
        claim_id=source["claim_id"], incident_date=incident["date"],
        incident_type=incident["type"], description=incident["description"],
        declared_amount=source["estimated_amount_eur"], policy=policy,
    )
    extraction = Extraction(evidences=[
        _evidence("ev-form-incident", "form", {
            "incident_date": incident["date"], "incident_type": incident["type"],
            "description": incident["description"], "declared_amount": str(source["estimated_amount_eur"]),
        }, "claims.json#L1"),
        _evidence("ev-policy-facts", "contract", {**policy, "deductible_eur": str(policy["deductible_eur"])}, "policies.json#L1"),
    ])
    for attachment in source["attachments"]:
        if not attachment.endswith(".txt"):
            continue  # SVG labels are not damage-recognition observations.
        path = (DATA / attachment).resolve()
        text = path.read_text()
        amount = re.search(r"Montant total TTC: (\d+(?:\.\d+)?) EUR", text).group(1)
        estimate_date = re.search(r"Date du devis: (\d{4}-\d{2}-\d{2})", text).group(1)
        extraction.evidences.append(Evidence(
            evidence_id="ev-document-estimate", source_type="pdf",
            source_ref=f"{path.name}#L1-L6", claim=text, confidence=1,
            attributes={"amount_eur": amount, "estimate_date": estimate_date},
        ))
    store = build_store(claim, extraction, clauses)
    decision = decide(store, clauses, [])
    assert decision.coverage_decision == expected["coverage_decision"]
    assert decision.route == expected["route"]
    assert set(expected["required_citations"]) <= set(decision.clause_citations)
    if index == 0:
        assert decision.eligible_amount_eur == Decimal("1550.00")
    elif index == 1:
        assert decision.fraud_score == 0
        assert decision.fraud_assessment_status == "incomplete"
    elif index == 2:
        assert decision.fraud_score >= 0.8
        assert "not proof of fraud" in decision.explanation
    else:
        assert store.fraud.score == 0
        assert store.consistency.status == "consistent"
        assert "ev-document-estimate" not in decision.evidence_citations


def test_missing_estimate_means_unknown_risk_not_fraud(clauses):
    extraction = _extraction()
    extraction.evidences.pop()
    store, decision = _decision(clauses, extraction)
    assert decision.route == "human_review"
    assert decision.coverage_decision == "undetermined"
    assert decision.fraud_score == 0
    assert decision.fraud_assessment_status == "incomplete"
    assert store.fraud.signals == []
    assert "C-03" in decision.clause_citations
    assert decision.eligible_amount_eur is None
    assert sum("dated, itemized repair estimate" in item for item in decision.next_evidence_requests) == 1


@pytest.mark.parametrize("kwargs", [{"declared": "9800"}, {"estimate_date": "2026-11-16"}])
def test_supported_amount_or_date_contradiction_requires_fraud_review(kwargs, clauses):
    store, decision = _decision(clauses, _extraction(**kwargs))
    assert decision.route == "fraud_review"
    assert decision.coverage_decision == "undetermined"
    assert decision.eligible_amount_eur is None
    assert store.consistency.status == "inconsistent"
    assert decision.fraud_signals
    assert set(decision.clause_citations) == {"C-01", "C-04"}


def test_expired_policy_is_not_covered(clauses):
    extraction = _extraction()
    extraction.evidences[1].attributes["effective_to"] = "2026-11-16"
    _, decision = _decision(clauses, extraction)
    assert (decision.coverage_decision, decision.route) == ("not_covered", "automatic")
    assert decision.eligible_amount_eur is None
    assert decision.clause_citations == ["C-01"]


@pytest.mark.parametrize("amount,deductible", [("0", "300"), ("100", "300"), ("300", "300"), ("300.01", "300")])
def test_zero_and_below_deductible_use_exact_decimal_arithmetic(amount, deductible, clauses):
    _, decision = _decision(clauses, _extraction(declared=amount, amount=amount, deductible=deductible))
    assert decision.coverage_decision == "covered"
    assert decision.route == "automatic"
    assert decision.eligible_amount_eur == max(Decimal("0"), Decimal(amount) - Decimal(deductible))


@pytest.mark.parametrize("key", ["effective_from", "effective_to", "coverage"])
def test_missing_policy_facts_never_become_automatic_acceptance(key, clauses):
    extraction = _extraction()
    del extraction.evidences[1].attributes[key]
    _, decision = _decision(clauses, extraction)
    assert (decision.coverage_decision, decision.route) == ("undetermined", "human_review")
    assert decision.eligible_amount_eur is None
    assert any(key.replace("_", " ") in item.lower() or "policy" in item.lower() for item in decision.blockers)


def test_missing_collision_coverage_is_not_invented(clauses):
    extraction = _extraction()
    extraction.evidences[1].attributes["coverage"] = ["third_party_liability"]
    _, decision = _decision(clauses, extraction)
    assert (decision.coverage_decision, decision.route) == ("not_covered", "automatic")
    assert decision.eligible_amount_eur is None


def test_decide_does_not_need_raw_claim_or_attachments(clauses):
    extraction = _extraction()
    claim = _claim().model_copy(update={"incident_type": "mechanical_failure", "declared_amount": Decimal("9999")})
    store = build_store(claim, extraction, clauses)
    del claim, extraction
    decision = decide(store, clauses, [])
    assert decision.coverage_decision == "covered"
    assert decision.eligible_amount_eur == Decimal("1550.00")


def test_empty_extraction_cannot_import_raw_claim_facts(clauses):
    store = build_store(_claim(), Extraction(), clauses)
    decision = decide(store, clauses, [])
    assert store.evidences == []
    assert decision.route == "human_review"
    assert decision.coverage_decision == "undetermined"
    assert decision.fraud_assessment_status == "incomplete"


def test_duplicate_evidence_ids_rejected(clauses):
    extraction = _extraction()
    extraction.evidences.append(extraction.evidences[0])
    with pytest.raises(ValueError, match="Duplicate evidence IDs"):
        build_store(_claim(), extraction, clauses)
    with pytest.raises(ValidationError, match="Duplicate evidence IDs"):
        EvidenceStore(
            claim_id="duplicate", evidences=extraction.evidences,
            fraud=Fraud(score=0), consistency=Consistency(status="consistent"),
        )


@pytest.mark.parametrize("update", [
    {"evidence_citations": []},
    {"evidence_citations": ["ev-invented"]},
    {"clause_citations": []},
    {"clause_citations": ["C-01", "C-99"]},
    {"clause_citations": ["C-01", "C-02"]},
    {"eligible_amount_eur": Decimal("1850")},
    {"fraud_score": 0.9},
    {"claim_id": "somebody-else"},
])
def test_invalid_citations_and_unsupported_conclusions_are_rejected(update, clauses):
    store, decision = _decision(clauses)
    with pytest.raises(ValueError):
        validate_decision(decision.model_copy(update=update), store, clauses)


def test_irrelevant_but_existing_evidence_does_not_validate(clauses):
    extraction = _extraction(incident_type="mechanical_failure", declared="3100")
    store, decision = _decision(clauses, extraction)
    with pytest.raises(ValueError, match="relevant supporting evidence"):
        validate_decision(decision.model_copy(update={
            "evidence_citations": [*decision.evidence_citations, "ev-document-estimate"],
        }), store, clauses)


@pytest.mark.parametrize("source_ref,quote", [("document.txt", "A quote"), ("document.txt#L0", "A quote"), ("document.txt#L6-L1", "A quote"), ("document.txt#L1", " ")])
def test_invalid_source_citations_fail_explicitly(source_ref, quote, clauses):
    extraction = _extraction()
    extraction.evidences[0] = extraction.evidences[0].model_copy(update={"source_ref": source_ref, "claim": quote})
    with pytest.raises(ValueError, match="valid source reference and quote"):
        build_store(_claim(), extraction, clauses)


def test_missing_clause_text_fails_instead_of_inventing_contract(clauses):
    del clauses["C-05"]
    with pytest.raises(ValueError, match="Missing clause text: C-05"):
        _decision(clauses)


@pytest.mark.parametrize("code", ["api_timeout", "api_refusal", "invalid_output", "unreadable_attachment", "budget_exceeded"])
def test_explicit_extraction_failures_prevent_automatic_decision(code, clauses):
    _, decision = _decision(clauses, issues=[Issue(code=code, message="Extraction was not completed.")])
    assert (decision.coverage_decision, decision.route) == ("undetermined", "human_review")
    assert decision.eligible_amount_eur is None
    assert any(code in blocker for blocker in decision.blockers)
    assert "C-03" in decision.clause_citations
    assert "eligible repair amount less deductible is EUR" not in decision.explanation


def test_nonblocking_unsupported_image_does_not_block_text_based_decision(clauses):
    _, decision = _decision(clauses, issues=[Issue(code="unsupported_image", message="SVG is not an observation.", blocking=False)])
    assert (decision.coverage_decision, decision.route) == ("covered", "automatic")


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-1", "1850.001", "not-money"])
def test_invalid_estimate_amounts_require_review_without_fraud(value, clauses):
    _, decision = _decision(clauses, _extraction(amount=value))
    assert decision.route == "human_review"
    assert decision.eligible_amount_eur is None
    assert decision.fraud_score == 0
    assert decision.fraud_assessment_status == "incomplete"


def test_conflicting_replacement_estimate_does_not_erase_original_contradiction(clauses):
    extraction = _extraction(declared="9800")
    extraction.evidences.append(_evidence("ev-document-replacement", "pdf", {
        "amount_eur": "9800", "estimate_date": "2026-11-26", "replaces": "ev-document-estimate",
    }))
    _, decision = _decision(clauses, extraction)
    assert decision.route == "fraud_review"
    assert "ev-document-estimate" in decision.evidence_citations
    assert "ev-document-replacement" in decision.evidence_citations


def test_low_confidence_sources_are_reviewed_not_automated(clauses):
    extraction = _extraction()
    extraction.evidences[-1] = extraction.evidences[-1].model_copy(update={"confidence": 0.2})
    _, decision = _decision(clauses, extraction)
    assert decision.route == "human_review"
    assert decision.fraud_assessment_status == "incomplete"
    assert "not a probability" in decision.explanation


@pytest.mark.parametrize("source_type,index", [("form", 0), ("contract", 1)])
@pytest.mark.parametrize("fragment", ["/incident", "/policies/0", "/incident~1date", "/incident~0date", "/%69ncident", ""])
def test_structured_json_pointer_sources_support_automatic_decisions(source_type, index, fragment, clauses):
    extraction = _extraction()
    extraction.evidences[index] = extraction.evidences[index].model_copy(update={
        "source_ref": f"source.json#{fragment}",
    })
    _, decision = _decision(clauses, extraction)
    assert decision.coverage_decision == "covered"
    assert decision.route == "automatic"
    assert extraction.evidences[index].evidence_id in decision.evidence_citations


@pytest.mark.parametrize("fragment", ["/incident~", "/incident~2", "incident", "/bad%2", "/bad%FF", "/incident#nested"])
def test_malformed_json_pointer_sources_are_rejected(fragment, clauses):
    extraction = _extraction()
    extraction.evidences[0] = extraction.evidences[0].model_copy(update={
        "source_ref": f"claim.json#{fragment}",
    })
    with pytest.raises(ValueError, match="valid source reference"):
        build_store(_claim(), extraction, clauses)


@pytest.mark.parametrize("source_type", ["pdf", "image", "audio"])
def test_document_sources_still_require_line_references(source_type, clauses):
    extraction = _extraction()
    extraction.evidences[-1] = extraction.evidences[-1].model_copy(update={
        "source_type": source_type, "source_ref": "estimate.json#/amount",
    })
    with pytest.raises(ValueError, match="valid source reference"):
        build_store(_claim(), extraction, clauses)


def test_appended_unsupported_explanation_is_rejected(clauses):
    store, decision = _decision(clauses)
    forged = decision.model_copy(update={
        "explanation": decision.explanation + "\nThe evidence proves intentional fraud.",
    })
    with pytest.raises(ValueError, match="explanation"):
        validate_decision(forged, store, clauses)


def test_review_validation_requires_the_actual_blocking_issues(clauses):
    issues = [Issue(code="api_timeout", message="Extraction did not complete.")]
    store, decision = _decision(clauses, issues=issues)
    assert decision.route == "human_review"
    with pytest.raises(ValueError, match="deterministic output"):
        validate_decision(decision, store, clauses)
    with pytest.raises(ValueError, match="explanation|blockers"):
        validate_decision(decision, store, clauses, issues=[
            Issue(code="api_timeout", message="A different failure occurred."),
        ])
