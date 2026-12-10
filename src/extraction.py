"""Local native-text extraction and optional live semantic document extraction."""
import re
import json
import hashlib
from bisect import bisect_right
from datetime import date
from decimal import Decimal, InvalidOperation
from io import BytesIO
from urllib.parse import unquote
from pypdf import PdfReader
from pypdf.errors import PdfReadError
from src.api import APIError, DocumentFields, live_extractor
from src.models import ClaimInput, Evidence, Extraction, Issue

MAX_TEXT = 20000
MAX_PAGES = 20
AMOUNT = re.compile(r"(?:Montant\s+total\s+TTC|Total\s*(?:TTC)?|Amount)\s*:\s*([0-9]+(?:[.,][0-9]{1,2})?)\s*(?:EUR|€)", re.I)
ESTIMATE_DATE = re.compile(r"(?:Date\s+du\s+devis|Estimate\s+date)\s*:\s*(\d{4}-\d{2}-\d{2})", re.I)
ZONE = re.compile(r"^[ \t]*Zone[ \t]*:[ \t]*([^\r\n]+?)[ \t]*$", re.I | re.M)


def _evidence(kind: str, ref: str, claim: str, attrs: dict, ident: str) -> Evidence:
    return Evidence(evidence_id=f"ev-{ident}", source_type=kind,
                    source_ref=ref, claim=claim, confidence=1.0, attributes=attrs)


def _native_text(attachment) -> str:
    if attachment.kind == "txt":
        # Normalize CRLF/CR so line anchors and quotes are platform-independent.
        return attachment.content.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    reader = PdfReader(BytesIO(attachment.content), strict=True)
    if reader.is_encrypted:
        raise ValueError("Encrypted PDF is unsupported")
    if len(reader.pages) > MAX_PAGES:
        raise ValueError("PDF exceeds 20 pages")
    chunks = []
    length = 0
    for index, page in enumerate(reader.pages, 1):
        chunk = f"[Page {index}]\n" + (page.extract_text() or "")
        length += len(chunk)
        if length > MAX_TEXT:
            raise ValueError("Document text exceeds 20000 characters")
        chunks.append(chunk)
    return "\n".join(chunks)


def _number(value: str) -> str:
    number = Decimal(value.replace(",", "."))
    if not number.is_finite() or number < 0 or number.as_tuple().exponent < -2 or number > Decimal("9999999999.99"):
        raise ValueError("Invalid EUR amount")
    return str(number)


def local_fields(text: str) -> DocumentFields:
    amounts, dates, zones = list(AMOUNT.finditer(text)), list(ESTIMATE_DATE.finditer(text)), list(ZONE.finditer(text))
    # Contradictory or repeated fields require review, not first-match guessing.
    if len(amounts) > 1 or len(dates) > 1 or len(zones) > 1:
        raise ValueError("Ambiguous duplicate fields in document")
    amount, day, zone = (items[0] if items else None for items in (amounts, dates, zones))
    return DocumentFields(amount_eur=_number(amount[1]) if amount else None,
                          amount_quote=amount[0] if amount else None,
                          estimate_date=date.fromisoformat(day[1]).isoformat() if day else None,
                          date_quote=day[0] if day else None,
                          zone=zone[1] if zone else None, zone_quote=zone[0] if zone else None)


