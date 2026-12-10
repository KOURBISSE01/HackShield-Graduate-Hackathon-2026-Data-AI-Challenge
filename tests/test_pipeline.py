"""Consumer-visible intake, extraction, API failures and revision tests."""
import json
from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
import httpx
import pytest
from openai import APITimeoutError, RateLimitError, InternalServerError
from reportlab.pdfgen.canvas import Canvas
from src.api import APIConfig, APIError, DocumentFields, ResponsesExtractor
from src.extraction import extract_claim, validate_provenance
from src.intake import IntakeError, MAX_FILE_BYTES, from_uploads, load_cases, make_attachment
from src.models import Issue
from src.pipeline import run_claim, render_letter

ROOT = Path(__file__).resolve().parents[1] / "data"


def claim(index=0):
    return load_cases(ROOT)[index]


def response(parsed=None, status="completed", refusal=False):
    return SimpleNamespace(status=status, model="test-model-returned", usage=SimpleNamespace(input_tokens=100, output_tokens=30),
                           output_parsed=parsed, output=[SimpleNamespace(content=[SimpleNamespace(type="refusal")])] if refusal else [])


class FakeResponses:
    def __init__(self, events):
        self.events = iter(events)
        self.calls = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        event = next(self.events)
        if isinstance(event, Exception):
            raise event
        return event


def api(events, budget="1", retries=0):
    responses = FakeResponses(events)
    client = SimpleNamespace(responses=responses)
    return ResponsesExtractor(APIConfig("test-not-secret", "test-model", Decimal(budget), Decimal("1"), Decimal("2"), retries=retries), client)


def valid_fields():
    return DocumentFields(amount_eur="1850", amount_quote="Montant total TTC: 1850 EUR", estimate_date="2026-11-18",
                          date_quote="Date du devis: 2026-11-18", zone=None, zone_quote=None)


def test_four_synthetic_outputs_and_letter():
    results = [run_claim(c) for c in load_cases(ROOT)]
    assert [(r.decision.coverage, r.decision.route) for r in results] == [
        ("covered", "automatic"), ("undetermined", "human_review"),
        ("undetermined", "fraud_review"), ("not_covered", "automatic")]
    assert results[0].decision.eligible_amount_eur == Decimal("1550")
    policies = json.loads((ROOT / "synthetic-dataset/policies.json").read_text())
    for i, result in enumerate(results):
        evidence = next(e for e in result.store.evidences if e.source_type == "contract")
        assert evidence.source_ref == f"synthetic-dataset/policies.json#/{i}"
        assert evidence.attributes["policy_id"] == policies[i]["policy_id"]
    assert results[1].decision.assessment_status == "incomplete"
    assert "1550.00 EUR" in render_letter(results[0])
    assert "Non déterminé" in render_letter(results[1])


@pytest.mark.parametrize("matching_policy", [True, False])
def test_uploaded_claim_policy_identity_controls_automatic_coverage(matching_policy):
    raw = json.loads((ROOT / "synthetic-dataset/claims.json").read_text())[0]
    raw["policy"] = json.loads((ROOT / "synthetic-dataset/policies.json").read_text())[0]
    if not matching_policy:
        raw["policy_id"] = "POL-SYN-AUTO-999"
    raw["attachments"] = ["repair-estimate.txt"]
    uploaded = from_uploads(raw, [("repair-estimate.txt", (ROOT / "sample-claim/repair-estimate.txt").read_bytes())], ROOT)
    result = run_claim(uploaded)
    form = next(e for e in result.store.evidences if e.source_type == "form")
    assert form.attributes["policy_id"] == raw["policy_id"]
    assert form.attributes["source_fields"]["policy_id"] == "/policy_id"
    if matching_policy:
        assert (result.decision.coverage, result.decision.route) == ("covered", "automatic")
        assert result.decision.eligible_amount_eur == Decimal("1550")
    else:
        assert (result.decision.coverage, result.decision.route) == ("undetermined", "human_review")
        assert result.decision.eligible_amount_eur is None
        assert any(c.condition_id == "policy_id" and c.blocking for c in result.decision.conditions)
        assert result.decision.fraud_risk == "unknown"


