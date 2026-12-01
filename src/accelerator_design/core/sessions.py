"""Validated continuation records; frozen parent segments are never rewritten."""
from __future__ import annotations

import json
from pathlib import Path

from .records import digest
from .llm import TokenRecord, TokenUsage


def load_previous(path):
    path = Path(path).resolve()
    data = json.loads(path.read_text())
    unsigned = dict(data)
    claimed = unsigned.pop("selection_digest", None)
    if not claimed or digest(unsigned) != claimed or not data.get("frozen_at"):
        raise ValueError("Only intact, finalized session segments can be continued")
    if data.get("schema") != 2 or not data.get("cli_arguments"):
        raise ValueError("Legacy runs cannot be resumed; start a new session")
    if data["status"] not in ("paused", "completed"):
        raise ValueError("Only paused or completed sessions can continue")
    if not data.get("selected") or not data.get("baseline"):
        raise ValueError("No verified incumbent; start a new session")
    if any((path.parent.parent / name).exists() for name in ("plan.json", "selection_manifest.json", "heldout.json")):
        raise ValueError("Comparison and held-out experiments cannot be continued adaptively")
    if (path.parent / "continued-to.json").exists():
        raise ValueError("This segment already has a continuation; select the latest segment")
    data["source_run"] = str(path)
    return data


def restore_usage(tracker, usage):
    tracker.records = [TokenRecord(**dict(r, usage=TokenUsage(**r["usage"])))
                       for r in usage.get("records", [])]
    tracker.blocked = usage.get("blocked", False)
    if tracker.total_tokens != usage.get("accounted_tokens", 0):
        raise ValueError("Saved token accounting is inconsistent")
    if abs(tracker.total_cost_usd - usage.get("estimated_cost_usd", 0)) > 1e-9:
        raise ValueError("Saved dollar accounting is inconsistent")
    tracker.check_budget()
