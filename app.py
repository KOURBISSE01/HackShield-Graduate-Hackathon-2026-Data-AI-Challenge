"""Streamlit surface for explicit, traceable synthetic-claim assessments."""
from __future__ import annotations

import hashlib
import html
import json
import os
from pathlib import Path

import streamlit as st

from src.intake import (
    MAX_JSON_BYTES, IntakeError, from_uploads, load_cases,
    make_attachment, merge_revision_attachments,
)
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
    try:
        with st.spinner("Extracting evidence and evaluating policy conditions..."):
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


# ── display helpers ───────────────────────────────────────────────────────────

def _step_progress(current_step: int) -> None:
    """3-step progress indicator: Setup → Claim → Decision."""
    steps = [(1, "Setup"), (2, "Claim"), (3, "Decision")]
    parts = []
    for number, label in steps:
        if current_step > number:
            cls = "vc-step-done"
        elif current_step == number:
            cls = "vc-step-active"
        else:
            cls = "vc-step-todo"
        parts.append(
            f"<div class='{cls}'>"
            f"<div class='vc-step-bubble'>{number}</div>"
            f"<span class='vc-step-label'>{label}</span>"
            f"</div>"
        )
        if number != 3:
            parts.append("<div class='vc-step-connector'></div>")
    st.markdown(f"<div class='vc-progress'>{''.join(parts)}</div>", unsafe_allow_html=True)


def _section_head(num: str, title: str, badge: str = "") -> None:
    inner = (
        f"<span class='vc-num'>{html.escape(num)}</span>"
        f"<span class='vc-title'>{html.escape(title)}</span>"
    )
    if badge:
        inner += f"<span class='vc-badge-small'>{html.escape(badge)}</span>"
    st.markdown(f"<div class='vc-section-head'>{inner}</div>", unsafe_allow_html=True)



def _decision_banner(coverage: str, route: str) -> None:
    if coverage == "covered":
        icon, label, cls = "✅", "Covered — decided automatically", "banner-green"
    elif coverage == "not_covered":
        icon, label, cls = "❌", "Not covered — policy exclusion applies", "banner-red"
    else:
        icon, label, cls = "⚠", "Coverage undetermined — human review needed", "banner-amber"
    route_text = {"automatic": "AUTOMATIC", "human_review": "HUMAN REVIEW",
                  "fraud_review": "FRAUD REVIEW"}.get(route, route.upper())
    st.markdown(
        f"<div class='{cls}'>"
        f"<div class='banner-inner'>"
        f"<div class='banner-icon'>{icon}</div>"
        f"<div class='banner-content'>"
        f"<div class='banner-status'>COVERAGE</div>"
        f"<div class='banner-main'>{coverage.upper().replace('_', ' ')}</div>"
        f"<div class='banner-sub'>{label}</div>"
        f"</div>"
        f"<div class='banner-route'>"
        f"<div class='banner-rlabel'>Route</div>"
        f"<div class='banner-rvalue'>{route_text}</div>"
        f"</div>"
        f"</div></div>",
        unsafe_allow_html=True,
    )


def _show_claim(claim: ClaimInput) -> None:
    st.markdown(
        f"<div class='vc-claim-grid'>"
        f"<div class='vc-kv'><span class='vc-kv-label'>Claim ID</span><span class='vc-kv-value'>{html.escape(claim.claim_id)}</span></div>"
        f"<div class='vc-kv'><span class='vc-kv-label'>Incident date</span><span class='vc-kv-value'>{html.escape(str(claim.incident_date))}</span></div>"
        f"<div class='vc-kv'><span class='vc-kv-label'>Type</span><span class='vc-kv-value'>{html.escape(claim.incident_type)}</span></div>"
        f"<div class='vc-kv'><span class='vc-kv-label'>Declared amount</span>"
        f"<span class='vc-kv-value vc-kv-amount'>{claim.declared_amount:.2f} EUR</span></div>"
        f"</div>",
        unsafe_allow_html=True,
    )
    if claim.description:
        st.markdown(
            f"<p class='vc-desc-label'>Description</p>"
            f"<p class='vc-desc'>{html.escape(claim.description)}</p>",
            unsafe_allow_html=True,
        )
    with st.expander("Claim form and policy inputs"):
        st.json(claim.model_dump(mode="json", exclude={"attachments"}))
    if claim.attachments:
        rows = [
            {
                "Document": attachment.name,
                "Kind": attachment.kind.upper(),
                "SHA-256": attachment.sha256[:20] + "…",
                "Role": "Replacement" if attachment.replaces else "Primary",
            }
            for attachment in claim.attachments
        ]
        st.dataframe(rows, hide_index=True, width="stretch")
    else:
        st.warning("No attachments loaded. Evidence may be missing.", icon="⚠")
    for issue in claim.issues:
        st.text(f"Intake issue [{issue.code}]: {issue.message} | source: {issue.source_ref}")


