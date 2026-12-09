"""Single authorized live smoke case. Never prints secrets or raw model errors."""
import json
from pathlib import Path
from src.intake import load_cases
from src.pipeline import run_claim

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    result = run_claim(load_cases(ROOT / "data")[0], mode="live")
    directory = ROOT / "results"
    directory.mkdir(exist_ok=True)
    output = directory / "live-smoke.json"
    output.write_text(result.model_dump_json(indent=2))
    summary = {"coverage": result.decision.coverage_decision, "route": result.decision.route,
               "issues": [i.code for i in result.issues], "usage": result.usage,
               "elapsed_seconds": result.elapsed_seconds,
               "live_success": bool(result.usage) and all(u["status"] == "completed" for u in result.usage)}
    print(json.dumps(summary, indent=2))
    raise SystemExit(0 if summary["live_success"] and result.decision.coverage_decision == "covered" else 1)
