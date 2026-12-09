"""Small offline engine shared by the extraction/UI prototype.

Rules implement the supplied synthetic C-01..C-05 contract, not arbitrary policy
language. Facts come exclusively from sourced Evidence attributes. Risk weights
are deliberately transparent: one supported amount/date contradiction scores
0.8, additional signals add 0.1 up to 0.95. These are routing heuristics, never
fraud probabilities. Missing facts score zero with an *incomplete* assessment.
Source references/quotes are checked structurally; extraction owns verifying
that each quote and attribute actually occur in its source.

Mechanical exclusions assume the upstream incident_type explicitly classifies
failure without an insured collision. Free-form descriptions are not reclassified
here; an uncertain/conflicting classification must be a blocking intake issue.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import re
from typing import Any, Callable
from urllib.parse import unquote

from .models import (
    ClaimInput, Consistency, Decision, Evidence, EvidenceStore, Extraction, Fraud, Issue,
)

_SOURCE = re.compile(r".+#L([1-9]\d*)(?:-L?([1-9]\d*))?\Z")
_JSON_POINTER = re.compile(r"(?:/(?:[^~]|~[01])*)*\Z")
_HEURISTIC = "Confidence is a source/completeness heuristic, not a probability."
_FORM_KEYS = {"incident_date", "incident_type", "declared_amount", "description"}
_POLICY_KEYS = {"policy_id", "effective_from", "effective_to", "coverage", "deductible_eur"}


def _text(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected nonempty text")
    return value.strip()


def _date(value: Any) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Expected an ISO date")
    return date.fromisoformat(value)


def _money(value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        raise ValueError("Expected an exact monetary amount")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Invalid monetary amount") from exc
    if not amount.is_finite() or not 0 <= amount <= Decimal("9999999999.99"):
        raise ValueError("Monetary amount outside supported range")
    if amount * 100 != (amount * 100).to_integral_value():
        raise ValueError("Monetary amount has fractional cents")
    return amount


def _coverage(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
        raise ValueError("Expected a list of coverage identifiers")
    return tuple(sorted(set(value)))


@dataclass(frozen=True)
class _Fact:
    value: Any
    status: str
    ids: tuple[str, ...]


def _fact(evidences: list[Evidence], key: str, parse: Callable[[Any], Any]) -> _Fact:
    values: list[Any] = []
    ids: list[str] = []
    invalid = False
    for evidence in evidences:
        if key not in evidence.attributes:
            continue
        ids.append(evidence.evidence_id)
        try:
            value = parse(evidence.attributes[key])
        except (ValueError, TypeError):
            invalid = True
            continue
        if value not in values:
            values.append(value)
    status = "invalid" if invalid else "missing" if not values else "conflicting" if len(values) > 1 else "established"
    return _Fact(values[0] if status == "established" else None, status, tuple(ids))


def _valid_source_reference(evidence: Evidence) -> bool:
    reference = _SOURCE.fullmatch(evidence.source_ref)
    if reference is not None:
        return reference.group(2) is None or int(reference.group(2)) >= int(reference.group(1))
    if evidence.source_type not in {"form", "contract"}:
        return False
    source, separator, fragment = evidence.source_ref.partition("#")
    if not source.strip() or not separator or "#" in fragment or re.search(r"%(?![0-9a-fA-F]{2})", fragment):
        return False
    try:
        pointer = unquote(fragment, errors="strict")
    except UnicodeDecodeError:
        return False
    return _JSON_POINTER.fullmatch(pointer) is not None


def _validate_sources(evidences: list[Evidence]) -> None:
    ids: set[str] = set()
    for evidence in evidences:
        if evidence.evidence_id in ids:
            raise ValueError("Duplicate evidence IDs")
        ids.add(evidence.evidence_id)
        if not _valid_source_reference(evidence) or not evidence.claim.strip():
            raise ValueError(f"Evidence {evidence.evidence_id} needs a valid source reference and quote")


@dataclass
class _Analysis:
    facts: dict[str, _Fact]
    relevant: list[Evidence]
    fraud: Fraud
    consistency: Consistency


def _analyze(evidences: list[Evidence]) -> _Analysis:
    _validate_sources(evidences)
    forms = [e for e in evidences if e.source_type == "form" and _FORM_KEYS.intersection(e.attributes)]
    policies = [e for e in evidences if e.source_type == "contract" and _POLICY_KEYS.intersection(e.attributes)]
    facts = {
        "incident_type": _fact(forms, "incident_type", _text),
        "incident_date": _fact(forms, "incident_date", _date),
        "description": _fact(forms, "description", _text),
        "declared_amount": _fact(forms, "declared_amount", _money),
        "policy_id": _fact(policies, "policy_id", _text),
        "effective_from": _fact(policies, "effective_from", _date),
        "effective_to": _fact(policies, "effective_to", _date),
        "coverage": _fact(policies, "coverage", _coverage),
        "deductible_eur": _fact(policies, "deductible_eur", _money),
    }
    collision = facts["incident_type"].value == "collision"
    mechanical = facts["incident_type"].value == "mechanical_failure"
    estimates = [
        e for e in evidences if collision and e.source_type in {"pdf", "image"}
        and {"amount_eur", "estimate_date"}.intersection(e.attributes)
    ]
    facts["amount_eur"] = _fact(estimates, "amount_eur", _money)
    facts["estimate_date"] = _fact(estimates, "estimate_date", _date)
    signals: list[str] = []
    if collision:
        for key in ("incident_date", "declared_amount", "amount_eur"):
            if facts[key].status == "conflicting":
                signals.append(f"Conflicting {key} values in evidence {', '.join(facts[key].ids)}.")
        declared, amount = facts["declared_amount"], facts["amount_eur"]
        if declared.status == amount.status == "established" and declared.value != amount.value:
            signals.append(
                f"Declared amount EUR {declared.value} ({', '.join(declared.ids)}) differs from "
                f"repair estimate EUR {amount.value} ({', '.join(amount.ids)})."
            )
        incident = facts["incident_date"]
        if incident.status == "established":
            for estimate in estimates:
                if "estimate_date" not in estimate.attributes:
                    continue
                try:
                    estimate_date = _date(estimate.attributes["estimate_date"])
                except (ValueError, TypeError):
                    continue
                if estimate_date < incident.value:
                    signals.append(
                        f"Repair estimate dated {estimate_date} ({estimate.evidence_id}) precedes "
                        f"incident {incident.value} ({', '.join(incident.ids)})."
                    )
    required_risk = ("incident_type", "description", "incident_date", "declared_amount", "amount_eur", "estimate_date") if collision else ("incident_type", "description")
    incomplete = not (collision or mechanical) or any(facts[key].status != "established" for key in required_risk)
    relevant = [e for e in forms if {"incident_type", "description"}.intersection(e.attributes)] if mechanical else forms + policies + estimates
    low_quality = any(e.confidence < 0.5 for e in relevant)
    incomplete = incomplete or low_quality
    fraud = Fraud(
        score=min(0.95, 0.8 + 0.1 * (len(signals) - 1)) if signals else 0,
        signals=signals,
        assessment_status="incomplete" if incomplete else "assessed",
    )
    consistency_issues = list(signals)
    consistency_issues.extend(
        f"{key}: {fact.status}." for key, fact in facts.items()
        if fact.status in {"invalid", "conflicting"} and (collision or key in {"incident_type", "description"})
    )
    if incomplete:
        consistency_issues.append("Relevant evidence is incomplete or low confidence; zero signals does not establish low risk.")
    return _Analysis(
        facts, relevant, fraud,
        Consistency(status="inconsistent" if signals else "ambiguous" if incomplete or consistency_issues else "consistent", issues=consistency_issues),
    )


def build_store(claim: ClaimInput, extraction: Extraction, clauses: dict[str, str]) -> EvidenceStore:
    """Aggregate extracted evidence, without importing facts from the raw claim.

    ``claim`` supplies identity only. ``clauses`` is the shared pipeline interface;
    actual clause availability is checked when a decision cites it. The caller
    must pass intake/extraction issues to ``decide``; EvidenceStore has no issues
    field and cannot retain that separate failure boundary.
    """
    analysis = _analyze(extraction.evidences)
    return EvidenceStore(
        claim_id=claim.claim_id, evidences=extraction.evidences,
        fraud=analysis.fraud, consistency=analysis.consistency,
    )


def _evaluate(store: EvidenceStore, clauses: dict[str, str], issues: list[Issue]) -> Decision:
    analysis = _analyze(store.evidences)
    facts, fraud = analysis.facts, analysis.fraud
    incident_type = facts["incident_type"].value
    coverage, route, amount = "undetermined", "human_review", None
    blockers: list[str] = []
    requests: list[str] = []
    citations: list[str] = []
    reasons: list[str] = []

    def require(key: str, label: str, request: str) -> None:
        if facts[key].status != "established":
            blockers.append(f"{label}: {facts[key].status}.")
            if request not in requests:
                requests.append(request)

    for issue in issues:
        if issue.blocking:
            blockers.append(f"Extraction/intake issue {issue.code}: {issue.message}")
            request = "Resolve blocking intake/extraction issues and supply verified evidence."
            if request not in requests:
                requests.append(request)
    if fraud.signals:
        route = "fraud_review"
        citations = ["C-01", "C-04"]
        blockers.append("Supported contradictions must be resolved by a reviewer.")
        requests.append("Provide verified incident dates and itemized repair estimates reconciling the cited contradictions.")
        reasons.extend(fraud.signals)
        reasons.append("These are investigation signals, not proof of fraud.")
    elif incident_type == "mechanical_failure":
        citations = ["C-02"]
        require("description", "Incident description", "Provide a complete incident description.")
        if not blockers and fraud.assessment_status == "assessed":
            coverage, route = "not_covered", "automatic"
            reasons.append("The sourced event is mechanical failure, not an insured collision; unrelated repair estimates are not fraud evidence.")
    elif incident_type == "collision":
        citations = ["C-01"]
        for key, label, request in (
            ("description", "Incident description", "Provide a complete incident description."),
            ("incident_date", "Incident date", "Provide a verified incident date."),
            ("declared_amount", "Declared amount", "Confirm the declared repair amount."),
            ("amount_eur", "Repair estimate amount", "Provide a dated, itemized repair estimate for this collision."),
            ("estimate_date", "Repair estimate date", "Provide a dated, itemized repair estimate for this collision."),
            ("policy_id", "Policy identity", "Provide the applicable policy schedule."),
            ("effective_from", "Policy effective start", "Provide the policy effective dates."),
            ("effective_to", "Policy effective end", "Provide the policy effective dates."),
            ("coverage", "Policy coverage", "Provide the policy coverage schedule."),
            ("deductible_eur", "Policy deductible", "Provide the policy deductible."),
        ):
            require(key, label, request)
        if facts["effective_from"].status == facts["effective_to"].status == "established":
            if facts["effective_from"].value > facts["effective_to"].value:
                blockers.append("Policy effective dates are reversed.")
                requests.append("Provide the corrected policy effective dates.")
        if not blockers and fraud.assessment_status == "assessed":
            if not facts["effective_from"].value <= facts["incident_date"].value <= facts["effective_to"].value:
                coverage, route = "not_covered", "automatic"
                reasons.append("The incident falls outside the sourced policy effective dates.")
            elif "collision_damage" not in facts["coverage"].value:
                coverage, route = "not_covered", "automatic"
                reasons.append("The sourced policy coverage list does not include collision_damage.")
            else:
                coverage, route = "covered", "automatic"
                amount = max(Decimal("0.00"), facts["amount_eur"].value - facts["deductible_eur"].value).quantize(Decimal("0.01"))
                citations.append("C-05")
                reasons.append(f"Collision, policy period and supporting estimate are established; eligible repair amount less deductible is EUR {amount}.")
    else:
        require("incident_type", "Incident type", "Provide a supported incident classification.")
        if not blockers:
            blockers.append("The sourced event is outside the implemented collision/mechanical rules.")
            requests.append("Ask a reviewer to assess the applicable event coverage.")

    if any(e.confidence < 0.5 for e in analysis.relevant):
        blockers.append("Relevant extraction confidence is below the 0.5 heuristic review threshold.")
        requests.append("Verify low-confidence evidence against its source.")
    if fraud.assessment_status == "incomplete" and not fraud.signals:
        blockers.append("Risk assessment is incomplete; numeric zero is not an established low-risk assessment.")
    if blockers and route != "fraud_review":
        coverage, route, amount = "undetermined", "human_review", None
        citations = [item for item in citations if item != "C-05"]
        if "C-03" not in citations:
            citations.append("C-03")
    if not citations:
        citations = ["C-03"]
    if blockers:
        reasons.extend(blockers)
    for clause_id in citations:
        text = clauses.get(clause_id)
        if not isinstance(text, str) or not text.strip():
            raise ValueError(f"Missing clause text: {clause_id}")
        reasons.append(f"{clause_id}: {text.strip()}")
    reasons.append(_HEURISTIC)
    evidence_ids = [e.evidence_id for e in analysis.relevant]
    confidence = min((e.confidence for e in analysis.relevant), default=0.0)
    if route != "automatic":
        confidence *= 0.7
    return Decision(
        claim_id=store.claim_id, coverage_decision=coverage, route=route,
        fraud_score=fraud.score, fraud_assessment_status=fraud.assessment_status,
        fraud_signals=fraud.signals, eligible_amount_eur=amount,
        evidence_citations=evidence_ids, clause_citations=citations,
        confidence=confidence, explanation="\n".join(reasons), blockers=blockers,
        next_evidence_requests=requests, needs_human_review=route != "automatic",
    )


def decide(store: EvidenceStore, clauses: dict[str, str], issues: list[Issue]) -> Decision:
    """Decide from the EvidenceStore alone; never read claims/files or call an API."""
    return _evaluate(store, clauses, issues)


def validate_decision(
    decision: Decision, store: EvidenceStore, clauses: dict[str, str],
    issues: list[Issue] | None = None,
) -> Decision:
    """Require the exact deterministic output for these evidence and issues.

    Pass the same combined intake/extraction issues used by ``decide``. Omitting
    them means no external issues, not permission to accept arbitrary review
    downgrades or prose. Exact recomputation protects explanations, blockers and
    requests as well as citations, routing, risk and monetary conclusions.
    """
    if decision.claim_id != store.claim_id:
        raise ValueError("Decision claim identity does not match EvidenceStore")
    expected = _evaluate(store, clauses, issues if issues is not None else [])
    cited = decision.evidence_citations
    if len(cited) != len(set(cited)) or set(cited) != set(expected.evidence_citations):
        raise ValueError("Decision must cite the relevant supporting evidence IDs, without missing or unrelated evidence")
    for clause_id in decision.clause_citations:
        if not isinstance(clauses.get(clause_id), str) or not clauses[clause_id].strip():
            raise ValueError(f"Missing clause text: {clause_id}")
    changed = [
        field for field in Decision.model_fields
        if getattr(decision, field) != getattr(expected, field)
    ]
    if changed:
        raise ValueError(f"Decision differs from supported deterministic output: {', '.join(changed)}")
    return decision
