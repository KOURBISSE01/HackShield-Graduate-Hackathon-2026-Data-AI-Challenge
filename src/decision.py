"""Deterministic clause/risk engine for the supplied synthetic contract.

Rules implement C-01..C-05 only. The engine receives an EvidenceStore (verified
excerpts), never raw attachments, the claim file, or an API client. Policy facts
are derived exclusively from verified contract evidence; missing or conflicting
policy facts block automatic decisions instead of being invented.

Risk weights are routing heuristics, never fraud probabilities: one supported
contradiction scores 0.45, two score 0.9. A high score triggers investigation,
never an accusation. Invalid dates or amounts are blocking data-quality issues,
not fraud signals.
"""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
import re
from urllib.parse import unquote

from pydantic import ValidationError

from .models import (
    ConditionState, ConditionStatus, Consistency, Decision, Evidence, EvidenceStore,
    Fraud, Issue, PolicyClause, PolicyFacts,
)

CLAUSE_COVERAGE = "C-01"
CLAUSE_EXCLUSION = "C-02"
CLAUSE_EVIDENCE = "C-03"
CLAUSE_FRAUD = "C-04"
CLAUSE_DEDUCTIBLE = "C-05"

_SOURCE = re.compile(r".+#L([1-9]\d*)(?:-L?([1-9]\d*))?\Z")
_JSON_POINTER = re.compile(r"(?:/(?:[^~]|~[01])*)*\Z")

# Intake/extraction attribute names -> canonical engine facts.
_FIELDS = {"declared_amount": "declared_amount_eur", "description": "incident_description",
           "amount_eur": "estimate_amount_eur"}
_POLICY_FIELDS = ("policy_id", "effective_from", "effective_to", "coverage", "deductible_eur")
_RELEVANT = {"incident_type", "incident_date", "incident_description", "policy_id",
             "declared_amount_eur", "estimate_amount_eur", "estimate_date"}