@pytest.mark.parametrize("name,content", [("../leak.txt", b"x"), ("a.pdf", b"not pdf"),
    ("a.png", b"not png"), ("a.exe", b"binary"), ("a.txt", b"\x00binary"), ("a.txt", b""),
    ("a.txt", b"x" * (MAX_FILE_BYTES + 1))])
def test_bad_uploads_rejected(name, content):
    with pytest.raises(IntakeError):
        make_attachment(name, content)


def test_upload_paths_are_not_opened():
    raw = json.loads((ROOT / "synthetic-dataset/claims.json").read_text())[0]
    raw["attachments"] = ["/etc/passwd"]
    c = from_uploads(raw, [], ROOT)
    assert c.issues[0].source_ref == "passwd"
    assert run_claim(c).decision.route == "human_review"


@pytest.mark.parametrize("mutate", [lambda r: r.update(policy_id="missing"),
    lambda r: r["incident"].update(date="not-a-date"), lambda r: r.update(estimated_amount_eur=-1)])
def test_invalid_claims_rejected(mutate):
    raw = json.loads((ROOT / "synthetic-dataset/claims.json").read_text())[0]
    mutate(raw)
    with pytest.raises(IntakeError):
        from_uploads(raw, [], ROOT)


def test_duplicate_upload_names_and_total_limits():
    raw = json.loads((ROOT / "synthetic-dataset/claims.json").read_text())[0]
    with pytest.raises(IntakeError):
        from_uploads(raw, [("a.txt", b"one"), ("a.txt", b"two")], ROOT)
    with pytest.raises(IntakeError):
        from_uploads(raw, [(f"{i}.txt", b"one") for i in range(21)], ROOT)


def test_irrelevant_extra_text_does_not_change_accepted_amount():
    c = claim()
    c.attachments.append(make_attachment("notes.txt", b"Supplementary administrative information only."))
    assert run_claim(c).decision.eligible_amount_eur == Decimal("1550")


def test_missing_document_then_relevant_update():
    c = claim()
    original = c.attachments.pop()
    c.issues.append(Issue(code="missing_document", message="Missing repair estimate", source_ref=original.name))
    before = run_claim(c)
    assert before.decision.route == "human_review"
    c.attachments.append(original)
    after = run_claim(c, previous=before)
    assert after.decision.route == "automatic"
    assert after.revision == 2
    assert after.history[0]["decision"]["route"] == "human_review"


def test_contradictory_replacement_preserves_original_and_review():
    c = claim(2)
    before = run_claim(c)
    old = c.attachments[-1]
    c.attachments.append(make_attachment("corrected.txt", b"Montant total TTC: 9800 EUR\nDate du devis: 2026-11-26\n", replaces=old.sha256))
    after = run_claim(c, previous=before)
    assert after.decision.route == "fraud_review"
    assert any(e.attributes.get("document_sha256") == old.sha256 for e in after.store.evidences)
    assert after.history[0]["decision"]["route"] == "fraud_review"
    assert before.store.consistency.issues == after.history[0]["store"]["consistency"]["issues"]


def test_invalid_replacement_and_cross_claim_history():
    c = claim()
    c.attachments.append(make_attachment("new.txt", b"document text", replaces="unknown"))
    with pytest.raises(ValueError, match="Replacement"):
        run_claim(c)
    with pytest.raises(ValueError, match="histories"):
        run_claim(claim(1), previous=run_claim(claim()))


def test_replacement_cycle_and_branching_are_rejected():
    c = claim()
    first = make_attachment("first.txt", b"Montant total TTC: 1850 EUR\nDate du devis: 2026-11-18\n")
    second = make_attachment("second.txt", b"Montant total TTC: 1850 EUR\nDate du devis: 2026-11-19\n",
                             replaces=first.sha256)
    loop = make_attachment("loop.txt", b"Montant total TTC: 1850 EUR\nDate du devis: 2026-11-20\n",
                           replaces=second.sha256)
    loop.sha256 = first.sha256
    c.attachments.extend([first, second, loop])
    with pytest.raises(ValueError, match="cycle"):
        run_claim(c)

    c = claim()
    original = make_attachment("original.txt", b"Montant total TTC: 1850 EUR\nDate du devis: 2026-11-18\n")
    c.attachments.extend([
        original,
        make_attachment("left.txt", b"Montant total TTC: 1850 EUR\nDate du devis: 2026-11-19\n",
                        replaces=original.sha256),
        make_attachment("right.txt", b"Montant total TTC: 1850 EUR\nDate du devis: 2026-11-20\n",
                        replaces=original.sha256),
    ])
    with pytest.raises(ValueError, match="Only one replacement per original"):
        run_claim(c)


