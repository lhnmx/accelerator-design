"""Freeze every selection before constructing or revealing held-out cases."""
from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

from .core.controller import candidate_feasible, now
from .core.records import CandidateStore, digest, write_json
from .tools.evaluator import Evaluator
from .tools.process import ToolRunner


def verify_run(run):
    original = dict(run)
    claimed = original.pop("selection_digest", None)
    if claimed != digest(original) or not run.get("frozen_at"):
        raise ValueError("Run was changed after selection freeze")


def freeze_manifest(root, runs, planned):
    root = Path(root)
    if len(runs) != len(planned):
        raise ValueError("Every scheduled run needs an outcome before held-out evaluation")
    entries = []
    common_baselines = {}
    common_models = None
    common_policy = None
    common_spaces = {}
    run_ids = set()
    for path, expected in zip(runs, planned):
        data = json.loads(Path(path).read_text())
        verify_run(data)
        if data['run_id'] in run_ids:
            raise ValueError("Comparison run identities must be unique")
        run_ids.add(data['run_id'])
        if any(data["config"][k] != v for k, v in expected.items()):
            raise ValueError("Scheduled run identity mismatch")
        policy = {k: v for k, v in data['config'].items() if k not in ('team', 'method', 'length')}
        if common_policy is not None and common_policy != policy:
            raise ValueError("Comparison goals, constraints and exploration budgets must match")
        common_policy = policy
        length = data['config']['length']
        space = data.get('search_space')
        if length in common_spaces and common_spaces[length] != space:
            raise ValueError("Comparison architecture spaces must match at each length")
        common_spaces[length] = space
        if data["baseline"] and data["baseline"]["status"] == "pass":
            baseline = data["baseline"]
            signature = (baseline["candidate_hash"], baseline["latency"], baseline["resources"],
                         data["resource_cap"], baseline.get("tool_versions"),
                         baseline.get("synthesis_flow_hash"),
                         {k: v for k, v in baseline.get("evaluation_settings", {}).items()
                          if k != "seed"})
            length = data["config"]["length"]
            if length in common_baselines and common_baselines[length] != signature:
                raise ValueError("Comparison baseline, tools, evaluation settings or resource cap changed across methods")
            common_baselines[length] = signature
        inference = data.get("inference_settings")
        if inference is not None:
            if common_models is not None and common_models != inference:
                raise ValueError("Agent methods must use matched models, prices and inference budgets")
            common_models = inference
        entries.append({"run": str(Path(path).resolve()), "selection_digest": data["selection_digest"],
                        "scheduled": expected})
    manifest = {"frozen_at": now(), "runs": entries}
    manifest["digest"] = digest(manifest)
    path = root / "selection_manifest.json"
    if path.exists():
        raise ValueError("Selection manifest already exists; refuse to replace")
    write_json(path, manifest)
    return path


def heldout(manifest_path, base_config, seed, evaluator_factory=Evaluator):
    path = Path(manifest_path)
    manifest = json.loads(path.read_text())
    claimed = manifest.pop("digest")
    if claimed != digest(manifest):
        raise ValueError("Selection manifest integrity failure")
    output = path.parent / "heldout.json"
    if output.exists():
        raise ValueError("Held-out outcomes already exist; no adaptive reruns")
    # Validate the whole set before exposing any held-out information.
    loaded = []
    for entry in manifest["runs"]:
        run_path = Path(entry["run"])
        run = json.loads(run_path.read_text())
        verify_run(run)
        if run["selection_digest"] != entry["selection_digest"]:
            raise ValueError("Selection changed after comparison freeze")
        loaded.append((run_path, run))
    outcomes = []
    for index, (run_path, run) in enumerate(loaded):
        selected = run["selected"]
        outcome = {"run_id": run["run_id"], "method": run["config"]["method"],
                   "length": run["config"]["length"], "run_status": run["status"],
                   "status": "no_selection", "selected_hash": None}
        if selected:
            try:
                source = CandidateStore(run_path.parent / "candidates").read(selected["candidate_hash"])
                # Same held-out suite for all methods/repetitions at a given N.
                config = replace(base_config, length=run["config"]["length"], seed=seed)
                evaluator = evaluator_factory(path.parent / "heldout-work" / str(index), config,
                                              ToolRunner(seconds=600, max_calls=10))
                result = evaluator.evaluate(source, synthesize=False)
                outcome.update(status=result["status"], result=result,
                               selected_hash=selected["candidate_hash"])
                if result["status"] == "pass" and result["latency"] != selected["latency"]:
                    outcome["status"] = "latency_changed"
                if result.get("tool_versions") != selected.get("tool_versions"):
                    outcome["status"] = "tool_versions_changed"
            except Exception as error:
                outcome.update(status="heldout_error", error=str(error))
        outcomes.append(outcome)
        # Partial held-out evidence blocks automatic retries too.
        write_json(output, {"manifest_digest": claimed, "started_after": manifest["frozen_at"],
                            "evaluated_at": now(), "seed": seed, "outcomes": outcomes,
                            "complete": len(outcomes) == len(loaded)})
    return output


