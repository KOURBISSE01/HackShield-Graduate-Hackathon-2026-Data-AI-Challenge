"""Streamlit surface for explicit, traceable synthetic-claim assessments."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import streamlit as st

from src.intake import (MAX_JSON_BYTES, IntakeError, from_uploads, load_cases,
                         make_attachment, merge_revision_attachments)
from src.models import ClaimInput, RunResult
from src.pipeline import load_clauses, render_letter, run_claim


ROOT = Path(__file__).resolve().parent / "data"
ATTACHMENT_TYPES = ["txt", "pdf", "png", "jpg", "jpeg", "svg"]


def _error_message(error: Exception) -> str:
    message = str(error)
    for name in ("LLM_API_KEY", "OPENAI_API_KEY"):
        secret = os.environ.get(name)
        if secret:
            message = message.replace(secret, "[redacted]")
    return f"{type(error).__name__}: {message}"


def _reset(context: tuple) -> None:
    for key in list(st.session_state):
        if key.startswith("revision_files_") or key in {"revision_action", "replacement_target"}:
            del st.session_state[key]
    st.session_state.update(
        vc_context=context,
        vc_claim=None,
        vc_result=None,
        vc_history=[],
        vc_revision=0,
        vc_error=None,
        vc_download_json=None,
        vc_download_letter=None,
    )


def _assess(claim: ClaimInput, mode: str, previous: RunResult | None) -> None:
    st.session_state.vc_error = None
    # Failed attempts leave the last successful claim and history intact;
    # selected upload files remain available to retry explicitly.
    try:
        with st.spinner("Extracting evidence and evaluating policy conditions…"):
            result = run_claim(claim, mode=mode, previous=previous)
            letter = render_letter(result)
            result_json = result.model_dump_json(indent=2)
    except Exception as error:
        st.session_state.vc_error = _error_message(error)
        return
    st.session_state.vc_claim = claim
    st.session_state.vc_result = result
    st.session_state.vc_revision = result.revision
    st.session_state.vc_history = [*st.session_state.vc_history, result]
    st.session_state.vc_download_json = result_json
    st.session_state.vc_download_letter = letter


def _lines(title: str, values: list[str], empty: str) -> None:
    st.subheader(title)
    if not values:
        st.caption(empty)
    for value in values:
        st.text(value)

def _banner(css_class: str, message: str) -> None:
    """Single-line status banner; keeps metric values machine-readable."""
    st.markdown(f'<div class="banner {css_class}">{message}</div>', unsafe_allow_html=True)


def _clause_texts() -> dict[str, str]:
    """Clause bodies loaded once per session for citation previews."""
    if "vc_clause_texts" not in st.session_state:
        try:
            registry = load_clauses()
            st.session_state.vc_clause_texts = {k: v.text for k, v in registry.items()}
        except Exception:
            st.session_state.vc_clause_texts = {}
    return st.session_state.vc_clause_texts


def _show_claim(claim: ClaimInput) -> None:
    st.subheader("Loaded claim")
    st.text(f"Claim: {claim.claim_id}")
    st.caption("All original attachments are retained; replacement links reference their SHA-256.")
    with st.expander("Claim form and policy inputs"):
        st.json(claim.model_dump(mode="json", exclude={"attachments"}))
    if claim.attachments:
        st.dataframe(
            [
                {"name": a.name, "type": a.kind, "sha256": a.sha256,
                 "replaces": a.replaces or "", "bytes": len(a.content)}
                for a in claim.attachments
            ],
            hide_index=True,
            width="stretch",
        )
    else:
        st.warning("No attachments loaded. Necessary evidence may remain missing.")
    for issue in claim.issues:
        st.text(f"Intake issue [{issue.code}]: {issue.message} | source: {issue.source_ref}")


def _show_result(result: RunResult) -> None:
    decision = result.decision
    st.header("Assessment result")
    st.caption(f"Revision {result.revision} · extraction mode: {result.mode} · {result.elapsed_seconds:.2f} s")
    if st.session_state.vc_error:
        st.warning("Latest attempt failed. The result below is the last successful assessment, not the failed attempt.")
    if decision.route == "fraud_review":
        _banner("banner-warning", f"🔎 Fraud review required — risk {decision.fraud_risk} "
                f"(score {decision.fraud_score:.2f}). Signals require investigation; "
                "they are not a finding of fraud.")
    elif decision.route == "human_review":
        _banner("banner-warning",
                "👤 Human review required — the claim cannot be decided automatically.")
    elif decision.coverage == "covered":
        _banner("banner-success",
                "🟢 Covered — decided automatically from the validated evidence.")
    elif decision.coverage == "not_covered":
        _banner("banner-error",
                "🔴 Not covered — an exclusion or policy condition applies.")
    columns = st.columns(4)
    columns[0].metric("Coverage", decision.coverage)
    columns[1].metric("Route", decision.route)
    columns[2].metric(
        "Fraud signal score",
        "Unknown" if decision.assessment_status == "incomplete" else f"{decision.fraud_score:.2f}",
        help="Heuristic signal strength. Not a calibrated probability and not a finding of fraud.",
    )
    columns[3].metric(
        "Eligible amount (EUR)",
        "Not established" if decision.eligible_amount_eur is None else f"{decision.eligible_amount_eur:.2f}",
    )
    st.caption("Fraud scores are heuristic signals, not calibrated probabilities or findings of fraud.")
    st.text(f"Fraud assessment: {decision.assessment_status} | decision confidence: {decision.confidence:.2f}")
    st.text(f"Human review required: {'yes' if decision.needs_human_review else 'no'}")
    st.text(decision.explanation)
    _lines("Risk signals", decision.fraud_signals, "No supported risk signals reported.")
    _lines("Blockers", decision.blockers, "No decision blockers reported.")
    _lines("Next evidence requests", decision.evidence_requests, "No further evidence requested.")
    st.subheader("Evidence and source references")
    _lines("Evidence citations", decision.cited_evidence_ids, "No evidence citations returned.")
    for evidence in result.store.evidences:
        with st.expander(f"Evidence {evidence.evidence_id}"):
            st.text(f"Source type: {evidence.source_type}")
            st.text(f"Source reference: {evidence.source_ref}")
            st.text(evidence.claim)
            st.text(f"Extraction confidence: {evidence.confidence:.2f}")
            st.json(evidence.attributes)
    st.subheader("Policy clause citations")
    clause_texts = _clause_texts()
    if not decision.cited_clauses:
        st.caption("No policy clause citations returned.")
    for clause in decision.cited_clauses:
        with st.expander(f"Clause {clause}"):
            st.caption(decision.clause_sources.get(clause, "source not recorded"))
            st.text(clause_texts.get(clause, "Clause text unavailable."))
    if decision.policy_source_ref:
        st.caption(f"Policy facts source: {decision.policy_source_ref}")
    if decision.conditions:
        with st.expander(f"Condition audit trail ({len(decision.conditions)})"):
            st.dataframe(
                [
                    {"condition": c.condition_id, "clause": c.clause_id or "—",
                     "status": c.status, "blocking": c.blocking, "reason": c.reason}
                    for c in decision.conditions
                ],
                hide_index=True, width="stretch",
            )
    st.subheader("Consistency and extraction issues")
    st.text(f"Consistency: {result.store.consistency.status}")
    for issue in result.store.consistency.issues:
        st.text(issue)
    for issue in result.issues:
        st.text(f"{'Blocking' if issue.blocking else 'Advisory'} [{issue.code}]: {issue.message} | source: {issue.source_ref}")
    if not result.issues:
        st.caption("No pipeline issues reported.")
    with st.expander("Extraction usage / provenance"):
        st.json({"mode": result.mode, "usage": result.usage})
    st.subheader("Downloads")
    st.download_button(
        "Download result JSON", st.session_state.vc_download_json,
        file_name=f"assessment-revision-{result.revision}.json", mime="application/json",
        key="download_json",
    )
    st.download_button(
        "Download templated letter", st.session_state.vc_download_letter,
        file_name=f"letter-revision-{result.revision}.txt", mime="text/plain",
        key="download_letter",
    )
    with st.expander("Templated letter preview"):
        st.text(st.session_state.vc_download_letter)


def main() -> None:
    st.set_page_config(page_title="VeriClaim · synthetic claim review", layout="wide")
    # Inject cohesive CSS system
    st.markdown("""
    <style>
        /* Status banners - semantic colors */
        .banner {
            border-radius: 4px;
            padding: 10px 14px;
            margin: 4px 0 12px 0;
            font-weight: 500;
        }
        .banner-success {
            border-left: 4px solid #15803d;
            background: #f0fdf4;
            color: #15803d;
        }
        .banner-warning {
            border-left: 4px solid #b45309;
            background: #fffbeb;
            color: #b45309;
        }
        .banner-error {
            border-left: 4px solid #b91c1c;
            background: #fef2f2;
            color: #b91c1c;
        }
        
        /* Source links */
        .source-link {
            color: #0366d6;
            text-decoration: none;
            font-family: 'SF Mono', Monaco, 'Cascadia Code', 'Roboto Mono', monospace;
            font-size: 0.9em;
        }
        .source-link:hover {
            text-decoration: underline;
        }
        
        /* Clause expanders */
        .stExpander {
            border: 1px solid #d0d7de;
            border-radius: 6px;
        }
        
        /* Evidence cards */
        .evidence-card {
            background: #f6f8fa;
            border-left: 3px solid #0366d6;
            padding: 12px;
            border-radius: 4px;
            margin: 8px 0;
        }
        
        /* Tables */
        .stDataFrame {
            border-radius: 6px;
            overflow: hidden;
        }
        
        /* Metrics */
        [data-testid="stMetricValue"] {
            font-size: 1.5rem;
            font-weight: 600;
        }
    </style>
    """, unsafe_allow_html=True)
    

    st.title("VeriClaim · evidence-led claim review")
    st.info("Synthetic demonstration data only. Local extraction is deterministic, not live GPT or image recognition. Live mode is a separate, explicitly configured API path.")
    source = st.radio("Claim input", ["Synthetic fixture", "Upload claim JSON"], key="claim_source")
    mode = st.radio("Extraction mode", ["local", "live"], key="extraction_mode",
                    help="local: deterministic native-text parsing, no network. "
                         "live: OpenAI-compatible Responses API, billed, requires server-side configuration.")
    live_ready = bool(os.environ.get("LLM_API_KEY") and os.environ.get("LLM_MODEL"))
    if mode == "live":
        st.caption("Live mode requires server-side LLM_API_KEY and LLM_MODEL plus API_BUDGET_USD, API_INPUT_USD_PER_MILLION and API_OUTPUT_USD_PER_MILLION. No key is entered or displayed here. Live calls may incur cost; no silent local fallback is used.")
        if not live_ready:
            st.warning("Live extraction unavailable: configure the server key and model before running.")
        else:
            st.caption("Live mode is billed and its output depends on the configured provider. "
                       "It is not exercised during the offline demonstration; every reported "
                       "metric in this repository comes from local deterministic extraction.")

    selected = None
    uploaded_json = None
    uploaded_files = []
    if source == "Synthetic fixture":
        try:
            cases = load_cases(ROOT)
        except Exception as error:
            st.error(f"Unable to load fixture inputs: {_error_message(error)}")
            return
        if not cases:
            st.error("No synthetic fixtures are available.")
            return
        case_ids = [claim.claim_id for claim in cases]
        case_id = st.selectbox("Synthetic case", case_ids, key="fixture_case")
        selected = next(claim for claim in cases if claim.claim_id == case_id)
        context = (source, case_id, mode)
    else:
        st.caption("Upload one claim object using the supplied fixture JSON format: claim_id, policy_id, incident (date, type, description), and estimated_amount_eur. An embedded policy object may replace policy_id. Attach documents separately; attachment paths in JSON are not uploaded files.")
        uploaded_json = st.file_uploader("Claim JSON", type=["json"], key="claim_json")
        uploaded_files = st.file_uploader("Claim attachments (TXT, PDF or images)", type=ATTACHMENT_TYPES, accept_multiple_files=True, key="claim_attachments")
        context = (
            source, mode,
            hashlib.sha256(uploaded_json.getvalue()).hexdigest() if uploaded_json else None,
            tuple((file.name, hashlib.sha256(file.getvalue()).hexdigest()) for file in uploaded_files),
        )
    if st.session_state.get("vc_context") != context:
        _reset(context)
        if selected is not None:
            st.session_state.vc_claim = selected.model_copy(deep=True)

    if source == "Upload claim JSON" and st.button("Load uploaded claim", key="load_claim", disabled=uploaded_json is None):
        try:
            raw_json = uploaded_json.getvalue()
            if len(raw_json) > MAX_JSON_BYTES:
                raise IntakeError("Claim JSON exceeds 1 MiB")
            raw = json.loads(raw_json)
            if not isinstance(raw, dict):
                raise ValueError("Claim JSON must contain one object, not a list.")
            claim = from_uploads(raw, [(file.name, file.getvalue()) for file in uploaded_files], ROOT)
        except Exception as error:
            st.session_state.vc_error = _error_message(error)
        else:
            _reset(context)
            st.session_state.vc_claim = claim

    claim = st.session_state.vc_claim
    if claim is not None:
        _show_claim(claim)
    previous = st.session_state.vc_result
    can_run = claim is not None and (mode != "live" or live_ready)
    if st.button("Run assessment", key="run_assessment", disabled=not can_run or previous is not None):
        _assess(claim, mode, previous=None)

    # Outcome first: the decision is what the reviewer came for.
    if st.session_state.vc_error:
        st.error(f"Attempt failed; no fallback assessment was produced. {st.session_state.vc_error}")
    result = st.session_state.vc_result
    if result is not None:
        _show_result(result)

    # Reassessment can also rerun unchanged evidence; additions and replacements
    # are applied only on this explicit button press, never during widget reruns.
    if result is not None:
        previous = st.session_state.vc_result
        st.header("Reassessment")
        st.caption("Add a document or replace an attachment, then reassess. Originals are retained and contradictions persist.")
        revision_files = st.file_uploader(
            "Additional / replacement attachments", type=ATTACHMENT_TYPES,
            accept_multiple_files=True, key=f"revision_files_{st.session_state.vc_revision}",
        )
        action = st.radio("Document action", ["Add supporting evidence", "Replace an attachment"], key="revision_action")
        replaces = None
        if action == "Replace an attachment":
            attachments = st.session_state.vc_claim.attachments
            replaced = {attachment.replaces for attachment in attachments if attachment.replaces}
            by_hash = {attachment.sha256: attachment.name for attachment in attachments if attachment.sha256 not in replaced}
            if by_hash:
                replaces = st.selectbox(
                    "Current attachment to replace", list(by_hash),
                    format_func=lambda value: f"{by_hash[value]} · {value}",
                    key="replacement_target",
                )
            else:
                st.warning("There are no original attachments to replace.")
            if len(revision_files) != 1:
                st.caption("Choose exactly one replacement file. Other documents can be added in a separate reassessment.")
        replacement_ready = action != "Replace an attachment" or (replaces is not None and len(revision_files) == 1)
        if st.button("Reassess claim", key="reassess", disabled=not can_run or not replacement_ready):
            try:
                additions = [make_attachment(file.name, file.getvalue(), replaces=replaces) for file in revision_files]
                current = st.session_state.vc_claim
                # Explicit button press: a repeated name is rejected, never a silent no-op.
                updated = merge_revision_attachments(current, additions)
            except Exception as error:
                st.session_state.vc_error = _error_message(error)
            else:
                _assess(updated, mode, previous=previous)
                # Rerun either way: success refreshes the revision-specific upload
                # widget (and prevents double submission), failure surfaces the
                # message at the top of the page instead of below the button.
                st.rerun()
        st.subheader("Assessment history · before / after")
        st.dataframe(
            [
                {"revision": item.revision, "mode": item.mode,
                 "coverage": item.decision.coverage, "route": item.decision.route,
                 "fraud_assessment": item.decision.assessment_status,
                 "fraud_score": f"{item.decision.fraud_score:.2f}" if item.decision.assessment_status == "complete" else "unknown",
                 "eligible_amount_eur": (f"{item.decision.eligible_amount_eur:.2f}"
                                         if item.decision.eligible_amount_eur is not None else "not established"),
                 "blockers": "; ".join(item.decision.blockers)}
                for item in st.session_state.vc_history
            ],
            hide_index=True,
            width="stretch",
        )
        with st.expander("Pipeline revision history"):
            st.json(result.history)

main()
