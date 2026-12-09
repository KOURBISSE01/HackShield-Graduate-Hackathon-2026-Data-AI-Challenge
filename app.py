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
    st.caption(f"Revision {result.revision} · {result.mode} extraction · {result.elapsed_seconds:.2f} s · "
               f"Confidence {decision.confidence:.2f} · Human review {'required' if decision.needs_human_review else 'not required'}")
    st.markdown(f"**Decision rationale**  \n{decision.explanation}")
    with st.expander("Risk signals, blockers and requested evidence", expanded=bool(decision.blockers)):
        detail_cols = st.columns(3)
        with detail_cols[0]:
            _lines("Risk signals", decision.fraud_signals, "No supported risk signals.")
        with detail_cols[1]:
            _lines("Blockers", decision.blockers, "No decision blockers.")
        with detail_cols[2]:
            _lines("Evidence requested", decision.evidence_requests, "No further evidence requested.")
    with st.expander("Evidence and source references"):
        _lines("Evidence citations", decision.cited_evidence_ids, "No evidence citations returned.")
        for evidence in result.store.evidences:
            with st.expander(f"Evidence {evidence.evidence_id}"):
                st.text(f"Source type: {evidence.source_type}")
                st.text(f"Source reference: {evidence.source_ref}")
                st.text(evidence.claim)
                st.text(f"Extraction confidence: {evidence.confidence:.2f}")
                st.json(evidence.attributes)
    with st.expander("Policy clause citations"):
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
        with st.expander(f"Condition audit trail · {len(decision.conditions)}"):
            st.dataframe(
                [
                    {"condition": c.condition_id, "clause": c.clause_id or "—",
                     "status": c.status, "blocking": c.blocking, "reason": c.reason}
                    for c in decision.conditions
                ],
                hide_index=True, width="stretch",
            )
    with st.expander("Consistency and extraction issues"):
        st.text(f"Consistency: {result.store.consistency.status}")
        for issue in result.store.consistency.issues:
            st.text(issue)
        for issue in result.issues:
            st.text(f"{'Blocking' if issue.blocking else 'Advisory'} [{issue.code}]: {issue.message} | source: {issue.source_ref}")
        if not result.issues:
            st.caption("No pipeline issues reported.")
    with st.expander("Extraction usage / provenance"):
        st.json({"mode": result.mode, "usage": result.usage})
    with st.expander("Downloads and letter preview"):
        download_cols = st.columns(2)
        download_cols[0].download_button(
            "Download result JSON", st.session_state.vc_download_json,
            file_name=f"assessment-revision-{result.revision}.json", mime="application/json",
            key="download_json", width="stretch",
        )
        download_cols[1].download_button(
            "Download templated letter", st.session_state.vc_download_letter,
            file_name=f"letter-revision-{result.revision}.txt", mime="text/plain",
            key="download_letter", width="stretch",
        )
        with st.expander("Templated letter preview"):
            st.text(st.session_state.vc_download_letter)


