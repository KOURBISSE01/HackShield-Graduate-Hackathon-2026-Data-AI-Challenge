"""Local loading of the supplied synthetic contract's clause registry."""
import re
from pathlib import Path

from .models import PolicyClause


def load_clauses(path: Path) -> dict[str, PolicyClause]:
    """Parse clause headings into a registry with stable line references."""
    text = path.read_text(encoding="utf-8")
    try:
        label = path.resolve().relative_to(Path.cwd())
    except ValueError:
        label = path
    headings = list(re.finditer(r"^## Clause (C-\d{2})[^\n]*$", text, re.MULTILINE))
    clauses: dict[str, PolicyClause] = {}
    for index, heading in enumerate(headings):
        clause_id = heading[1]
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        body = text[heading.end():end].strip()
        if clause_id in clauses or not body:
            raise ValueError(f"Duplicate or empty clause {clause_id}")
        line = text.count("\n", 0, heading.start()) + 1
        clauses[clause_id] = PolicyClause(
            clause_id=clause_id, text=body, source_ref=f"{label.as_posix()}#L{line}",
        )
    if not clauses:
        raise ValueError("No supported clause headings found")
    return clauses
