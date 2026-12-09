"""Validated boundary between intake, extraction and decision code."""
from datetime import date
from decimal import Decimal
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Issue(StrictModel):
    code: str
    message: str
    source_ref: str = ""
    blocking: bool = True


class Evidence(StrictModel):
    evidence_id: str = Field(pattern=r"^ev-[a-z0-9-]+$")
    source_type: Literal["form", "image", "pdf", "audio", "contract"]
    source_ref: str
    claim: str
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
    assessment_status: Literal["assessed", "incomplete"] = "assessed"


class Consistency(StrictModel):
    status: Literal["consistent", "ambiguous", "inconsistent"]
    issues: list[str] = Field(default_factory=list)


class EvidenceStore(StrictModel):
    claim_id: str
    domain: Literal["auto"] = "auto"
    evidences: list[Evidence]
    fraud: Fraud
    consistency: Consistency

    @model_validator(mode="after")
    def unique_ids(self):
        ids = [e.evidence_id for e in self.evidences]
        if len(ids) != len(set(ids)):
            raise ValueError("Duplicate evidence IDs")
        return self


class Decision(StrictModel):
    claim_id: str
    coverage_decision: Literal["covered", "not_covered", "undetermined"]
    route: Literal["automatic", "human_review", "fraud_review"]
    fraud_score: float = Field(ge=0, le=1)
    fraud_assessment_status: Literal["assessed", "incomplete"]
    fraud_signals: list[str]
    eligible_amount_eur: Decimal | None
    evidence_citations: list[str]
    clause_citations: list[str]
    confidence: float = Field(ge=0, le=1)
    explanation: str
    blockers: list[str] = Field(default_factory=list)
    next_evidence_requests: list[str] = Field(default_factory=list)
    needs_human_review: bool


class RunResult(StrictModel):
    store: EvidenceStore
    decision: Decision
    issues: list[Issue]
    mode: Literal["local", "live"]
    usage: list[dict[str, Any]]
    elapsed_seconds: float
    revision: int = 1
    history: list[dict[str, Any]] = Field(default_factory=list)