def _show_result(result: RunResult) -> None:
    decision = result.decision
    _decision_banner(decision.coverage, decision.route)

    metrics = [
        ("Coverage", decision.coverage),
        ("Route", decision.route),
        ("Eligible amount (EUR)",
         f"{decision.eligible_amount_eur:.2f}" if decision.eligible_amount_eur is not None else "Not established"),
        ("Fraud signal score",
         f"{decision.fraud_score:.2f}" if decision.assessment_status == "complete" else "Unknown"),
    ]
    metric_cols = st.columns(len(metrics))
    for col, (label, value) in zip(metric_cols, metrics):
        with col:
            st.metric(label, value)
    st.caption(
        f"Revision {result.revision} · {result.mode} extraction · {result.elapsed_seconds:.2f} s · "
        f"Confidence {decision.confidence:.2f} · Human review "
        f"{'required' if decision.needs_human_review else 'not required'}"
    )

    if decision.explanation:
        st.markdown("<p class='vc-rationale-label'>Decision rationale</p>", unsafe_allow_html=True)
        st.markdown(
            f"<p class='vc-rationale'>{html.escape(decision.explanation)}</p>",
            unsafe_allow_html=True,
        )

    if decision.assessment_status == "complete":
        pct = int(decision.fraud_score * 100)
        bar_color = "var(--err)" if decision.fraud_score >= 0.5 else "var(--ok)"
        st.markdown(
            f"<div class='vc-bar-row' style='--signal-color:{bar_color}'>"
            f"<span class='vc-bar-label'>Fraud signal</span>"
            f"<progress class='vc-bar' value='{pct}' max='100' aria-label='Fraud signal strength'>{pct}%</progress>"
            f"<span class='vc-bar-pct'>{pct}%</span>"
            f"</div>",
            unsafe_allow_html=True,
        )
        st.caption("Heuristic signal strength, not a calibrated probability or a finding of fraud.")

    if decision.blockers:
        st.markdown(
            "<div class='vc-blockers'>"
            "<div class='vc-blockers-label'>⚠ Decision blockers</div>"
            "<ul class='vc-blockers-list'>" +
            "".join(f"<li>{html.escape(blocker)}</li>" for blocker in decision.blockers) +
            "</ul></div>",
            unsafe_allow_html=True,
        )

    if decision.fraud_signals or decision.evidence_requests:
        with st.expander(
            "Risk signals and requested evidence",
            expanded=bool(decision.fraud_signals or decision.blockers),
        ):
            signal_col, request_col = st.columns(2)
            with signal_col:
                st.markdown("**Fraud-risk signals**")
                if decision.fraud_signals:
                    for signal in decision.fraud_signals:
                        st.text(signal)
                else:
                    st.caption("No supported risk signals.")
            with request_col:
                st.markdown("**Evidence requested**")
                if decision.evidence_requests:
                    for request in decision.evidence_requests:
                        st.text(request)
                else:
                    st.caption("No further evidence requested.")

    with st.expander("🔍 Details & citations"):
        if decision.cited_evidence_ids:
            st.markdown(f"**Cited evidence IDs:** `{', '.join(decision.cited_evidence_ids)}`")
        else:
            st.caption("No evidence citations returned.")
        if result.store.evidences:
            st.dataframe(
                [
                    {
                        "ID": evidence.evidence_id,
                        "Type": evidence.source_type,
                        "Source": evidence.source_ref,
                        "Confidence": f"{evidence.confidence:.0%}",
                    }
                    for evidence in result.store.evidences
                ],
                hide_index=True,
                width="stretch",
            )
            for evidence in result.store.evidences:
                st.text(f"Source: {evidence.source_ref}")
                st.text(f"{evidence.evidence_id} — {evidence.claim}")
                st.json(evidence.attributes)
        else:
            st.caption("No extracted evidence.")

    if decision.cited_clauses or decision.policy_source_ref:
        with st.expander("Policy clauses and sources"):
            clause_registry = load_clauses()
            if decision.cited_clauses:
                for clause_id in decision.cited_clauses:
                    clause = clause_registry.get(clause_id)
                    st.markdown(f"**Clause {clause_id}**")
                    st.caption(decision.clause_sources.get(clause_id, "source not recorded"))
                    st.text(clause.text if clause else "Clause text unavailable.")
            if decision.policy_source_ref:
                st.caption(f"Policy facts source: {decision.policy_source_ref}")

    if decision.conditions:
        with st.expander(f"⚙ Condition audit trail ({len(decision.conditions)})"):
            st.dataframe(
                [
                    {
                        "Condition": condition.condition_id,
                        "Clause": condition.clause_id or "—",
                        "Status": condition.status,
                        "Blocking": condition.blocking,
                        "Reason": condition.reason,
                        "Evidence": ", ".join(condition.evidence_ids) or "—",
                        "Requested": condition.evidence_request or "—",
                    }
                    for condition in decision.conditions
                ],
                hide_index=True,
                width="stretch",
            )

    with st.expander("Consistency, extraction issues and API usage"):
        st.text(f"Consistency: {result.store.consistency.status}")
        for issue in result.store.consistency.issues:
            st.text(issue)
        for issue in result.issues:
            level = "Blocking" if issue.blocking else "Advisory"
            st.text(f"{level} [{issue.code}]: {issue.message} | source: {issue.source_ref}")
        if not result.issues and not result.store.consistency.issues:
            st.caption("No consistency or pipeline issues reported.")
        if result.usage:
            st.json(result.usage)
        else:
            st.caption("No external API usage recorded.")

    st.divider()
    download_cols = st.columns(2)
    download_cols[0].download_button(
        "Download result JSON", st.session_state.vc_download_json or "",
        file_name=f"vericlaim-rev-{result.revision}.json",
        mime="application/json", key="dl_json", width="stretch",
    )
    download_cols[1].download_button(
        "Download templated letter", st.session_state.vc_download_letter or "",
        file_name=f"vericlaim-rev-{result.revision}.txt",
        mime="text/plain", key="dl_letter", width="stretch",
    )
    letter = st.session_state.vc_download_letter or ""
    if letter:
        with st.expander("📄 Decision letter preview"):
            st.text(letter)



