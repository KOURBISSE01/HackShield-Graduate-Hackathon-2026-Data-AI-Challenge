"""Deterministic application orchestration, revision history and safe output."""
import re
import time
from pathlib import Path
from dotenv import load_dotenv
from src.decision import build_store, decide, validate_decision
from src.extraction import extract_claim, validate_provenance
from src.models import ClaimInput, Issue, RunResult

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def load_clauses(path: Path | None = None) -> dict[str, str]:
    path = path or ROOT / "data/synthetic-dataset/contracts/auto-policy-synthetic.md"
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"^## Clause (C-\d+) - ", text, flags=re.MULTILINE)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts), 2)}


def run_claim(claim: ClaimInput, mode: str = "local", previous: RunResult | None = None, *, api=None) -> RunResult:
    start = time.perf_counter()
    if previous is not None and previous.store.claim_id != claim.claim_id:
        raise ValueError("Cannot mix histories of different claims")
    known = {a.sha256 for a in claim.attachments}
    for a in claim.attachments:
        if a.replaces and (a.replaces not in known or a.replaces == a.sha256):
            raise ValueError("Replacement must reference a different retained original attachment")
    # Reject replacement cycles and branching replacements; chain is append-only.
    links = {}
    for a in claim.attachments:
        if a.replaces:
            if a.replaces in links:
                raise ValueError("Only one replacement per original; replace latest revision instead")
            links[a.replaces] = a.sha256
    for original in links:
        seen = set()
        current = original
        while current in links:
            if current in seen:
                raise ValueError("Replacement cycle")
            seen.add(current)
            current = links[current]
    extraction = extract_claim(claim, mode, api)
    present = {a.name for a in claim.attachments}
    issues = [i for i in claim.issues if not (i.code == "missing_document" and i.source_ref in present)]
    issues += extraction.issues
    if previous is not None:
        historical_documents = []
        for evidence in previous.store.evidences:
            if evidence.source_type != "pdf":
                continue
            try:
                validate_provenance(claim, [evidence])
            except ValueError:
                issues.append(Issue(code="invalid_provenance", message=f"Historical evidence {evidence.evidence_id} does not resolve to retained sources", source_ref=evidence.source_ref))
            else:
                historical_documents.append(evidence)
        prior_issues = list(previous.store.consistency.issues) if previous.store.consistency.status == "inconsistent" else []
        prior_issues += [i.message for i in previous.issues if i.code == "unresolved_contradiction"]
        for message in dict.fromkeys(prior_issues):
            issues.append(Issue(code="unresolved_contradiction", message=message))
        if prior_issues:
            current_ids = {e.evidence_id for e in extraction.evidences}
            extraction.evidences.extend(e for e in historical_documents
                                       if e.evidence_id not in current_ids)
    # Includes historical evidence: a previous result is not a trusted source.
    verified = []
    for evidence in extraction.evidences:
        try:
            validate_provenance(claim, [evidence])
        except ValueError:
            issues.append(Issue(code="invalid_provenance", message=f"Evidence {evidence.evidence_id} does not resolve to retained sources", source_ref=evidence.source_ref))
        else:
            verified.append(evidence)
    extraction.evidences = verified
    clauses = load_clauses()
    store = build_store(claim, extraction, clauses)
    decision = decide(store, clauses, issues)
    validate_decision(decision, store, clauses, issues=issues)
    history = [] if previous is None else previous.history + [{
        "revision": previous.revision, "store": previous.store.model_dump(mode="json"),
        "decision": previous.decision.model_dump(mode="json"),
        "issues": [i.model_dump() for i in previous.issues], "mode": previous.mode,
    }]
    return RunResult(store=store, decision=decision, issues=issues, mode=mode,
                     usage=extraction.usage, elapsed_seconds=time.perf_counter() - start,
                     revision=1 if previous is None else previous.revision + 1, history=history)


def render_letter(result: RunResult) -> str:
    d = result.decision
    amount = "Non déterminé" if d.eligible_amount_eur is None else f"{d.eligible_amount_eur:.2f} EUR"
    return ("PROJET DE LETTRE — DONNÉES SYNTHÉTIQUES — À VALIDER\n\n"
            f"Dossier : {d.claim_id}\nDécision : {d.coverage_decision}\nOrientation : {d.route}\n"
            f"Montant admissible après franchise : {amount}\n\n{d.explanation}\n\n"
            f"Preuves : {', '.join(d.evidence_citations)}\nClauses : {', '.join(d.clause_citations)}\n"
            "Ce résultat est un prototype de tri. Un signal de risque ne constitue pas une preuve de fraude.\n")
