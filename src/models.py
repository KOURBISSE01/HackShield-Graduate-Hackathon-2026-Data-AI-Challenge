"""Validated, API-independent contracts for intake, extraction and decision."""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

CoverageDecision = Literal["covered", "not_covered", "undetermined"]
Route = Literal["automatic", "human_review", "fraud_review"]
FraudRisk = Literal["low", "medium", "high", "unknown"]
AssessmentStatus = Literal["complete", "incomplete"]
ConditionState = Literal["established", "not_satisfied", "missing", "conflicting"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Issue(StrictModel):
    code: str
    message: str
    source_ref: str = ""
    blocking: bool = True


class Evidence(StrictModel):
    evidence_id: str = Field(pattern=r"^ev-[a-z0-9-]+$")
    source_type: Literal["form", "image", "pdf", "audio", "contract"]
    source_ref: str = Field(min_length=1)
    claim: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    attributes: dict[str, Any] = Field(default_factory=dict)


class Attachment(StrictModel):
    name: str
    content: bytes = Field(repr=False)
    kind: Literal["txt", "pdf", "image"]
    sha256: str
    replaces: str | None = None


class ClaimInput(StrictModel):
    claim_id: str = Field(min_length=1, max_length=100)
    incident_date: date
    incident_type: str
    description: str = Field(min_length=1, max_length=20000)
    declared_amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    policy: dict[str, Any]
    source_documents: dict[str, Any] = Field(default_factory=dict, repr=False)
    claim_source_ref: str = "claim.json#"
    attachments: list[Attachment] = Field(default_factory=list)
    issues: list[Issue] = Field(default_factory=list)


class Extraction(StrictModel):
    evidences: list[Evidence] = Field(default_factory=list)
    issues: list[Issue] = Field(default_factory=list)
    mode: Literal["local", "live"] = "local"
    usage: list[dict[str, Any]] = Field(default_factory=list)


class Fraud(StrictModel):
    score: float = Field(ge=0, le=1)
    signals: list[str] = Field(default_factory=list)
    status: AssessmentStatus = "complete"


class Consistency(StrictModel):
    status: Literal["consistent", "ambiguous", "inconsistent"]
    issues: list[str] = Field(default_factory=list)


class EvidenceStore(StrictModel):
    """Sourced excerpts only: every evidence reference must resolve in ``sources``."""

    claim_id: str
    domain: Literal["auto"] = "auto"
    evidences: list[Evidence]
    fraud: Fraud
    consistency: Consistency
    sources: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_references(self):
        ids = [item.evidence_id for item in self.evidences]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate evidence IDs")
        for evidence in self.evidences:
            if not self.sources.get(evidence.source_ref, "").strip():
                raise ValueError(f"Unresolved source reference: {evidence.source_ref}")
        return self


class PolicyClause(StrictModel):
    clause_id: str = Field(pattern=r"^C-[0-9]{2}$")
    text: str = Field(min_length=1)
    source_ref: str = Field(min_length=1)


class PolicyFacts(StrictModel):
    policy_id: str = Field(min_length=1)
    product: str = ""
    effective_from: date
    effective_to: date
    coverage: list[str]
    deductible_eur: Decimal = Field(ge=0, decimal_places=2)
    source_ref: str = Field(min_length=1)

    @model_validator(mode="after")
    def validate_period(self):
        if self.effective_from > self.effective_to:
            raise ValueError("effective_from must not be after effective_to")
        return self


class ConditionStatus(StrictModel):
    condition_id: str
    clause_id: str | None
    status: ConditionState
    reason: str
    evidence_ids: list[str] = Field(default_factory=list)
    blocking: bool = False
    evidence_request: str | None = None


class Decision(StrictModel):
    claim_id: str
    coverage: CoverageDecision
    route: Route
    fraud_risk: FraudRisk
    fraud_score: float = Field(ge=0, le=1)
    assessment_status: AssessmentStatus
    fraud_signals: list[str]
    confidence: float = Field(ge=0, le=1)
    citations: list[str]
    cited_evidence_ids: list[str]
    cited_clauses: list[str]
    policy_source_ref: str | None
    clause_sources: dict[str, str]
    eligible_amount_eur: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    conditions: list[ConditionStatus]
    blockers: list[str]
    evidence_requests: list[str]
    next_evidence_request: str | None
    explanation: str
    needs_human_review: bool

    @field_serializer("eligible_amount_eur")
    def serialize_amount(self, value: Decimal | None) -> str | None:
        return None if value is None else f"{value:.2f}"

    @model_validator(mode="after")
    def validate_result(self):
        for values in (self.citations, self.cited_evidence_ids, self.cited_clauses):
            if len(values) != len(set(values)):
                raise ValueError("Citation lists must not contain duplicates")
        if self.needs_human_review != (self.route != "automatic"):
            raise ValueError("needs_human_review must match the decision route")
        if self.route == "automatic" and (
            self.coverage == "undetermined" or self.blockers or self.fraud_risk != "low"
            or self.assessment_status != "complete"
        ):
            raise ValueError("Automatic decisions require established coverage and complete low risk")
        if self.eligible_amount_eur is not None and (
            self.coverage != "covered" or self.route != "automatic"
        ):
            raise ValueError("Only established automatic coverage can include an eligible amount")
        return self


class RunResult(StrictModel):
    store: EvidenceStore
    decision: Decision
    issues: list[Issue]
    mode: Literal["local", "live"]
    usage: list[dict[str, Any]]
    elapsed_seconds: float
    revision: int = 1
    history: list[dict[str, Any]] = Field(default_factory=list)
