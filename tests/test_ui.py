"""Focused rendered workflows against the actual local pipeline and fixtures."""
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src.intake import make_attachment


APP = Path(__file__).resolve().parents[1] / "app.py"


def _app() -> AppTest:
    app = AppTest.from_file(str(APP), default_timeout=15).run()
    assert not app.exception
    return app


def _run_fixture(case_id: str) -> AppTest:
    app = _app()
    app.selectbox(key="fixture_case").select(case_id).run()
    assert app.session_state["vc_result"] is None
    app.button(key="run_assessment").click().run()
    assert not app.exception
    assert not app.error
    return app


@pytest.mark.parametrize(
    ("case_id", "coverage", "route", "required_clauses"),
    [
        ("CLM-SYN-001", "covered", "automatic", {"C-01", "C-05"}),
        ("CLM-SYN-002", "undetermined", "human_review", {"C-03"}),
        ("CLM-SYN-003", "undetermined", "fraud_review", {"C-01", "C-04"}),
        ("CLM-SYN-004", "not_covered", "automatic", {"C-02"}),
    ],
)
def test_fixture_decision_sources_and_downloads(case_id, coverage, route, required_clauses):
    app = _run_fixture(case_id)
    metrics = {metric.label: metric.value for metric in app.metric}
    assert metrics["Coverage"] == coverage
    assert metrics["Route"] == route
    result = app.session_state["vc_result"]
    assert required_clauses <= set(result.decision.clause_citations)
    assert result.store.evidences
    assert all(evidence.source_ref for evidence in result.store.evidences)
    rendered_text = "\n".join(element.value for element in app.text)
    for evidence in result.store.evidences:
        assert evidence.source_ref in rendered_text
    for clause in required_clauses:
        assert clause in rendered_text
    if case_id == "CLM-SYN-001":
        assert metrics["Eligible amount (EUR)"] == "1550.00"
    if case_id == "CLM-SYN-002":
        assert metrics["Fraud signal score"] == "Unknown"
        assert result.decision.blockers
        assert result.decision.next_evidence_requests
    if case_id == "CLM-SYN-003":
        assert result.decision.fraud_signals
    exported = json.loads(app.session_state["vc_download_json"])
    assert exported["decision"]["coverage_decision"] == coverage
    assert exported["decision"]["route"] == route
    letter = app.session_state["vc_download_letter"]
    assert case_id in letter
    assert letter.strip()
    labels = {element.proto.label for element in app.get("download_button")}
    assert {"Download result JSON", "Download templated letter"} <= labels
    assert letter.strip() in rendered_text


def test_reassessment_preserves_originals_and_before_after_history():
    app = _run_fixture("CLM-SYN-001")
    initial = app.session_state["vc_result"]
    originals = [attachment.model_dump() for attachment in app.session_state["vc_claim"].attachments]
    app.button(key="reassess").click().run()
    assert not app.exception
    assert not app.error
    history = app.session_state["vc_history"]
    assert [item.revision for item in history] == [1, 2]
    assert history[0].model_dump() == initial.model_dump()
    assert history[1].decision.model_dump() == initial.decision.model_dump()
    assert [attachment.model_dump() for attachment in app.session_state["vc_claim"].attachments] == originals
    assert json.loads(app.session_state["vc_download_json"])["revision"] == 2
    # A Streamlit rerun or widget interaction is not a new assessment.
    app.run()
    assert not app.exception
    assert len(app.session_state["vc_history"]) == 2


def test_new_case_and_mode_clear_previous_assessment(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("LLM_MODEL", "")
    app = _run_fixture("CLM-SYN-001")
    app.selectbox(key="fixture_case").select("CLM-SYN-002").run()
    assert not app.exception
    assert app.session_state["vc_result"] is None
    assert app.session_state["vc_history"] == []
    assert app.session_state["vc_claim"].claim_id == "CLM-SYN-002"
    app.button(key="run_assessment").click().run()
    assert not app.exception
    assert app.session_state["vc_result"] is not None
    app.radio(key="extraction_mode").set_value("live").run()
    assert not app.exception
    assert app.session_state["vc_result"] is None
    assert app.session_state["vc_history"] == []
    assert app.button(key="run_assessment").disabled
    assert any("configure the server key and model" in warning.value for warning in app.warning)
    assert not app.get("download_button")


def test_pipeline_failure_is_explicit_without_local_fallback(monkeypatch):
    import src.pipeline

    def unavailable(*args, **kwargs):
        raise RuntimeError("Simulated extraction outage")

    monkeypatch.setattr(src.pipeline, "run_claim", unavailable)
    app = _app()
    app.button(key="run_assessment").click().run()
    assert not app.exception
    assert any("Simulated extraction outage" in error.value for error in app.error)
    assert app.session_state["vc_result"] is None
    assert app.session_state["vc_history"] == []
    assert not app.get("download_button")


def test_failed_reassessment_keeps_last_success_and_history(monkeypatch):
    import src.pipeline

    app = _run_fixture("CLM-SYN-001")
    original = app.session_state["vc_result"].model_dump()

    def unavailable(*args, **kwargs):
        raise RuntimeError("Simulated reassessment outage")

    monkeypatch.setattr(src.pipeline, "run_claim", unavailable)
    app.button(key="reassess").click().run()
    assert not app.exception
    assert any("Simulated reassessment outage" in error.value for error in app.error)
    assert any("last successful assessment" in warning.value for warning in app.warning)
    assert app.session_state["vc_result"].model_dump() == original
    assert len(app.session_state["vc_history"]) == 1


def test_retained_attachment_set_enforces_cumulative_limits():
    from src.intake import IntakeError, validate_attachments

    ten_mib = [make_attachment(f"doc{i}.txt", b"x" * (10 * 1024 * 1024)) for i in range(3)]
    validate_attachments(ten_mib)
    with pytest.raises(IntakeError, match="30 MiB"):
        validate_attachments([*ten_mib, make_attachment("doc3.txt", b"y" * (1024 * 1024))])
    with pytest.raises(IntakeError, match="20 attachments"):
        validate_attachments([make_attachment(f"small{i}.txt", b"x") for i in range(21)])
    with pytest.raises(IntakeError, match="Duplicate attachment filenames"):
        validate_attachments([
            make_attachment("estimate.txt", b"Montant total TTC: 1850 EUR\nDate du devis: 2026-11-18\n"),
            make_attachment("estimate.txt", b"Montant total TTC: 9800 EUR\nDate du devis: 2026-11-26\n"),
        ])


def test_merge_rejects_repeated_name_even_for_identical_bytes():
    from src.intake import IntakeError, load_cases, merge_revision_attachments

    claim = load_cases(Path(__file__).resolve().parents[1] / "data")[0]
    existing = claim.attachments[0]
    duplicate = make_attachment(existing.name, existing.content)
    with pytest.raises(IntakeError, match="already retained"):
        merge_revision_attachments(claim, [duplicate])
    assert claim.attachments[0].name == existing.name