def _validated_fields(fields: DocumentFields, text: str) -> dict:
    attrs = {}
    for key, value, quote in (("amount_eur", fields.amount_eur, fields.amount_quote),
                              ("estimate_date", fields.estimate_date, fields.date_quote),
                              ("zone", fields.zone, fields.zone_quote)):
        if value is None:
            if quote is not None:
                raise ValueError("Quote without extracted fact")
            continue
        if not quote or quote not in text:
            raise ValueError("Extracted fact lacks an exact source quote")
        if key == "amount_eur":
            value = _number(value)
            amounts = list(AMOUNT.finditer(quote))
            if len(amounts) != 1 or Decimal(_number(amounts[0][1])) != Decimal(value):
                raise ValueError("Amount is not supported by its labeled source quote")
        elif key == "estimate_date":
            value = date.fromisoformat(value).isoformat()
            dates = list(ESTIMATE_DATE.finditer(quote))
            if len(dates) != 1 or dates[0][1] != value:
                raise ValueError("Date is not supported by its labeled source quote")
        else:
            zones = list(ZONE.finditer(quote))
            if len(zones) != 1 or zones[0][1] != value:
                raise ValueError("Zone is not supported by its labeled source quote")
        attrs[key] = value
    return attrs


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _pointer(value, pointer: str):
    if not isinstance(pointer, str) or re.fullmatch(r"(?:/(?:[^~]|~[01])*)*", pointer) is None:
        raise ValueError("Invalid JSON pointer")
    for token in pointer.split("/")[1:]:
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and token in value:
            value = value[token]
        elif isinstance(value, list) and re.fullmatch(r"0|[1-9]\d*", token) and int(token) < len(value):
            value = value[int(token)]
        else:
            raise ValueError("JSON pointer does not resolve to a source value")
    return value


def _structured_source(claim: ClaimInput, reference: str):
    if not isinstance(reference, str):
        raise ValueError("Invalid structured source reference")
    source, separator, fragment = reference.partition("#")
    if not separator or "#" in fragment or re.search(r"%(?![0-9a-fA-F]{2})", fragment):
        raise ValueError("Invalid structured source reference")
    if source not in claim.source_documents:
        raise ValueError("Structured source snapshot is unavailable")
    try:
        pointer = unquote(fragment, errors="strict")
    except UnicodeDecodeError as exc:
        raise ValueError("Invalid source pointer encoding") from exc
    return _pointer(claim.source_documents[source], pointer)


def _form_mapping(source: dict) -> dict[str, str]:
    mapping = {"incident_date": "/incident/date", "description": "/incident/description",
               "declared_amount": "/estimated_amount_eur" if "estimated_amount_eur" in source
               else "/incident/estimated_amount_eur"}
    if isinstance(source.get("incident"), dict) and "type" in source["incident"]:
        mapping["incident_type"] = "/incident/type"
    if "policy_id" in source:
        mapping["policy_id"] = "/policy_id"
    return mapping


def _supported_value(key: str, value, original) -> bool:
    if key in {"declared_amount", "deductible_eur"}:
        if isinstance(original, bool) or not isinstance(original, (str, int, float, Decimal)):
            return False
        try:
            return Decimal(_number(str(value))) == Decimal(_number(str(original)))
        except (ValueError, InvalidOperation):
            return False
    if key == "coverage" and isinstance(original, str):
        original = ["collision_damage" if original == "dommages collision" else original]
    return _json(value) == _json(original)


def _validate_structured(claim: ClaimInput, evidence: Evidence) -> None:
    expected_ref = claim.claim_source_ref if evidence.source_type == "form" else claim.policy.get("_source_ref")
    if evidence.source_ref != expected_ref:
        raise ValueError("Structured evidence references the wrong claim or policy")
    source = _structured_source(claim, evidence.source_ref)
    if not isinstance(source, dict) or evidence.claim != _json(source):
        raise ValueError("Structured excerpt does not match the original source object")
    attrs = evidence.attributes
    mapping = attrs.get("source_fields")
    facts = {key: value for key, value in attrs.items() if key != "source_fields"}
    if not isinstance(mapping, dict) or not facts or set(mapping) != set(facts):
        raise ValueError("Every structured fact needs a source field mapping")
    expected = (_form_mapping(source) if evidence.source_type == "form" else
                {key: "/" + key.replace("~", "~0").replace("/", "~1") for key in source if key != "_source_ref"})
    if mapping != expected:
        raise ValueError("Structured field mapping does not match the source schema")
    for key, pointer in mapping.items():
        if not _supported_value(key, facts[key], _pointer(source, pointer)):
            raise ValueError(f"Structured fact {key} is not supported by its source field")