def summarize(manifest_path, outcomes_path):
    manifest = json.loads(Path(manifest_path).read_text())
    evaluation = json.loads(Path(outcomes_path).read_text())
    unsigned = dict(manifest)
    signature = unsigned.pop("digest")
    if digest(unsigned) != signature:
        raise ValueError("Selection manifest integrity failure")
    if evaluation["manifest_digest"] != manifest["digest"]:
        raise ValueError("Held-out results belong to another comparison")
    outcomes = {o["run_id"]: o for o in evaluation["outcomes"]}
    if len(outcomes) != len(evaluation['outcomes']):
        raise ValueError("Duplicate held-out outcomes")
    groups = defaultdict(list)
    for entry in manifest["runs"]:
        run = json.loads(Path(entry["run"]).read_text())
        verify_run(run)
        if run["selection_digest"] != entry["selection_digest"]:
            raise ValueError("Modified selection")
        groups[(run["config"]["method"], run["config"]["length"])].append(run)
    rows = []
    for (method, length), runs in sorted(groups.items()):
        valid = []
        goal = runs[0]['config'].get('goal', 'min-latency')
        for run in runs:
            outcome = outcomes.get(run["run_id"], {})
            if (outcome.get("status") == "pass" and run["selected"]
                    and outcome.get("selected_hash") == run["selected"]["candidate_hash"]
                    and candidate_feasible(run['selected'], run['resource_cap'],
                        target_area=run['config'].get('target_area'),
                        target_latency=run['config'].get('target_latency'), goal=goal)):
                valid.append(run)
        def stats(values):
            return {"median": statistics.median(values), "min": min(values), "max": max(values)} if values else None
        def objective(result):
            if goal == 'balanced':
                return result['resources'] * result['latency']
            return result.get({'min-area': 'resources', 'min-delay': 'effective_delay'}.get(goal, 'latency'))
        improvements = [100*(objective(r['baseline'])-objective(r['selected']))/objective(r['baseline'])
                        for r in valid if objective(r['baseline']) is not None and objective(r['baseline']) > 0]
        rows.append({"method": method, "length": length, "goal": goal, "scheduled": len(runs),
                     "heldout_valid": len(valid), "run_statuses": dict(Counter(r["status"] for r in runs)),
                     "objective": stats([objective(r['selected']) for r in valid]),
                     "objective_improvement_percent": stats(improvements),
                     "latency": stats([r["selected"]["latency"] for r in valid]),
                     "transaction_interval": stats([r["selected"]["interval"] for r in valid]),
                     "resources": stats([r["selected"]["resources"] for r in valid]),
                     "improvement_percent": stats([
                         100*(r["baseline"]["latency"]-r["selected"]["latency"])/r["baseline"]["latency"]
                         for r in valid]),
                     "tokens": stats([r["usage"]["accounted_tokens"] for r in runs]),
                     "estimated_cost_usd": stats([r["usage"]["estimated_cost_usd"] for r in runs]),
                     "wall_seconds": stats([r["wall_seconds"] for r in runs]),
                     "tool_calls": stats([r["tool_calls"] for r in runs if r["tool_calls"] is not None]),
                     "failed_attempts": sum(not a.get("feasible", False) for r in runs for a in r["attempts"])})
    return {"rows": rows, "complete_heldout": evaluation["complete"],
            "interpretation": "Descriptive results in a shared template space. Cycles and generic gate counts are not physical speed or area."}
