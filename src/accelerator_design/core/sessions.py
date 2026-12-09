"""Validated continuation records; frozen parent segments are never rewritten."""
from __future__ import annotations

import json
import math
from pathlib import Path

from .records import digest
from .llm import TokenRecord, TokenUsage
from .provenance import implementation_identity, verify_implementation
from ..tools.evaluator import evaluation_fingerprint
from ..agents.methods import AGENT_METHODS


def continuation_budget_issue(data):
    if data.get('usage', {}).get('blocked'):
        return 'Uncertain or overrun usage blocks continuation; inspect the accounting records'
    saved = data.get('cli_arguments') or {}
    remaining = saved.get('wall_seconds', math.inf) - data.get('wall_seconds', 0)
    required = saved.get('model_timeout', 0) if data.get('config', {}).get('method') in AGENT_METHODS else 0
    if remaining <= 0 or remaining < required:
        return 'Insufficient session wall time remains; start a new session'
    if (data.get('tool_calls') or 0) >= saved.get('tool_calls', math.inf):
        return 'Session tool-call budget exhausted; start a new session'
    return None


def load_previous(path):
    path = Path(path).resolve()
    data = json.loads(path.read_text())
    unsigned = dict(data)
    claimed = unsigned.pop("selection_digest", None)
    if not claimed or digest(unsigned) != claimed or not data.get("frozen_at"):
        raise ValueError("Only intact, finalized session segments can be continued")
    if data.get("schema") != 2 or not data.get("cli_arguments"):
        raise ValueError("Legacy runs cannot be resumed; start a new session")
    if data.get('implementation') is not None:
        verify_implementation(data['implementation'])
        if data['implementation'] != implementation_identity():
            raise ValueError('Agent or controller implementation changed; start a new session')
    if data["status"] not in ("paused", "completed", "budget_stopped"):
        raise ValueError("Only paused, completed or budget-stopped sessions can continue")
    issue = continuation_budget_issue(data)
    if issue:
        raise ValueError(issue)
    if not data.get("selected") or not data.get("baseline"):
        raise ValueError("No verified incumbent; start a new session")
    if any((path.parent.parent / name).exists() for name in ("plan.json", "selection_manifest.json", "heldout.json")):
        raise ValueError("Comparison and held-out experiments cannot be continued adaptively")
    if (path.parent / "continued-to.json").exists():
        claim = json.loads((path.parent / "continued-to.json").read_text())
        if claim.get('kind') == 'selection_freeze':
            raise ValueError("Selection frozen for held-out evaluation; start a new session")
        raise ValueError("This segment already has a continuation; select the latest segment")
    baseline = data["baseline"]
    if "evaluation_settings" in baseline or "tool_versions" in baseline:
        settings, versions = baseline.get("evaluation_settings"), baseline.get("tool_versions")
        if not settings or not versions:
            raise ValueError("Saved evaluator metadata is incomplete; start a new session")
        if evaluation_fingerprint(settings, versions) != baseline.get("config_hash"):
            raise ValueError("Evaluator implementation changed; start a new session")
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


def revised_limits(saved, token_limit=None, dollar_limit=None):
    """An explicit total-limit increase never erases previously accounted usage."""
    old_tokens = saved.get("tokens")
    old_dollars = saved.get("dollars_per_run")
    if token_limit is not None:
        if type(token_limit) is not int or token_limit < old_tokens:
            raise ValueError("The revised total token limit must be an integer at least as large as the original")
    if dollar_limit is not None:
        if old_dollars is None or not math.isfinite(dollar_limit) or dollar_limit < old_dollars:
            raise ValueError("The revised total dollar limit must be finite and at least as large as the original")
    return (old_tokens if token_limit is None else token_limit,
            old_dollars if dollar_limit is None else dollar_limit)


def continuation_attempt_limit(previous, additional):
    if type(additional) is not int or not 1 <= additional <= 1000:
        raise ValueError("Invalid additional attempt limit")
    used = len(previous['attempts'])
    original = previous['config']['candidate_limit']
    limit = used + additional if previous['status'] == 'completed' or used >= original else original
    if limit > 1000:
        raise ValueError("Continued sessions support at most 1000 total attempts")
    return limit