def _validate_document(claim: ClaimInput, evidence: Evidence, texts: dict[str, str]) -> None:
    reference = re.fullmatch(r"(.+)#L([1-9]\d*)(?:-L?([1-9]\d*))?", evidence.source_ref)
    if reference is None:
        raise ValueError("Invalid document line reference")
    name, first, last = reference.groups()
    attachments = [a for a in claim.attachments if a.name == name]
    if len(attachments) != 1 or attachments[0].kind not in {"txt", "pdf"}:
        raise ValueError("Document source is unavailable or ambiguous")
    attachment = attachments[0]
    if hashlib.sha256(attachment.content).hexdigest() != attachment.sha256:
        raise ValueError("Retained document content does not match its recorded digest")
    if name not in texts:
        texts[name] = _native_text(attachment)
    text = texts[name]
    if len(text) > MAX_TEXT:
        raise ValueError("Document exceeds text limit")
    lines = text.splitlines(keepends=True)
    first, last = int(first), int(last or first)
    if not 1 <= first <= last <= len(lines):
        raise ValueError("Document source line range does not exist")
    excerpt = "".join(lines[first - 1:last])
    attrs = evidence.attributes
    quotes = attrs.get("source_quotes")
    facts = {key: value for key, value in attrs.items() if key not in {"source_quotes", "document_sha256", "replaces"}}
    if (not facts or not isinstance(quotes, dict) or set(quotes) != set(facts)
            or not set(facts) <= {"amount_eur", "estimate_date", "zone"}):
        raise ValueError("Every document fact needs a source quote")
    ordered_quotes = [quotes[key] for key in ("amount_eur", "estimate_date", "zone") if key in quotes]
    if any(not isinstance(q, str) or not q or q not in excerpt for q in ordered_quotes):
        raise ValueError("Document quote is absent from the cited line range")
    cited_claim = " | ".join(ordered_quotes)
    full_excerpt = excerpt.rstrip("\r\n")
    if evidence.claim not in {cited_claim, full_excerpt}:
        raise ValueError("Document excerpt does not match its cited source")
    if attrs.get("document_sha256") != attachment.sha256 or attrs.get("replaces") != attachment.replaces:
        raise ValueError("Document identity does not match its retained source")
    fields = DocumentFields(amount_eur=facts.get("amount_eur"), amount_quote=quotes.get("amount_eur"),
                            estimate_date=facts.get("estimate_date"), date_quote=quotes.get("estimate_date"),
                            zone=facts.get("zone"), zone_quote=quotes.get("zone"))
    if _validated_fields(fields, excerpt) != facts:
        raise ValueError("Document facts do not match their source quotes")


def validate_provenance(claim: ClaimInput, evidences: list[Evidence]) -> None:
    """Resolve retained sources and verify facts/excerpts; not source authenticity or visual analysis.

    JSON pointers address original intake snapshots. Document lines address decoded TXT
    or native PDF extraction, including its page markers, not rendered page coordinates.
    """
    texts = {}
    ids = set()
    for evidence in evidences:
        if evidence.evidence_id in ids:
            raise ValueError("Duplicate evidence IDs")
        ids.add(evidence.evidence_id)
        try:
            if evidence.source_type in {"form", "contract"}:
                _validate_structured(claim, evidence)
            elif evidence.source_type == "pdf":
                _validate_document(claim, evidence, texts)
            else:
                raise ValueError("Unsupported evidence source type for verified extraction")
        except (UnicodeError, OSError, PdfReadError, InvalidOperation) as exc:
            raise ValueError("Retained source could not be verified") from exc


