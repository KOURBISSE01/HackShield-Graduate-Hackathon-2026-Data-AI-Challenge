"""Safe fixture and upload intake. No arbitrary server-path upload API."""
import hashlib
import json
from collections.abc import Iterable
from copy import deepcopy
from pathlib import Path
from decimal import Decimal
from pydantic import ValidationError
from src.models import Attachment, ClaimInput, Issue

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 30 * 1024 * 1024
MAX_ATTACHMENTS = 20
MAX_JSON_BYTES = 1 * 1024 * 1024


class IntakeError(ValueError):
    pass


def make_attachment(name: str, content: bytes, replaces: str | None = None) -> Attachment:
    if not name or Path(name).name != name or "\\" in name:
        raise IntakeError("Attachment names must be plain filenames")
    if not content or len(content) > MAX_FILE_BYTES:
        raise IntakeError("Attachment is empty or exceeds 10 MiB")
    suffix = Path(name).suffix.lower()
    if suffix == ".txt":
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise IntakeError("TXT must be UTF-8") from exc
        if "\x00" in text:
            raise IntakeError("TXT contains binary content")
        kind = "txt"
    elif suffix == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise IntakeError("PDF signature does not match extension")
        kind = "pdf"
    elif suffix in {".png", ".jpg", ".jpeg", ".svg"}:
        signatures = {".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff"}
        if suffix in signatures and not content.startswith(signatures[suffix]):
            raise IntakeError("Image signature does not match extension")
        if suffix == ".svg" and b"<svg" not in content[:4096]:
            raise IntakeError("Invalid SVG content")
        # Images are recorded, not parsed/rendered: vision is not implemented.
        kind = "image"
    else:
        raise IntakeError("Unsupported attachment; use TXT, PDF, PNG, JPEG or SVG")
    return Attachment(name=name, content=content, kind=kind,
                      sha256=hashlib.sha256(content).hexdigest(), replaces=replaces)


def _limits(files: Iterable[tuple[str, bytes]]) -> None:
    count = 0
    total = 0
    names = set()
    for name, content in files:
        count += 1
        total += len(content)
        if not content or len(content) > MAX_FILE_BYTES:
            raise IntakeError("Attachment is empty or exceeds 10 MiB")
        names.add(name)
    if count > MAX_ATTACHMENTS or total > MAX_TOTAL_BYTES:
        raise IntakeError("Maximum 20 attachments and 30 MiB per claim")
    if len(names) != count:
        raise IntakeError("Duplicate attachment filenames")


def validate_attachments(attachments) -> None:
    """Validate the complete retained attachment set, including superseded originals."""
    _limits((attachment.name, attachment.content) for attachment in attachments)


def merge_revision_attachments(claim: ClaimInput, additions: list[Attachment]) -> ClaimInput:
    """Validate additions against the retained set; never mutate the successful claim."""
    names = {attachment.name for attachment in claim.attachments}
    for attachment in additions:
        if attachment.name in names:
            raise IntakeError(
                f"Attachment filename already retained: {attachment.name}; choose a unique filename"
            )
        names.add(attachment.name)
    retained = [*claim.attachments, *additions]
    validate_attachments(retained)
    return claim.model_copy(update={"attachments": retained}) if additions else claim