# ── main ─────────────────────────────────────────────────────────────────────

def main() -> None:
    st.set_page_config(page_title="VeriClaim · Alpha Tech", layout="wide")
    st.markdown("""
    <style>
    :root {
        --ink:     #0f2235;
        --muted:   #6b7e94;
        --border:  #d9e4ee;
        --accent:  #1a7a9a;
        --surface: #ffffff;
        --page:    #eef2f7;
        --ok:      #177245;   --ok-bg:   #eaf6ef;
        --warn:    #92520c;   --warn-bg: #fff7e9;
        --err:     #a7353a;   --err-bg:  #fff1f1;
        --radius:  14px;
    }
    [data-testid="stAppViewContainer"] { background: var(--page); }
    [data-testid="stHeader"] { background: transparent; }
    .main .block-container { max-width: 1180px; padding: 1.5rem 2rem 5rem; }
    h1,h2,h3 { color: var(--ink); letter-spacing: -0.02em; }
    p,label,[data-testid="stMarkdownContainer"] { color: var(--ink); }

    /* ── Brand header ── */
    .vc-hdr {
        display: flex; align-items: center; gap: 18px;
        padding: 22px 26px; margin: 0 0 20px;
        background: linear-gradient(125deg,#0e2644 0%,#154762 50%,#176b87 100%);
        border-radius: 20px; border: 1px solid #1e5070;
        box-shadow: 0 8px 28px rgba(10,30,50,.18);
    }
    .vc-hdr-mark {
        flex: 0 0 50px; height: 50px;
        background: rgba(255,255,255,.14);
        border-radius: 14px;
        display: grid; place-items: center;
        font-size: 26px; font-weight: 800; color: #fff;
    }
    .vc-hdr-body { flex: 1; }
    .vc-hdr-eyebrow {
        margin: 0 0 2px; color: #a8d4e8;
        font-size: 10px; font-weight: 750;
        letter-spacing: .15em; text-transform: uppercase;
    }
    .vc-hdr-body h1 {
        margin: 0; color: #fff;
        font-size: clamp(22px,3vw,30px); line-height: 1.1;
    }
    .vc-hdr-sub { margin: 4px 0 0; color: #c4e2ef; font-size: 13px; }
    .vc-hdr-badge {
        padding: 7px 13px;
        border: 1px solid rgba(255,255,255,.22);
        border-radius: 999px;
        font-size: 11px; font-weight: 700;
        color: #dff0f6; letter-spacing: .06em;
    }

    /* ── Step progress ── */
    .vc-progress {
        display: flex; align-items: center;
        margin: 0 0 22px; padding: 14px 20px;
        background: var(--surface);
        border: 1px solid var(--border); border-radius: var(--radius);
        box-shadow: 0 1px 4px rgba(15,34,53,.04);
    }
    .vc-step-done   { display: flex; align-items: center; gap: 8px; }
    .vc-step-active { display: flex; align-items: center; gap: 8px; }
    .vc-step-todo   { display: flex; align-items: center; gap: 8px; opacity: .5; }
    .vc-step-bubble {
        width: 26px; height: 26px; border-radius: 50%;
        display: grid; place-items: center;
        font-size: 12px; font-weight: 750;
    }
    .vc-step-done   .vc-step-bubble { background: var(--ok);   color: #fff; }
    .vc-step-active .vc-step-bubble { background: var(--accent); color: #fff; }
    .vc-step-todo   .vc-step-bubble { background: var(--border); color: var(--muted); }
    .vc-step-label  { font-size: 12px; font-weight: 650; color: var(--ink); }
    .vc-step-connector {
        flex: 1; height: 2px;
        background: var(--border);
        margin: 0 10px;
    }

    /* ── Card ── */
    .vc-section-head {
        display: flex; align-items: baseline; gap: 10px;
        margin: 0 0 16px; padding-bottom: 12px;
        border-bottom: 1px solid var(--border);
    }
    .vc-num { font-size: 11px; font-weight: 800; color: var(--accent);
              letter-spacing: .1em; white-space: nowrap; }
    .vc-title { font-size: 15px; font-weight: 700; color: var(--ink); }
    .vc-badge-small {
        margin-left: auto; padding: 3px 10px;
        background: #eef4f8; color: var(--accent);
        border-radius: 999px; font-size: 11px; font-weight: 700;
    }

    /* ── Claim detail grid ── */
    .vc-claim-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
        gap: 10px; margin: 10px 0;
    }
    .vc-kv {
        background: #f7fafc; border: 1px solid var(--border);
        border-radius: 10px; padding: 10px 13px;
    }
    .vc-kv-label {
        display: block; font-size: 10px; font-weight: 700;
        text-transform: uppercase; letter-spacing: .09em;
        color: var(--muted); margin-bottom: 3px;
    }
    .vc-kv-value { font-size: 14px; font-weight: 650; color: var(--ink); }
    .vc-kv-amount { color: var(--accent); }
    .vc-desc-label {
        font-size: 10px; font-weight: 700; text-transform: uppercase;
        letter-spacing: .09em; color: var(--muted); margin: 12px 0 4px;
    }
    .vc-desc { font-size: 14px; color: var(--ink); margin: 0; }

    /* ── Decision banner ── */
    .banner-green  { background: var(--ok-bg);   border: 1px solid #b4dac5; }
    .banner-red    { background: var(--err-bg);  border: 1px solid #f0b8ba; }
    .banner-amber  { background: var(--warn-bg); border: 1px solid #fae0a4; }
    .banner-inner {
        display: flex; align-items: center; gap: 16px;
        padding: 14px 16px; border-radius: 10px;
    }
    .banner-icon   { font-size: 28px; flex: 0 0 auto; }
    .banner-content { flex: 1; }
    .banner-status { font-size: 10px; font-weight: 750;
                     text-transform: uppercase; letter-spacing: .12em; }
    .banner-green  .banner-status { color: var(--ok); }
    .banner-red    .banner-status { color: var(--err); }
    .banner-amber  .banner-status { color: #a06700; }
    .banner-main   { font-size: 26px; font-weight: 800; line-height: 1.1; }
    .banner-green  .banner-main   { color: var(--ok); }
    .banner-red    .banner-main   { color: var(--err); }
    .banner-amber  .banner-main   { color: #a06700; }
    .banner-sub    { font-size: 13px; color: var(--muted); margin-top: 2px; }
    .banner-route  { text-align: right; flex: 0 0 auto; }
    .banner-rlabel { font-size: 10px; color: var(--muted); font-weight: 600; text-transform: uppercase; letter-spacing: .08em; }
    .banner-rvalue { font-size: 14px; font-weight: 750; color: var(--ink); margin-top: 2px; }

    /* ── Rationale ── */
    .vc-rationale-label {
        font-size: 11px; font-weight: 700; text-transform: uppercase;
        letter-spacing: .09em; color: var(--muted); margin: 14px 0 4px;
    }
    .vc-rationale {
        font-size: 14px; color: var(--ink); line-height: 1.6; margin: 0;
        background: #f8fafc; border: 1px solid var(--border);
        border-radius: 10px; padding: 12px 16px;
    }

    /* ── Fraud bar ── */
    .vc-bar-row {
        display: flex; align-items: center; gap: 10px;
        margin: 12px 0; padding: 10px 14px;
        background: #f8fafc; border: 1px solid var(--border);
        border-radius: 10px; font-family: ui-monospace, monospace;
    }
    .vc-bar-label  { font-size: 12px; font-weight: 650; color: var(--muted); }
    .vc-bar        { flex: 1; width: 0; min-width: 0; height: 10px; accent-color: var(--signal-color); }
    .vc-bar-pct    { font-size: 13px; font-weight: 750; flex: 0 0 42px; text-align: right; color: var(--signal-color); }

    /* ── Blockers ── */
    .vc-blockers {
        background: var(--err-bg); border: 1px solid #f0b8ba;
        border-radius: 10px; padding: 12px 16px; margin: 10px 0;
    }
    .vc-blockers-label { font-size: 12px; font-weight: 700;
                          color: var(--err); margin-bottom: 6px; }
    .vc-blockers-list  { margin: 0; color: var(--ink); font-size: 13px;
                          padding-left: 20px; }

    /* ── Expander / dataframe ── */
    [data-testid="stExpander"] {
        border: 1px solid var(--border); border-radius: 10px; background: #fff;
    }
    [data-testid="stDataFrame"] {
        border: 1px solid var(--border); border-radius: 10px; overflow: hidden;
    }
    /* ── Button polish ── */
    .stButton > button[kind="primary"] {
        border-radius: 10px; font-weight: 700; min-height: 46px; font-size: 15px;
    }
    /* ── Radio ── */
    div[data-testid="stRadio"] > label { color: var(--muted); font-size: 13px; font-weight: 650; }
    /* ── Divider ── */
    hr { border-color: var(--border); }
    /* ── Footer ── */
    .vc-footer {
        margin-top: 40px; padding-top: 16px;
        border-top: 1px solid var(--border);
        text-align: center;
        font-size: 11px; color: var(--muted);
    }

    @media (max-width: 650px) {
        .main .block-container { padding: 1rem; }
        .vc-hdr { padding: 16px; gap: 12px; }
        .vc-hdr-badge { display: none; }
        .banner-inner { flex-wrap: wrap; }
        .banner-route { flex-basis: 100%; text-align: left; }
    }
    </style>
    """, unsafe_allow_html=True)

    # ── Brand header ──────────────────────────────────────────────────────────
    st.markdown("""
    <header class="vc-hdr">
      <div class="vc-hdr-mark" aria-hidden="true">V</div>
      <div class="vc-hdr-body">
        <p class="vc-hdr-eyebrow">Alpha Tech · claims intelligence</p>
        <h1>VeriClaim</h1>
        <p class="vc-hdr-sub">Evidence-led review for clear, traceable claim decisions.</p>
      </div>
      <div class="vc-hdr-badge">SYNTHETIC DEMO</div>
    </header>
    """, unsafe_allow_html=True)

    # ── Step progress ─────────────────────────────────────────────────────────
    progress_slot = st.empty()

    # ── Section 01: Review setup ─────────────────────────────────────────────
    _section_head("01", "Review setup")

    src_col, mode_col = st.columns(2)
    with src_col:
        source = st.radio(
            "Claim input", ["Synthetic fixture", "Upload claim JSON"],
            key="claim_source", horizontal=True,
        )
    with mode_col:
        mode = st.radio(
            "Extraction mode", ["local", "live"],
            key="extraction_mode", horizontal=True,
            help="local: deterministic parsing, no network. live: API call, may incur cost.",
        )

    live_ready = bool(os.environ.get("LLM_API_KEY") and os.environ.get("LLM_MODEL"))
    if mode == "live":
        if not live_ready:
            st.warning(
                "Live extraction is unavailable; configure the server key and model "
                "(LLM_API_KEY, LLM_MODEL) and API_BUDGET_USD before using live mode.",
                icon="⚠",
            )
        else:
            st.info(
                "Live mode is billed and depends on the configured provider. "
                "It is not exercised during this offline demonstration; "
                "all published metrics come from local deterministic extraction.",
                icon="ℹ",
            )

    selected = None
    uploaded_json = None
    uploaded_files = []

    if source == "Synthetic fixture":
        try:
            cases = load_cases(ROOT)
        except Exception as error:
            st.error(f"Unable to load fixtures: {_error_message(error)}")
            return
        if not cases:
            st.error("No synthetic fixtures found.")
            return
        case_ids = [c.claim_id for c in cases]
        case_id = st.selectbox("Synthetic case", case_ids, key="fixture_case")
        selected = next(c for c in cases if c.claim_id == case_id)
        context = (source, case_id, mode)
    else:
        st.caption(
            "Upload a claim JSON (claim_id, incident, estimated_amount_eur…) "
            "and its supporting documents (TXT, PDF, images).",
        )
        uploaded_json = st.file_uploader(
            "Claim JSON", type=["json"], key="claim_json",
        )
        uploaded_files = st.file_uploader(
            "Attachments", type=ATTACHMENT_TYPES,
            accept_multiple_files=True, key="claim_attachments",
        )
        context = (
            source, mode,
            hashlib.sha256(uploaded_json.getvalue()).hexdigest() if uploaded_json else None,
            tuple((f.name, hashlib.sha256(f.getvalue()).hexdigest()) for f in uploaded_files),
        )

    if st.session_state.get("vc_context") != context:
        _reset(context)
        if selected is not None:
            st.session_state.vc_claim = selected.model_copy(deep=True)

    if source == "Upload claim JSON":
        if st.button(
            "Load uploaded claim", key="load_claim",
            disabled=uploaded_json is None,
        ):
            try:
                raw_json = uploaded_json.getvalue()
                if len(raw_json) > MAX_JSON_BYTES:
                    raise IntakeError("Claim JSON exceeds 1 MiB.")
                raw = json.loads(raw_json)
                if not isinstance(raw, dict):
                    raise ValueError("Claim JSON must be a single object, not a list.")
                claim = from_uploads(
                    raw, [(f.name, f.getvalue()) for f in uploaded_files], ROOT,
                )
            except Exception as exc:
                st.session_state.vc_error = _error_message(exc)
            else:
                _reset(context)
                st.session_state.vc_claim = claim
    step = 3 if st.session_state.get("vc_result") else 2 if st.session_state.get("vc_claim") else 1
    with progress_slot.container():
        _step_progress(step)


    # ── Section 02: Claim file ────────────────────────────────────────────────
    claim = st.session_state.get("vc_claim")
    if claim:
        _section_head("02", "Claim file",
                      badge=f"ID: {claim.claim_id}")
        _show_claim(claim)

    # ── Section 03: Decision ──────────────────────────────────────────────────
    _section_head("03", "Decision")

    # Result must be read BEFORE any widget renders, so the button disabled= is current.
    result = st.session_state.get("vc_result")
    can_run = claim is not None and (mode != "live" or live_ready)
    already_assessed = result is not None

    col_run_left, col_run_right = st.columns([1, 3])
    with col_run_left:
        st.button(
            "▶  Run assessment",
            key="run_assessment",
            type="primary",
            disabled=not can_run or already_assessed,
        )
    with col_run_right:
        if already_assessed:
            st.caption(f"A prior assessment exists (revision {result.revision}). "
                       "Use reassessment to process additional evidence or replace attachments.")

    # Error always at the top
    if st.session_state.get("vc_error"):
        st.error(f"Assessment failed: {st.session_state.vc_error}", icon="❌")
        if st.session_state.get("vc_result") is not None:
            st.warning("The last successful assessment remains available.")

    if can_run and st.session_state.get("run_assessment"):
        _assess(claim, mode, previous=None)
        st.rerun()

    if result:
        _show_result(result)


    # ── Reassessment ──────────────────────────────────────────────────────────
    if result:
        _section_head("🔄", "Reassessment")
        st.caption(
            "Add supporting evidence or replace an attachment, then reassess. "
            "Originals are kept; contradictions persist from prior assessments.",
        )

        rev_col1, rev_col2 = st.columns([2, 1])
        revision_files = rev_col1.file_uploader(
            "Additional / replacement files",
            type=ATTACHMENT_TYPES,
            accept_multiple_files=True,
            key=f"revision_files_{st.session_state.vc_revision}",
        )
        action = rev_col2.radio(
            "Action", ["Add evidence", "Replace attachment"],
            key="revision_action",
        )

        replaces = None
        replacement_ok = True
        if action == "Replace attachment":
            attachments = st.session_state.vc_claim.attachments
            replaced = {attachment.replaces for attachment in attachments if attachment.replaces}
            current = {attachment.sha256: attachment.name for attachment in attachments
                       if attachment.sha256 not in replaced}
            if current:
                replaces = rev_col2.selectbox(
                    "Current file to replace", list(current),
                    format_func=lambda digest: f"{current[digest]} · {digest[:20]}…",
                    key="replacement_target",
                )
            else:
                st.warning("No attachments available to replace.")
            replacement_ok = len(revision_files) == 1 and replaces is not None
            if not replacement_ok:
                st.caption("Select exactly one replacement file.")

        if action == "Add evidence" and not revision_files:
            st.caption("No file selected: reassessment will verify the retained evidence again.")
        if st.button(
            "↻  Reassess",
            key="reassess",
            disabled=not can_run
            or not replacement_ok
            or (action == "Replace attachment" and replaces is None),
        ):
            try:
                additions = [
                    make_attachment(f.name, f.getvalue(), replaces=replaces)
                    for f in revision_files
                ]
                updated = merge_revision_attachments(
                    st.session_state.vc_claim, additions,
                )
            except Exception as exc:
                st.session_state.vc_error = _error_message(exc)
            else:
                _assess(updated, mode, previous=st.session_state.vc_result)
            st.rerun()

        # History table
        history = st.session_state.vc_history
        if history:
            with st.expander(f"📜 Assessment history ({len(history)} revision{'s' if len(history) > 1 else ''})"):
                rows = [
                    {
                        "Rev": h.revision,
                        "Mode": h.mode,
                        "Coverage": h.decision.coverage,
                        "Route": h.decision.route,
                        "Fraud": (f"{h.decision.fraud_score:.0%}"
                                  if h.decision.assessment_status == "complete" else "—"),
                        "Eligible (EUR)": (f"{h.decision.eligible_amount_eur:.2f}"
                                          if h.decision.eligible_amount_eur is not None else "—"),
                    }
                    for h in history
                ]
                st.dataframe(rows, hide_index=True, width="stretch")


    # ── Footer ────────────────────────────────────────────────────────────────
    st.markdown(
        "<div class='vc-footer'>"
        "VeriClaim · Alpha Tech &nbsp;|&nbsp; "
        "Deterministic offline demonstration &nbsp;|&nbsp; "
        "Synthetic data only &nbsp;|&nbsp; "
        "Not production software"
        "</div>",
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