def test_native_pdf_and_unreadable_pdf():
    buf = BytesIO()
    canvas = Canvas(buf)
    canvas.drawString(40, 750, "Montant total TTC: 1850 EUR")
    canvas.drawString(40, 730, "Date du devis: 2026-11-18")
    canvas.save()
    c = claim()
    c.attachments = [make_attachment("estimate.pdf", buf.getvalue())]
    assert run_claim(c).decision.eligible_amount_eur == Decimal("1550")
    c.attachments = [make_attachment("broken.pdf", b"%PDF-1.7 invalid content")]
    result = run_claim(c)
    assert result.decision.route == "human_review"
    assert any(i.code == "extraction_failed" for i in result.issues)


def test_blank_pdf_no_ocr_claim():
    buf = BytesIO()
    canvas = Canvas(buf)
    canvas.showPage()
    canvas.save()
    c = claim()
    c.attachments = [make_attachment("scan.pdf", buf.getvalue())]
    result = run_claim(c)
    assert result.decision.route == "human_review"
    assert any(i.code == "low_quality" for i in result.issues)


def test_live_success_usage_and_untrusted_document_boundary():
    client = api([response(valid_fields())])
    result = run_claim(claim(), mode="live", api=client)
    assert result.decision.eligible_amount_eur == Decimal("1550")
    assert result.mode == "live"
    assert result.usage[0]["returned_model"] == "test-model-returned"
    call = client.client.responses.calls[0]
    assert call["store"] is False
    assert "untrusted" in call["instructions"]
    assert client.spent == Decimal("0.00016")


class FakeCompletions:
    """Mimics the /chat/completions shape used by free OpenAI-compatible providers."""

    def __init__(self, payloads):
        self.payloads = iter(payloads)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        payload = next(self.payloads)
        if isinstance(payload, Exception):
            raise payload
        content = payload
        message = SimpleNamespace(content=content, refusal=None)
        usage = SimpleNamespace(prompt_tokens=100, completion_tokens=30)
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=usage,
                               model="test-chat-model")


def chat_api(payloads, budget="1", retries=0):
    completions = FakeCompletions(payloads)
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return ResponsesExtractor(
        APIConfig("test-not-secret", "test-model", Decimal(budget), Decimal("1"), Decimal("2"),
                  retries=retries, transport="chat"),
        client,
    )


def test_chat_transport_parses_structured_json_and_reports_usage():
    payload = valid_fields().model_dump_json()
    client = chat_api([payload])
    result = run_claim(claim(), "live", api=client)
    assert result.decision.eligible_amount_eur == Decimal("1550")
    assert result.usage[0]["returned_model"] == "test-chat-model"
    assert result.usage[0]["cost_basis"] == "returned_usage"
    call = client.client.chat.completions.calls[0]
    assert call["response_format"]["json_schema"]["strict"] is True
    assert call["response_format"]["json_schema"]["name"] == "DocumentFields"
    assert call["messages"][0]["role"] == "system"
    assert "untrusted" in call["messages"][0]["content"]


@pytest.mark.parametrize("payload,code", [
    ("not json", "api_invalid_output"),
    ('{"amount_eur": "1850"}', "api_invalid_output"),
    ('{"amount_eur": 1850, "amount_quote": null, "estimate_date": null, "date_quote": null, "zone": null, "zone_quote": null}', "api_invalid_output"),
])
def test_chat_transport_rejects_malformed_output(payload, code):
    result = run_claim(claim(), "live", api=chat_api([payload]))
    assert result.decision.route == "human_review"
    assert any(i.code == code for i in result.issues)