def extract_claim(claim: ClaimInput, mode: str = "local", api=None) -> Extraction:
    if mode not in {"local", "live"}:
        raise ValueError("Unsupported extraction mode")
    result = Extraction(mode=mode)
    try:
        source = _structured_source(claim, claim.claim_source_ref)
        if not isinstance(source, dict):
            raise ValueError("Claim source must be an object")
        mapping = _form_mapping(source)
        attrs = {"incident_date": claim.incident_date.isoformat(), "declared_amount": str(claim.declared_amount),
                 "description": claim.description}
        if "incident_type" in mapping:
            attrs["incident_type"] = claim.incident_type
        if "policy_id" in mapping:
            attrs["policy_id"] = source["policy_id"]
        attrs["source_fields"] = mapping
        form = _evidence("form", claim.claim_source_ref, _json(source), attrs, "form-incident")
        validate_provenance(claim, [form])
        result.evidences.append(form)
    except ValueError as exc:
        result.issues.append(Issue(code="invalid_provenance", message=str(exc), source_ref=claim.claim_source_ref))
    policy_ref = claim.policy.get("_source_ref", "")
    try:
        source = _structured_source(claim, policy_ref)
        if not isinstance(source, dict):
            raise ValueError("Policy source must be an object")
        policy_facts = {k: v for k, v in claim.policy.items() if k != "_source_ref"}
        policy_facts["source_fields"] = {key: "/" + key.replace("~", "~0").replace("/", "~1")
                                         for key in source if key != "_source_ref"}
        policy = _evidence("contract", policy_ref, _json(source), policy_facts, "policy-facts")
        validate_provenance(claim, [policy])
        result.evidences.append(policy)
    except ValueError as exc:
        result.issues.append(Issue(code="invalid_provenance", message=str(exc), source_ref=policy_ref))
    client = api
    if mode == "live" and client is None:
        try:
            client = live_extractor()
        except APIError as exc:
            result.issues.append(Issue(code=exc.code, message="Live extraction configuration is unavailable"))
            return result
    active_replacements = {a.replaces for a in claim.attachments if a.replaces}
    processed = set()
    for attachment in claim.attachments:
        if attachment.sha256 in processed:
            continue
        processed.add(attachment.sha256)
        if attachment.sha256 in active_replacements:
            continue  # Original remains in claim/history, explicitly superseded, not erased.
        if attachment.kind == "image":
            result.issues.append(Issue(code="unsupported_vision", message="Image recorded; no visual damage analysis performed",
                                       source_ref=attachment.name, blocking=False))
            continue
        try:
            text = _native_text(attachment)
            if len(text) > MAX_TEXT:
                raise ValueError("Document exceeds text limit")
            if len(text.strip()) < 10:
                result.issues.append(Issue(code="low_quality", message="No usable native text; scanned PDF requires OCR",
                                           source_ref=attachment.name))
                continue
            if mode == "live":
                fields, records = client.extract(text)
                result.usage.extend(records)
            else:
                fields = local_fields(text)
            attrs = _validated_fields(fields, text)
            if not attrs:
                result.issues.append(Issue(code="unrecognized_document", message="No repair estimate facts found; document not used",
                                           source_ref=attachment.name, blocking=False))
                continue
            if "amount_eur" not in attrs or "estimate_date" not in attrs:
                result.issues.append(Issue(code="extraction_failed", message="Repair amount or estimate date missing",
                                           source_ref=attachment.name))
            quotes = [q for q in (fields.amount_quote, fields.date_quote, fields.zone_quote) if q]
            starts = []
            offset = 0
            for line in text.splitlines(keepends=True):
                starts.append(offset)
                offset += len(line)
            first_line = min(bisect_right(starts, text.index(q)) for q in quotes)
            last_line = max(bisect_right(starts, text.index(q) + len(q) - 1) for q in quotes)
            attrs["document_sha256"] = attachment.sha256
            attrs["replaces"] = attachment.replaces
            attrs["source_quotes"] = {key: quote for key, quote in
                (("amount_eur", fields.amount_quote), ("estimate_date", fields.date_quote), ("zone", fields.zone_quote))
                if key in attrs}
            evidence = _evidence("pdf", f"{attachment.name}#L{first_line}-L{last_line}",
                " | ".join(quotes), attrs, f"document-{attachment.sha256[:24]}")
            _validate_document(claim, evidence, {attachment.name: text})
            result.evidences.append(evidence)
        except APIError as exc:
            result.usage.extend(exc.usage)
            result.issues.append(Issue(code=exc.code, message="Live document extraction failed; no fallback was used",
                                       source_ref=attachment.name))
        except (ValueError, UnicodeError, OSError, PdfReadError, InvalidOperation) as exc:
            result.issues.append(Issue(code="extraction_failed", message=str(exc)[:240], source_ref=attachment.name))
    return result