def main() -> None:
    st.set_page_config(page_title="VeriClaim · synthetic claim review", layout="wide")
    st.markdown("""
    <style>
        :root {
            --vc-ink: #14283f;
            --vc-muted: #60758c;
            --vc-border: #dce5ee;
            --vc-accent: #176b87;
            --vc-surface: #ffffff;
            --vc-page: #f4f7fb;
            --vc-success: #177245;
            --vc-success-bg: #eef8f2;
            --vc-warning: #92520c;
            --vc-warning-bg: #fff7e9;
            --vc-danger: #a7353a;
            --vc-danger-bg: #fff1f1;
        }
        [data-testid="stAppViewContainer"] { background: var(--vc-page); }
        [data-testid="stHeader"] { background: transparent; }
        .main .block-container { max-width: 1240px; padding: 2rem 2rem 4rem; }
        h1, h2, h3 { color: var(--vc-ink); letter-spacing: -0.025em; }
        p, label, [data-testid="stMarkdownContainer"] { color: var(--vc-ink); }
        .vc-brand {
            display: flex; align-items: center; gap: 16px;
            padding: 24px 28px; margin: 0 0 22px;
            background: linear-gradient(120deg, #102b46 0%, #174d68 68%, #176b87 100%);
            border: 1px solid #244e68; border-radius: 18px;
            box-shadow: 0 12px 30px rgba(20, 40, 63, .12);
            color: #fff;
        }
        .vc-brand-mark {
            display: grid; place-items: center; flex: 0 0 48px; height: 48px;
            border-radius: 14px; background: rgba(255,255,255,.13);
            color: #fff; font-size: 24px; font-weight: 750;
        }
        .vc-brand-copy { flex: 1; }
        .vc-eyebrow { margin: 0 0 4px; color: #b8dce8 !important; font-size: 11px;
            font-weight: 750; letter-spacing: .14em; text-transform: uppercase; }
        .vc-brand h1 { margin: 0; color: #fff; font-size: clamp(24px, 3vw, 34px); line-height: 1.15; }
        .vc-brand-subtitle { margin: 6px 0 0; color: #d7e8ef !important; font-size: 14px; }
        .vc-badge { padding: 8px 12px; border: 1px solid rgba(255,255,255,.25);
            border-radius: 999px; color: #e6f5f8; font-size: 12px; font-weight: 650; white-space: nowrap; }
        .vc-section-label { color: var(--vc-accent) !important; font-size: 11px;
            font-weight: 750; letter-spacing: .13em; text-transform: uppercase; margin-bottom: 4px; }
        [data-testid="stVerticalBlockBorderWrapper"] {
            border-color: var(--vc-border); border-radius: 14px; background: var(--vc-surface);
            box-shadow: 0 2px 8px rgba(20,40,63,.035);
        }
        [data-testid="stMetric"] { padding: 14px 16px; background: #f8fafc;
            border: 1px solid var(--vc-border); border-radius: 12px; }
        [data-testid="stMetricLabel"] { color: var(--vc-muted); font-size: 12px; font-weight: 650; }
        [data-testid="stMetricValue"] { color: var(--vc-ink); font-size: clamp(19px, 2vw, 27px); font-weight: 720; }
        .banner { border-radius: 10px; padding: 13px 16px; margin: 8px 0 16px;
            font-weight: 600; border: 1px solid transparent; }
        .banner-success { border-left: 4px solid var(--vc-success); background: var(--vc-success-bg); color: var(--vc-success); }
        .banner-warning { border-left: 4px solid var(--vc-warning); background: var(--vc-warning-bg); color: var(--vc-warning); }
        .banner-error { border-left: 4px solid var(--vc-danger); background: var(--vc-danger-bg); color: var(--vc-danger); }
        [data-testid="stExpander"] { border: 1px solid var(--vc-border); border-radius: 10px; background: #fff; }
        [data-testid="stDataFrame"] { border: 1px solid var(--vc-border); border-radius: 10px; overflow: hidden; }
        [data-testid="stFileUploader"] section { border-radius: 12px; }
        .source-link { color: var(--vc-accent); text-decoration: none;
            font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .9em; }
        .source-link:hover { text-decoration: underline; }
        .stButton > button[kind="primary"] { border-radius: 10px; font-weight: 700; min-height: 44px; }
        div[data-testid="stRadio"] > label { color: var(--vc-muted); font-size: 13px; font-weight: 650; }
        @media (max-width: 700px) {
            .main .block-container { padding: 1rem 1rem 3rem; }
            .vc-brand { padding: 18px; gap: 12px; border-radius: 14px; }
            .vc-badge { display: none; }
            [data-testid="stMetric"] { padding: 10px; }
        }
    </style>
    """, unsafe_allow_html=True)

    st.markdown("""
    <header class="vc-brand">
      <div class="vc-brand-mark" aria-hidden="true">V</div>
      <div class="vc-brand-copy">
        <p class="vc-eyebrow">Alpha Tech · claims intelligence</p>
        <h1>VeriClaim</h1>
        <p class="vc-brand-subtitle">Evidence-led review for clear, traceable claim decisions.</p>
      </div>
      <div class="vc-badge">SYNTHETIC DEMO</div>
    </header>
    """, unsafe_allow_html=True)

    with st.container(border=True):
        st.markdown('<p class="vc-section-label">01 · Review setup</p>', unsafe_allow_html=True)
        source_col, mode_col = st.columns(2)
        source = source_col.radio("Claim input", ["Synthetic fixture", "Upload claim JSON"],
                                  key="claim_source", horizontal=True)
        mode = mode_col.radio("Extraction mode", ["local", "live"], key="extraction_mode",
                              horizontal=True,
                              help="local: deterministic native-text parsing, no network. "
                                   "live: OpenAI-compatible API extraction, may incur cost.")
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
        with st.container(border=True):
            st.markdown('<p class="vc-section-label">02 · Claim file</p>', unsafe_allow_html=True)
            _show_claim(claim)
    previous = st.session_state.vc_result
    can_run = claim is not None and (mode != "live" or live_ready)
    if st.button("Run assessment", key="run_assessment", type="primary", width="stretch",
                 disabled=not can_run or previous is not None):
        _assess(claim, mode, previous=None)

    # Outcome first: the decision is what the reviewer came for.
    if st.session_state.vc_error:
        st.error(f"Attempt failed; no fallback assessment was produced. {st.session_state.vc_error}")
    result = st.session_state.vc_result
    if result is not None:
        with st.container(border=True):
            st.markdown('<p class="vc-section-label">03 · Decision</p>', unsafe_allow_html=True)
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