def _normalize(raw: dict, attachments: list[Attachment], issues: list[Issue], root: Path,
               *, source_documents: dict, claim_source_ref: str) -> ClaimInput:
    if not isinstance(raw, dict):
        raise IntakeError("Claim must be a JSON object")
    try:
        incident = raw["incident"]
        if not isinstance(incident, dict):
            raise IntakeError("incident must be an object")
        policy = raw.get("policy")
        policy_ref = f"{claim_source_ref}/policy"
        documents = deepcopy(source_documents)
        if policy is None:
            policies = json.loads((root / "synthetic-dataset/policies.json").read_text())
            documents.setdefault("synthetic-dataset/policies.json", deepcopy(policies))
            match = next(((i, p) for i, p in enumerate(policies) if p["policy_id"] == raw.get("policy_id")), None)
            policy = match[1] if match else None
            if match:
                policy_ref = f"synthetic-dataset/policies.json#/{match[0]}"
        if not isinstance(policy, dict):
            raise IntakeError("Unknown or invalid policy")
        policy = dict(policy)
        coverage = policy.get("coverage", [])
        if isinstance(coverage, str):
            policy["coverage"] = ["collision_damage" if coverage == "dommages collision" else coverage]
        # Only normalize documented demo wording; never infer event type from a filename.
        event_type = incident.get("type", "unknown")
        amount = raw.get("estimated_amount_eur", incident.get("estimated_amount_eur"))
        if isinstance(amount, bool) or amount is None:
            raise IntakeError("A valid declared amount is required")
        policy["_source_ref"] = policy_ref
        return ClaimInput(claim_id=raw["claim_id"], incident_date=incident["date"],
                          incident_type=event_type, description=incident["description"],
                          declared_amount=Decimal(str(amount)), policy=policy,
                          source_documents=documents, claim_source_ref=claim_source_ref,
                          attachments=attachments, issues=issues)
    except (KeyError, TypeError, ValueError, ArithmeticError, ValidationError) as exc:
        raise IntakeError(f"Invalid claim: {exc}") from exc


def _validate_json_size(raw: object) -> None:
    try:
        size = len(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    except (TypeError, ValueError) as exc:
        raise IntakeError("Claim JSON is not valid JSON data") from exc
    if size > MAX_JSON_BYTES:
        raise IntakeError("Claim JSON exceeds 1 MiB")


def from_uploads(raw: dict, files: list[tuple[str, bytes]], root: Path) -> ClaimInput:
    """Upload metadata never causes server files to be opened."""
    _validate_json_size(raw)
    _limits(files)
    attachments = [make_attachment(n, c) for n, c in files]
    issues = []
    declared = raw.get("attachments", []) if isinstance(raw, dict) else []
    names = {a.name for a in attachments}
    if not isinstance(declared, list):
        raise IntakeError("attachments must be a list")
    for entry in declared:
        path = entry if isinstance(entry, str) else entry.get("path") if isinstance(entry, dict) else None
        if not isinstance(path, str):
            raise IntakeError("Invalid attachment reference")
        name = Path(path).name
        if name not in names:
            issues.append(Issue(code="missing_document", message=f"Missing attachment: {name}", source_ref=name))
    return _normalize(raw, attachments, issues, root,
                      source_documents={"claim.json": deepcopy(raw)}, claim_source_ref="claim.json#")


def load_cases(root: Path) -> list[ClaimInput]:
    """Resolve trusted fixture references inside data/, including ../sample-claim."""
    root = root.resolve()
    claim_file = root / "synthetic-dataset/claims.json"
    raw_cases = json.loads(claim_file.read_text())
    source_documents = {"synthetic-dataset/claims.json": deepcopy(raw_cases)}
    cases = []
    for index, raw in enumerate(raw_cases):
        files = []
        issues = []
        for entry in raw["attachments"]:
            target = (claim_file.parent / entry).resolve()
            if not target.is_relative_to(root):
                raise IntakeError("Fixture attachment escapes data root")
            try:
                if target.stat().st_size > MAX_FILE_BYTES:
                    raise IntakeError("Fixture attachment exceeds 10 MiB")
                files.append((target.name, target.read_bytes()))
            except OSError:
                issues.append(Issue(code="missing_document", message=f"Missing attachment: {target.name}", source_ref=target.name))
        _limits(files)
        cases.append(_normalize(raw, [make_attachment(n, c) for n, c in files], issues, root,
                                source_documents=source_documents,
                                claim_source_ref=f"synthetic-dataset/claims.json#/{index}"))
    return cases