def _money(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount < 0 or amount != amount.quantize(Decimal("0.01")):
        return None
    return amount


def _day(value):
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


_PARSERS = {"incident_date": _day, "estimate_date": _day, "declared_amount_eur": _money,
            "estimate_amount_eur": _money, "deductible_eur": _money}


def _group(evidences: Sequence[Evidence]) -> dict[str, list[tuple[Evidence, object]]]:
    facts: dict[str, list[tuple[Evidence, object]]] = {}
    for item in evidences:
        for key, value in item.attributes.items():
            facts.setdefault(_FIELDS.get(key, key), []).append((item, value))
    return facts


def _valid_source_reference(evidence: Evidence) -> bool:
    """Structural check only: line ranges for documents, JSON pointers for forms."""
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


def _validate_references(evidences: Sequence[Evidence]) -> None:
    ids: set[str] = set()
    for evidence in evidences:
        if evidence.evidence_id in ids:
            raise ValueError("Duplicate evidence IDs")
        ids.add(evidence.evidence_id)
        if not _valid_source_reference(evidence) or not evidence.claim.strip():
            raise ValueError(f"Evidence {evidence.evidence_id} needs a valid source reference and quote")


def _policy_from_evidence(evidences: Sequence[Evidence]) -> PolicyFacts | None:
    """Derive policy facts only when every required field is verified and unique."""
    contracts = [item for item in evidences if item.source_type == "contract"]
    if not contracts:
        return None
    merged: dict = {}
    for evidence in contracts:
        for field in _POLICY_FIELDS:
            if field not in evidence.attributes:
                return None
            if field in merged and merged[field] != evidence.attributes[field]:
                return None
            merged[field] = evidence.attributes[field]
    try:
        return PolicyFacts(**merged, source_ref=contracts[0].source_ref)
    except ValidationError:
        return None


@dataclass(frozen=True)
class _Assessment:
    facts: dict[str, list[tuple[Evidence, object]]]
    conflicts: list[tuple[str, str, list[Evidence], float]]
    invalid: list[tuple[str, list[Evidence]]]
    consistency: Consistency


def _assess(evidences: Sequence[Evidence]) -> _Assessment:
    """Single source of truth for fact grouping, validity and contradictions."""
    facts = _group(evidences)
    parsed: dict[str, list[object]] = {}
    invalid: list[tuple[str, list[Evidence]]] = []
    for field, pairs in facts.items():
        parser = _PARSERS.get(field)
        if parser is None:
            parsed[field] = [value for _, value in pairs]
            continue
        good, bad = [], []
        for item, raw in pairs:
            value = parser(raw)
            (good if value is not None else bad).append(value if value is not None else item)
        parsed[field] = good
        if bad:
            invalid.append((field, [item for item in bad if isinstance(item, Evidence)]))

    def value(field: str):
        values = parsed.get(field, [])
        return values[0] if values else None

    conflicts: list[tuple[str, str, list[Evidence], float]] = []

    def conflict(key: str, reason: str, items: Sequence[Evidence], weight: float) -> None:
        conflicts.append((key, reason, list(items), weight))

    def items_of(field: str) -> list[Evidence]:
        return [item for item, _ in facts.get(field, [])]

    incident_type = value("incident_type")
    # Policy identity is a data-quality condition, not a fraud signal.
    relevant_fields = {"incident_type", "incident_date"}
    if incident_type == "collision":
        relevant_fields.update({"declared_amount_eur", "estimate_amount_eur", "estimate_date", "damage_consistent"})
    for field in sorted(relevant_fields - {"incident_description"}):
        if len(set(parsed.get(field, []))) > 1:
            conflict(f"conflict-{field}", f"Conflicting values for {field}.", items_of(field), 0.85)

    # Repair evidence is not relevant to establishing a mechanical-failure exclusion.
    if incident_type == "collision":
        declared, estimate = value("declared_amount_eur"), value("estimate_amount_eur")
        incident_date, estimate_date = value("incident_date"), value("estimate_date")
        if declared is not None and estimate is not None and declared != estimate:
            conflict("amount-mismatch", "The declared amount differs from the repair estimate.",
                     items_of("declared_amount_eur") + items_of("estimate_amount_eur"), 0.45)
        if incident_date and estimate_date and estimate_date < incident_date:
            conflict("estimate-predates-incident", "The repair estimate predates the declared incident.",
                     items_of("incident_date") + items_of("estimate_date"), 0.45)
        if value("damage_consistent") is False:
            conflict("damage-mismatch", "The sourced damage observation contradicts the reported event.",
                     items_of("damage_consistent"), 0.85)

    issues = [reason for _, reason, _, _ in conflicts]
    issues.extend(f"Invalid value for {field}." for field, _ in invalid)
    required = ({"incident_type", "incident_description", "incident_date",
                 "declared_amount_eur", "estimate_amount_eur", "estimate_date"}
                if incident_type == "collision" else {"incident_type", "incident_description"})
    missing = [field for field in sorted(required) if not parsed.get(field)]
    # Consistency describes data quality only; contradictions are fraud signals.
    quality_issues = [f"Invalid value for {field}." for field, _ in invalid]
    quality_issues.extend(f"Missing or unusable {field}." for field in missing)
    status = "ambiguous" if quality_issues else "consistent"
    return _Assessment(facts, conflicts, invalid, Consistency(status=status, issues=quality_issues))


def build_store(claim, extraction) -> EvidenceStore:
    """Aggregate verified excerpts; ``claim`` supplies identity only."""
    evidences = list(extraction.evidences)
    _validate_references(evidences)
    assessment = _assess(evidences)
    score = round(min(1.0, sum(weight for _, _, _, weight in assessment.conflicts)), 4)
    sources: dict[str, str] = {}
    for evidence in evidences:
        sources.setdefault(evidence.source_ref, evidence.claim)
    return EvidenceStore(
        claim_id=claim.claim_id, evidences=evidences,
        fraud=Fraud(score=score, signals=[reason for _, reason, _, _ in assessment.conflicts],
                    status="incomplete" if assessment.consistency.status != "consistent" else "complete"),
        consistency=assessment.consistency, sources=sources,
    )


def validate_citations(
    decision: Decision, store: EvidenceStore, available_clauses: Mapping[str, PolicyClause],
) -> None:
    """Reject invented, cross-claim, or inconsistently grouped citations."""
    known = {item.evidence_id for item in store.evidences}
    clauses = set(available_clauses)
    if decision.claim_id != store.claim_id:
        raise ValueError("Decision cites a different claim")
    if set(decision.citations) - (known | clauses):
        raise ValueError("invalid citations: unknown evidence or clause")
    if set(decision.cited_evidence_ids) - known or set(decision.cited_clauses) - clauses:
        raise ValueError("invalid citations: unknown grouped citation")
    if set(decision.citations) != set(decision.cited_evidence_ids) | set(decision.cited_clauses):
        raise ValueError("Citation fields do not agree")
    for condition in decision.conditions:
        if set(condition.evidence_ids) - set(decision.cited_evidence_ids):
            raise ValueError("Condition cites unsupported evidence")
        if condition.clause_id and condition.clause_id not in decision.cited_clauses:
            raise ValueError("Condition cites an unavailable clause")
    expected = {key: available_clauses[key].source_ref for key in decision.cited_clauses}
    if decision.clause_sources != expected:
        raise ValueError("Clause source references do not agree")


def decide(store: EvidenceStore, available_clauses: Mapping[str, PolicyClause],
           issues: Sequence[Issue] = ()) -> Decision:
    """Decide from the EvidenceStore alone; never read claims, files or an API."""
    store = EvidenceStore.model_validate(store.model_dump())
    for key, clause in available_clauses.items():
        if key != clause.clause_id or not clause.text.strip() or not clause.source_ref.strip():
            raise ValueError("Invalid clause registry")
    evidence = store.evidences
    assessment = _assess(evidence)
    facts = assessment.facts
    conditions: list[ConditionStatus] = []
    policy = _policy_from_evidence(evidence)

    parsed: dict[str, list[object]] = {}
    for field, pairs in facts.items():
        parser = _PARSERS.get(field)
        parsed[field] = [parser(raw) if parser else raw for _, raw in pairs]

    def value(field: str):
        values = parsed.get(field, [])
        return values[0] if values else None

    def items_of(field: str) -> list[Evidence]:
        return [item for item, _ in facts.get(field, [])]

    def add(
        key: str, clause: str, status: ConditionState, reason: str,
        items: Sequence[Evidence] = (), *, blocking: bool = False, request: str | None = None,
    ) -> None:
        # C-03 states the evidence requirement: cite it only when evidence is lacking.
        if status == "established" and clause == CLAUSE_EVIDENCE:
            clause = None
        if clause is not None and clause not in available_clauses:
            if not any(item.condition_id == f"clause-{clause}" for item in conditions):
                conditions.append(ConditionStatus(
                    condition_id=f"clause-{clause}", clause_id=None, status="missing",
                    reason=f"Required contract clause {clause} is unavailable.", blocking=True,
                    evidence_request=f"Provide the verified contract clause {clause}.",
                ))
            clause = None
        conditions.append(ConditionStatus(
            condition_id=key, clause_id=clause, status=status, reason=reason,
            evidence_ids=list(dict.fromkeys(item.evidence_id for item in items)),
            blocking=blocking, evidence_request=request,
        ))

    for field, items in assessment.invalid:
        add(f"invalid-{field}", CLAUSE_EVIDENCE, "missing", f"Invalid value for {field}.", items,
            blocking=True, request=f"Provide a valid value for {field}.")

    incident_type = value("incident_type")
    incident_date = value("incident_date")
    description = value("incident_description")
    for field, present, request in (
        ("incident_type", incident_type in {"collision", "mechanical_failure"}, "Provide a supported incident type."),
        ("incident_date", incident_date is not None, "Provide a valid incident date."),
        ("incident_description", description is not None, "Provide an incident description."),
        ("policy_id", policy is not None and value("policy_id") == policy.policy_id,
         "Provide the policy matching the claim's policy ID."),
    ):
        add(field, CLAUSE_EVIDENCE, "established" if present else "missing",
            f"{field} is established." if present else request,
            items_of(field), blocking=not present, request=request if not present else None)
    if policy is None:
        add("policy-facts", CLAUSE_EVIDENCE, "missing",
            "Verified policy facts (period, coverage, deductible) are unavailable.", blocking=True,
            request="Provide the applicable policy schedule.")

    potential_coverage = "undetermined"
    in_period = (policy is not None and incident_date is not None
                 and policy.effective_from <= incident_date <= policy.effective_to)
    if incident_type == "mechanical_failure":
        potential_coverage = "not_covered"
        add("mechanical-exclusion", CLAUSE_EXCLUSION, "not_satisfied",
            "Mechanical failure without an insured collision is excluded.", items_of("incident_type"))
    elif incident_type == "collision" and incident_date:
        covered_event = policy is not None and "collision_damage" in policy.coverage
        add("coverage-period", CLAUSE_COVERAGE, "established" if in_period else "not_satisfied",
            "The incident is within the policy period." if in_period else "The incident is outside the policy period.",
            items_of("incident_date"))
        add("covered-event", CLAUSE_COVERAGE, "established" if covered_event else "not_satisfied",
            "The policy includes collision damage." if covered_event else "The policy does not include collision damage.",
            items_of("incident_type"))
        potential_coverage = "covered" if in_period and covered_event else "not_covered"

    if potential_coverage == "covered":
        for field, request in (
            ("declared_amount_eur", "Provide the declared claim amount."),
            ("estimate_amount_eur", "Provide a repair estimate amount."),
            ("estimate_date", "Provide the repair estimate date."),
        ):
            present = value(field) is not None
            # A form's claimed amount cannot substitute for an independent repair document.
            if field.startswith("estimate_"):
                present = present and all(item.source_type == "pdf" for item in items_of(field))
            add(field, CLAUSE_EVIDENCE, "established" if present else "missing",
                f"{field} is established." if present else request, items_of(field),
                blocking=not present, request=request if not present else None)

    if potential_coverage == "covered" and CLAUSE_DEDUCTIBLE not in available_clauses:
        # Surface an unavailable deductible clause as a blocker without citing it.
        add("deductible-clause", CLAUSE_DEDUCTIBLE, "missing",
            "The deductible clause is unavailable.", blocking=True,
            request="Provide the verified contract clause C-05.")

    signals: list[str] = []
    weights: list[float] = []
    for key, reason, items, weight in assessment.conflicts:
        signals.append(reason)
        weights.append(weight)
        add(key, CLAUSE_FRAUD, "conflicting", reason, items, blocking=True,
            request="Provide verified corrections resolving the conflicting dates, amounts, or event facts.")

    for index, error in enumerate(issue for issue in issues if issue.blocking):
        add(f"pipeline-{index}", CLAUSE_EVIDENCE, "missing", f"{error.code}: {error.message}", blocking=True,
            request="Resolve the input/extraction failure and supply verified evidence.")
    if store.consistency.status != "consistent" or store.consistency.issues:
        add("upstream-consistency", CLAUSE_EVIDENCE, "conflicting", "Unresolved upstream consistency issues.",
            blocking=True, request="Resolve the recorded consistency issues with supporting documents.")

    relevant = [item for item in evidence if _RELEVANT.intersection(_group([item]))]
    if any(item.confidence < 0.8 for item in relevant):
        add("confidence", CLAUSE_EVIDENCE, "missing", "Relevant evidence confidence is below 0.8.",
            [item for item in relevant if item.confidence < 0.8], blocking=True,
            request="Provide clearer evidence or a human-verified extraction.")

    score = round(min(1.0, sum(weights)), 4)
    if score >= 0.4:
        add("risk-review", CLAUSE_FRAUD, "conflicting", "Supported risk signals require human investigation.",
            blocking=True, request="Request human verification of the cited risk signals.")
    incomplete = any(item.status == "missing" and item.blocking for item in conditions)
    incomplete = (incomplete or assessment.consistency.status != "consistent"
                  or bool(assessment.consistency.issues)
                  or store.consistency.status != "consistent" or bool(store.consistency.issues))
    risk = "high" if score >= 0.8 else "unknown" if incomplete else "medium" if score >= 0.4 else "low"
    blockers = list(dict.fromkeys(item.reason for item in conditions if item.blocking))
    route = ("fraud_review" if risk == "high"
             else "human_review" if blockers or potential_coverage == "undetermined" else "automatic")
    coverage = potential_coverage if route == "automatic" else "undetermined"
    amount = None
    if coverage == "covered":
        add("deductible", CLAUSE_DEDUCTIBLE, "established",
            f"The policy deductible is EUR {policy.deductible_eur}.")
        amount = max(Decimal("0.00"), value("estimate_amount_eur") - policy.deductible_eur)
        explanation = (f"Collision covered. Eligible amount: EUR {value('estimate_amount_eur')} less "
                       f"deductible EUR {policy.deductible_eur}, floored at zero.")
    elif coverage == "not_covered":
        explanation = "Coverage is excluded or its policy conditions are not satisfied; see the cited conditions."
    elif route == "fraud_review":
        explanation = ("Supported risk signals require investigation, not an accusation or proof of fraud. "
                       "No automatic coverage decision.")
    else:
        explanation = "Coverage remains undetermined pending human review of the listed blockers."
    evidence_ids = list(dict.fromkeys(key for item in conditions for key in item.evidence_ids))
    clause_ids = list(dict.fromkeys(item.clause_id for item in conditions if item.clause_id))
    requests = list(dict.fromkeys(item.evidence_request for item in conditions if item.blocking and item.evidence_request))
    confidence = min((item.confidence for item in evidence if item.evidence_id in evidence_ids), default=0)
    result = Decision(
        claim_id=store.claim_id, coverage=coverage, route=route, fraud_risk=risk, fraud_score=score,
        assessment_status="incomplete" if incomplete else "complete",
        fraud_signals=list(dict.fromkeys(signals)), confidence=confidence,
        citations=evidence_ids + clause_ids, cited_evidence_ids=evidence_ids, cited_clauses=clause_ids,
        policy_source_ref=policy.source_ref if policy else None,
        clause_sources={key: available_clauses[key].source_ref for key in clause_ids},
        eligible_amount_eur=amount, conditions=conditions, blockers=blockers,
        evidence_requests=requests, next_evidence_request=requests[0] if requests else None,
        explanation=explanation, needs_human_review=route != "automatic",
    )
    validate_citations(result, store, available_clauses)
    return result


def validate_decision(
    decision: Decision, store: EvidenceStore, available_clauses: Mapping[str, PolicyClause],
    issues: Sequence[Issue] = (),
) -> Decision:
    """Require the exact deterministic output for these evidence and issues.

    Exact recomputation protects explanations, blockers and requests as well as
    citations, routing, risk and monetary conclusions.
    """
    if decision.claim_id != store.claim_id:
        raise ValueError("Decision claim identity does not match EvidenceStore")
    expected = decide(store, available_clauses, issues)
    validate_citations(decision, store, available_clauses)
    changed = [field for field in Decision.model_fields if getattr(decision, field) != getattr(expected, field)]
    if changed:
        raise ValueError(f"Decision differs from supported deterministic output: {', '.join(changed)}")
    return decision