def test_chat_transport_is_selected_from_env(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_MODEL", "m")
    monkeypatch.setenv("API_BUDGET_USD", "1")
    monkeypatch.setenv("API_INPUT_USD_PER_MILLION", "1")
    monkeypatch.setenv("API_OUTPUT_USD_PER_MILLION", "2")
    monkeypatch.setenv("LLM_TRANSPORT", "chat")
    monkeypatch.setenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    assert APIConfig.from_env().transport == "chat"
    monkeypatch.setenv("LLM_TRANSPORT", "smtp")
    with pytest.raises(APIError) as error:
        APIConfig.from_env()
    assert error.value.code == "api_configuration_invalid"


@pytest.mark.parametrize("event,code", [(response(status="incomplete"), "api_incomplete_output"),
    (response(refusal=True), "api_refusal"), (response(), "api_invalid_output")])
def test_invalid_api_outputs_route_to_review(event, code):
    result = run_claim(claim(), "live", api=api([event]))
    assert result.decision.route == "human_review"
    assert any(i.code == code for i in result.issues)


def test_hallucinated_amount_rejected_even_with_existing_quote():
    fields = valid_fields().model_copy(update={"amount_eur": "9999"})
    result = run_claim(claim(), "live", api=api([response(fields)]))
    assert result.decision.route == "human_review"
    assert any(i.code == "extraction_failed" for i in result.issues)


def test_budget_exhaustion_no_call_and_no_fallback():
    client = api([], budget="0.000001")
    result = run_claim(claim(), "live", api=client)
    assert result.decision.route == "human_review"
    assert any(i.code == "api_budget_exhausted" for i in result.issues)
    assert client.client.responses.calls == []


def test_timeout_retry_is_bounded_and_charged():
    timeout = APITimeoutError(request=httpx.Request("POST", "https://example.invalid"))
    client = api([timeout, timeout], retries=1)
    result = run_claim(claim(), "live", api=client)
    assert result.decision.route == "human_review"
    assert len(client.client.responses.calls) == 2
    assert len(result.usage) == 2
    assert client.spent > 0
    assert all(u["status"] == "api_timeout" for u in result.usage)


@pytest.mark.parametrize("status,error_type,body,expected", [(429, RateLimitError, {"code": "insufficient_quota"}, "api_quota_exhausted"),
    (500, InternalServerError, {}, "api_http_error")])
def test_quota_and_outage(status, error_type, body, expected):
    req = httpx.Request("POST", "https://example.invalid")
    exc = error_type("simulated", response=httpx.Response(status, request=req), body=body)
    client = api([exc])
    result = run_claim(claim(), "live", api=client)
    assert result.decision.route == "human_review"
    assert result.usage[0]["status"] == expected
    assert result.usage[0]["http_status"] == status


def test_live_without_configuration_is_explicit(monkeypatch):
    from src.api import live_extractor
    live_extractor.cache_clear()
    for name in ("LLM_API_KEY", "LLM_MODEL", "API_BUDGET_USD", "API_INPUT_USD_PER_MILLION", "API_OUTPUT_USD_PER_MILLION"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("src.api.load_dotenv", lambda: None)
    result = run_claim(claim(), "live")
    assert result.decision.route == "human_review"
    assert any(i.code == "api_configuration_invalid" for i in result.issues)
    assert result.mode == "live"
    live_extractor.cache_clear()


@pytest.mark.parametrize("base_url,actor", [
    (None, None),
    ("https://api.xingchiapi.com/v1/", "local-image-extension"),
])
def test_provider_configuration_routes_authenticated_structured_extraction(monkeypatch, base_url, actor):
    from functools import partial
    from openai import OpenAI
    monkeypatch.setattr("src.api.load_dotenv", lambda: None)
    monkeypatch.setenv("LLM_TRANSPORT", "responses")
    settings = {"LLM_API_KEY": "test-provider-token", "LLM_MODEL": "gpt-6.1-sol",
                "API_BUDGET_USD": "0.10", "API_INPUT_USD_PER_MILLION": "1",
                "API_OUTPUT_USD_PER_MILLION": "5", "API_REASONING_EFFORT": "none"}
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    for name, value in (("LLM_BASE_URL", base_url), ("LLM_ACTOR_AUTHORIZATION", actor)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    endpoint = (base_url or "https://api.openai.com/v1").rstrip("/")

    def serve(request):
        assert str(request.url) == endpoint + "/responses"
        assert request.headers["authorization"] == "Bearer test-provider-token"
        assert request.headers.get("x-openai-actor-authorization") == actor
        payload = json.loads(request.content)
        assert payload["model"] == "gpt-6.1-sol"
        return httpx.Response(200, json={
            "id": "resp_test", "object": "response", "created_at": 0,
            "status": "completed", "model": "gpt-6.1-sol",
            "output": [{"id": "msg_test", "type": "message", "status": "completed",
                        "role": "assistant", "content": [{"type": "output_text", "annotations": [],
                        "text": valid_fields().model_dump_json()}]}],
            "usage": {"input_tokens": 100, "output_tokens": 30, "total_tokens": 130},
        })

    with httpx.Client(transport=httpx.MockTransport(serve)) as http_client:
        monkeypatch.setattr("openai.OpenAI", partial(OpenAI, http_client=http_client))
        client = ResponsesExtractor(APIConfig.from_env())
        result = run_claim(claim(), "live", api=client)
    assert result.decision.eligible_amount_eur == Decimal("1550.00")
    assert result.usage[0]["returned_model"] == "gpt-6.1-sol"


def test_unconfirmed_provider_prices_prevent_paid_requests(monkeypatch):
    monkeypatch.setattr("src.api.load_dotenv", lambda: None)
    monkeypatch.setenv("LLM_API_KEY", "test-provider-token")
    monkeypatch.setenv("LLM_MODEL", "gpt-6.1-sol")
    monkeypatch.setenv("API_INPUT_USD_PER_MILLION", "")
    monkeypatch.setenv("API_OUTPUT_USD_PER_MILLION", "")
    with pytest.raises(APIError, match="api_configuration_invalid"):
        APIConfig.from_env()


def test_original_structured_sources_and_form_field_mapping():
    for c in load_cases(ROOT):
        result = run_claim(c)
        validate_provenance(c, result.store.evidences)
        form = next(e for e in result.store.evidences if e.source_type == "form")
        original = json.loads(form.claim)
        assert original["estimated_amount_eur"] == int(c.declared_amount)
        assert "estimated_amount_eur" not in original["incident"]
        assert form.attributes["source_fields"]["declared_amount"] == "/estimated_amount_eur"
        assert form.attributes["source_fields"]["description"] == "/incident/description"


def test_sample_inline_sources_preserve_original_coverage_and_nested_amount():
    raw = json.loads((ROOT / "sample-claim/claim.json").read_text())
    c = from_uploads(raw, [("repair-estimate.txt", (ROOT / "sample-claim/repair-estimate.txt").read_bytes())], ROOT)
    raw["policy"]["coverage"] = "changed after intake"
    raw["incident"]["description"] = "changed after intake"
    extraction = extract_claim(c)
    validate_provenance(c, extraction.evidences)
    form = next(e for e in extraction.evidences if e.source_type == "form")
    policy = next(e for e in extraction.evidences if e.source_type == "contract")
    assert form.source_ref == "claim.json#"
    assert form.attributes["source_fields"]["declared_amount"] == "/incident/estimated_amount_eur"
    assert "incident_type" not in form.attributes
    assert json.loads(form.claim)["incident"]["description"] == c.description
    assert json.loads(policy.claim)["coverage"] == "dommages collision"
    assert policy.attributes["coverage"] == ["collision_damage"]
    assert policy.source_ref == "claim.json#/policy"


@pytest.mark.parametrize("reference", ["absent.json#/0", "synthetic-dataset/policies.json#/999",
    "synthetic-dataset/policies.json#/01", "synthetic-dataset/policies.json#/~2", "synthetic-dataset/policies.json#/%FF"])
def test_dangling_policy_sources_are_blocking_not_evidence(reference):
    c = claim()
    c.policy["_source_ref"] = reference
    result = run_claim(c)
    assert result.decision.route == "human_review"
    assert not any(e.source_type == "contract" for e in result.store.evidences)
    assert any(i.code == "invalid_provenance" and i.blocking for i in result.issues)


@pytest.mark.parametrize("fact,value", [("description", "fabricated description"), ("declared_amount", Decimal("9999"))])
def test_normalized_form_cannot_outgrow_its_original_source(fact, value):
    c = claim()
    setattr(c, fact, value)
    result = run_claim(c)
    assert result.decision.route == "human_review"
    assert not any(e.source_type == "form" for e in result.store.evidences)
    assert any(i.code == "invalid_provenance" and i.blocking for i in result.issues)


def test_missing_original_snapshots_never_reconstructed_from_normalized_facts():
    c = claim()
    c.source_documents = {}
    result = run_claim(c)
    assert result.decision.route == "human_review"
    assert not any(e.source_type in {"form", "contract"} for e in result.store.evidences)
    assert any(i.code == "invalid_provenance" and i.blocking for i in result.issues)


@pytest.mark.parametrize("change", ["dangling_field", "wrong_field", "wrong_value", "wrong_excerpt", "missing_mapping", "wrong_source"])
def test_structured_provenance_rejects_fabricated_evidence(change):
    c = claim()
    evidence = next(e for e in extract_claim(c).evidences if e.source_type == "form").model_copy(deep=True)
    if change == "dangling_field":
        evidence.attributes["source_fields"]["declared_amount"] = "/incident/estimated_amount_eur"
    elif change == "wrong_field":
        evidence.attributes["source_fields"]["incident_type"] = "/incident/description"
    elif change == "wrong_value":
        evidence.attributes["description"] = "fabricated description"
    elif change == "wrong_excerpt":
        evidence.claim = c.description
    elif change == "missing_mapping":
        del evidence.attributes["source_fields"]
    else:
        evidence.source_ref = "absent.json#/incident"
    with pytest.raises(ValueError):
        validate_provenance(c, [evidence])


def test_json_pointer_escapes_and_percent_encoding_resolve_original_values():
    c = claim()
    original = json.loads((ROOT / "synthetic-dataset/claims.json").read_text())[0]
    c.source_documents["custom.json"] = {"claims/with~escapes": [original]}
    c.claim_source_ref = "custom.json#/%63laims~1with~0escapes/0"
    c.policy["custom/field~name"] = "source value"
    policies = c.source_documents["synthetic-dataset/policies.json"]
    policies[0]["custom/field~name"] = "source value"
    extraction = extract_claim(c)
    assert not any(i.code == "invalid_provenance" for i in extraction.issues)
    validate_provenance(c, extraction.evidences)
    policy = next(e for e in extraction.evidences if e.source_type == "contract")
    assert policy.attributes["source_fields"]["custom/field~name"] == "/custom~1field~0name"


@pytest.mark.parametrize("change", ["absent_file", "past_end", "wrong_lines", "reverse_lines", "wrong_quote",
    "quote_outside_range", "wrong_excerpt", "wrong_amount", "missing_quotes", "wrong_hash"])
def test_document_provenance_rejects_invalid_lines_quotes_and_values(change):
    c = claim()
    c.attachments = [make_attachment("estimate.txt", b"Administrative header\nMontant total TTC: 1850 EUR\nDate du devis: 2026-11-18\nZone: left side\n")]
    evidence = next(e for e in extract_claim(c).evidences if e.source_type == "pdf").model_copy(deep=True)
    if change == "absent_file":
        evidence.source_ref = "missing.txt#L2-L4"
    elif change == "past_end":
        evidence.source_ref = "estimate.txt#L2-L99"
    elif change == "wrong_lines":
        evidence.source_ref = "estimate.txt#L1-L1"
    elif change == "reverse_lines":
        evidence.source_ref = "estimate.txt#L4-L2"
    elif change == "wrong_quote":
        evidence.attributes["source_quotes"]["zone"] = "Zone: right side"
        evidence.attributes["zone"] = "right side"
        evidence.claim = evidence.claim.replace("left side", "right side")
    elif change == "quote_outside_range":
        evidence.source_ref = "estimate.txt#L2-L3"
    elif change == "wrong_excerpt":
        evidence.claim = "fabricated summary"
    elif change == "wrong_amount":
        evidence.attributes["amount_eur"] = "9999"
    elif change == "missing_quotes":
        del evidence.attributes["source_quotes"]
    else:
        evidence.attributes["document_sha256"] = "0" * 64
    with pytest.raises(ValueError):
        validate_provenance(c, [evidence])


def test_replacement_history_still_resolves_retained_original_document():
    c = claim(2)
    before = run_claim(c)
    old = c.attachments[-1]
    c.attachments.append(make_attachment("corrected.txt", b"Montant total TTC: 9800 EUR\nDate du devis: 2026-11-26\n", replaces=old.sha256))
    after = run_claim(c, previous=before)
    validate_provenance(c, after.store.evidences)
    assert any(e.attributes.get("document_sha256") == old.sha256 for e in after.store.evidences)


def test_reassessment_without_new_documents_is_idempotent():
    """Re-running the same evidence must not degrade the decision or duplicate blockers."""
    c = claim(2)
    before = run_claim(c)
    after = run_claim(c, previous=before)
    assert after.revision == 2
    assert after.decision.model_dump() == before.decision.model_dump()
    assert len(after.decision.blockers) == len(set(after.decision.blockers))
    assert not any(i.code == "unresolved_contradiction" for i in after.issues)
    # The contradiction is still reported, from the evidence itself rather than a synthetic issue.
    assert after.decision.fraud_signals
    assert after.decision.assessment_status == before.decision.assessment_status


def test_forged_historical_pdf_evidence_is_blocked_at_pipeline_boundary():
    c = claim()
    previous = run_claim(c)
    prior = next(e for e in previous.store.evidences if e.source_type == "pdf").model_copy(deep=True)
    prior.evidence_id = "ev-forged-history"
    prior.source_ref = "estimate.txt#L999-L1000"
    previous.store.evidences.append(prior)
    result = run_claim(c, previous=previous)
    assert result.decision.route == "human_review"
    assert any(i.code == "invalid_provenance" and i.blocking for i in result.issues)
    assert not any(e.evidence_id == "ev-forged-history" for e in result.store.evidences)


@pytest.mark.parametrize("content", [b"header\rMontant total TTC: 1850 EUR\rDate du devis: 2026-11-18\r",
    b"header\r\nMontant total TTC: 1850 EUR\r\nDate du devis: 2026-11-18\r\n"])
def test_document_line_references_follow_native_line_endings(content):
    c = claim()
    c.attachments = [make_attachment("estimate.txt", content)]
    extraction = extract_claim(c)
    evidence = next(e for e in extraction.evidences if e.source_type == "pdf")
    assert evidence.source_ref == "estimate.txt#L2-L3"
    validate_provenance(c, extraction.evidences)

@pytest.mark.parametrize("ending", ["\r\n", "\r"])
def test_zone_field_is_extracted_from_windows_line_endings(ending):
    body = ending.join(["DOCUMENT SYNTHETIQUE", "Zone : aile avant gauche",
                        "Montant total TTC : 1850 EUR", "Date du devis : 2026-11-18", ""])
    c = claim()
    c.attachments = [make_attachment("estimate.txt", body.encode("utf-8"))]
    extraction = extract_claim(c)
    evidence = next(e for e in extraction.evidences if e.source_type == "pdf")
    assert evidence.attributes["zone"] == "aile avant gauche"
    assert evidence.attributes["source_quotes"]["zone"] == "Zone : aile avant gauche"
    validate_provenance(c, extraction.evidences)


def test_quote_cannot_use_unrelated_numbers_to_support_amount():
    fields = valid_fields().model_copy(update={"amount_eur": "2026", "amount_quote": "Date du devis: 2026-11-18"})
    result = run_claim(claim(), "live", api=api([response(fields)]))
    assert result.decision.route == "human_review"
    assert not any(e.source_type == "pdf" for e in result.store.evidences)
    assert any(i.code == "extraction_failed" and i.blocking for i in result.issues)
