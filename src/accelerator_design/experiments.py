"""Freeze every selection before constructing or revealing held-out cases."""
from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from pathlib import Path

from .core.controller import candidate_feasible, now
from .core.records import CandidateStore, digest, write_json, write_json_exclusive
from .core.provenance import verify_implementation
from .tools.evaluator import Evaluator
from .tools.process import ToolRunner


def verify_run(run):
    original = dict(run)
    claimed = original.pop("selection_digest", None)
    if claimed != digest(original) or not run.get("frozen_at"):
        raise ValueError("Run was changed after selection freeze")


def reported_model_identity(records):
    """Summarize identifiers reported by responses, without guessing absent IDs."""
    identities = set()
    requests = returned = unidentified = 0
    for record in records:
        requests += 1
        model = record.get('resolved_model')
        has_response = record.get('usage_known', True) or record.get('response_id') or model
        if has_response:
            returned += 1
            if isinstance(model, str) and model.strip():
                identities.add(model)
            else:
                unidentified += 1
    status = ('mixed' if len(identities) > 1 else 'not_applicable' if requests == 0
              else 'unavailable' if not returned or unidentified else 'verified')
    return {'status': status, 'reported_model_ids': sorted(identities),
            'requests': requests, 'returned_responses': returned,
            'unidentified_responses': unidentified}


def _heldout_snapshot(value):
    snapshot = dict(value, schema=2)
    snapshot['digest'] = digest(snapshot)
    return snapshot


def _heldout_integrity(value, expected_schema=None):
    if expected_schema not in (None, 1, 2) or expected_schema == 2 and value.get('schema') != 2:
        raise ValueError('Held-out integrity schema does not match the frozen manifest')
    if value.get('schema', 1) == 1 and 'digest' not in value:
        return 'legacy_unverified'
    unsigned = dict(value)
    claimed = unsigned.pop('digest', None)
    if value.get('schema') != 2 or digest(unsigned) != claimed:
        raise ValueError('Held-out integrity verification failed')
    return 'verified'


def _development_settings(run):
    return run.get('evaluation_settings') or (run.get('baseline') or {}).get('evaluation_settings')


def _validate_heldout_settings(run, settings, seed):
    development = _development_settings(run)
    if type(seed) is not int or development and seed == development.get('seed'):
        raise ValueError('Held-out seed must be an integer distinct from every development seed')
    if development is None:
        return False
    expected = dict(development, seed=seed, length=run['config']['length'])
    if settings != expected:
        raise ValueError('Held-out test settings differ from the frozen development contract')
    return True


def _validate_heldout_outcome(outcome, run, seed, *, allow_legacy_missing_settings=False):
    if (outcome.get('method') != run['config']['method']
            or outcome.get('length') != run['config']['length']
            or outcome.get('run_status') != run['status']):
        raise ValueError('Held-out outcome identity does not match its source run')
    if outcome.get('status') != 'pass':
        return
    selected = run.get('selected')
    result = outcome.get('result')
    if (not selected or not isinstance(result, dict) or result.get('status') != 'pass'
            or outcome.get('selected_hash') != selected['candidate_hash']
            or result.get('candidate_hash') != selected['candidate_hash']
            or type(result.get('latency')) is not int
            or result['latency'] != selected['latency']
            or type(result.get('interval')) is not int
            or result['interval'] != selected['interval']
            or result['interval'] != result['latency'] + 1
            or result.get('tool_versions') != selected.get('tool_versions')
            or result.get('supplemental_hash') != digest([])):
        raise ValueError('Held-out pass contradicts its measured evidence')
    settings = result.get('evaluation_settings')
    if settings is None and allow_legacy_missing_settings:
        return False
    verified = _validate_heldout_settings(run, settings, seed)
    if verified and result.get('length') != run['config']['length']:
        raise ValueError('Held-out length contradicts its measured evidence')
    return verified


def _claim_selections(entries, manifest_path, manifest_digest, *, allow_existing=False):
    """Share the exclusive continuation claim so a session can never branch after freeze."""
    created = []
    try:
        for entry in sorted(entries, key=lambda entry: entry['run']):
            path = Path(entry['run']).parent / 'continued-to.json'
            claim = {'kind': 'selection_freeze', 'manifest': str(Path(manifest_path).resolve()),
                     'manifest_digest': manifest_digest, 'selection_digest': entry['selection_digest']}
            try:
                write_json_exclusive(path, claim)
            except FileExistsError:
                if allow_existing and json.loads(path.read_text()) == claim:
                    continue
                raise ValueError('Run already continued or reserved by another experiment: ' + entry['run'])
            created.append(path)
    except BaseException:
        # Before publication a failed freeze has exposed no held-out evidence.
        # Existing manifests keep their claims, including after interrupted recovery.
        if not allow_existing:
            for path in created:
                path.unlink()
        raise
    return created


def protect_frozen_runs(manifest_path):
    """Validate and protect every source run, including legacy external manifests."""
    path = Path(manifest_path)
    manifest = json.loads(path.read_text())
    unsigned = dict(manifest)
    claimed = unsigned.pop('digest')
    if digest(unsigned) != claimed:
        raise ValueError('Selection manifest integrity failure')
    loaded = []
    for entry in manifest['runs']:
        run_path = Path(entry['run'])
        run = json.loads(run_path.read_text())
        verify_run(run)
        if run['selection_digest'] != entry['selection_digest']:
            raise ValueError('Selection changed after comparison freeze')
        loaded.append((run_path, run))
    _claim_selections(manifest['runs'], path, claimed, allow_existing=True)
    return manifest, loaded


def freeze_manifest(root, runs, planned):
    root = Path(root)
    if not runs or len(runs) != len(planned):
        raise ValueError("Every scheduled run needs an outcome before held-out evaluation")
    entries = []
    common_baselines = {}
    common_models = None
    common_policy = None
    common_spaces = {}
    implementations = []
    inference_records = []
    run_ids = set()
    for path, expected in zip(runs, planned):
        data = json.loads(Path(path).read_text())
        verify_run(data)
        implementation = data.get('implementation')
        if implementation is not None:
            verify_implementation(implementation)
        if implementations and implementation != implementations[0]:
            raise ValueError('Comparison implementations and runtime versions must match')
        implementations.append(implementation)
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
        inference_records.extend(data.get('usage', {}).get('records', []))
        entries.append({"run": str(Path(path).resolve()), "selection_digest": data["selection_digest"],
                        "scheduled": expected})
    reported_identity = reported_model_identity(inference_records)
    if reported_identity['status'] == 'mixed':
        raise ValueError('Provider-reported model identities differ; refuse to freeze a mixed-model comparison')
    manifest = {"frozen_at": now(), "runs": entries,
                "heldout_schema": 2,
                "reported_model_identity": reported_identity,
                "implementation": implementations[0],
                "implementation_verified": implementations[0] is not None}
    manifest["digest"] = digest(manifest)
    path = root / "selection_manifest.json"
    if path.exists():
        raise ValueError("Selection manifest already exists; refuse to replace")
    claims = _claim_selections(entries, path, manifest['digest'])
    try:
        write_json_exclusive(path, manifest)
    except BaseException as error:
        # Publication may have succeeded immediately before an interruption.
        # Once readers can see this manifest, its claims must remain in place.
        if isinstance(error, FileExistsError) or not path.exists():
            for claim in claims:
                claim.unlink()
        raise
    return path


def heldout(manifest_path, base_config, seed, evaluator_factory=Evaluator):
    path = Path(manifest_path)
    output = path.parent / "heldout.json"
    if output.exists():
        raise ValueError("Held-out outcomes already exist; no adaptive reruns")
    # Validate the whole set before exposing any held-out information.
    manifest, loaded = protect_frozen_runs(path)
    claimed = manifest['digest']
    # Reject configuration mistakes before reserving the one-shot evaluation.
    for _, run in loaded:
        config = replace(base_config, length=run['config']['length'], seed=seed)
        _validate_heldout_settings(run, asdict(config), seed)
    # Reserve before entering even the first evaluator: concurrent calls or a
    # crash during that call must not authorize a second held-out run.
    try:
        write_json_exclusive(output, _heldout_snapshot({"manifest_digest": claimed, "started_after": manifest['frozen_at'],
                                      "seed": seed, "outcomes": [], "complete": False}))
    except FileExistsError as error:
        raise ValueError("Held-out outcomes already exist; no adaptive reruns") from error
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
                _validate_heldout_outcome(outcome, run, seed)
            except Exception as error:
                outcome.update(status="heldout_error", error=str(error))
        outcomes.append(outcome)
        # Partial held-out evidence blocks automatic retries too.
        write_json(output, _heldout_snapshot({"manifest_digest": claimed, "started_after": manifest["frozen_at"],
                            "evaluated_at": now(), "seed": seed, "outcomes": outcomes,
                            "complete": len(outcomes) == len(loaded)}))
    return output


def summarize(manifest_path, outcomes_path, *, run_paths=None):
    manifest = json.loads(Path(manifest_path).read_text())
    evaluation = json.loads(Path(outcomes_path).read_text())
    unsigned = dict(manifest)
    signature = unsigned.pop("digest")
    if digest(unsigned) != signature:
        raise ValueError("Selection manifest integrity failure")
    integrity = _heldout_integrity(evaluation, manifest.get('heldout_schema'))
    if type(evaluation.get('complete')) is not bool:
        raise ValueError('Held-out completeness must be a boolean')
    if evaluation["manifest_digest"] != manifest["digest"]:
        raise ValueError("Held-out results belong to another comparison")
    outcomes = {o["run_id"]: o for o in evaluation["outcomes"]}
    if len(outcomes) != len(evaluation['outcomes']):
        raise ValueError("Duplicate held-out outcomes")
    groups = defaultdict(list)
    source_runs = {}
    for entry in manifest["runs"]:
        source_path = entry["run"] if run_paths is None else run_paths[entry["run"]]
        run = json.loads(Path(source_path).read_text())
        verify_run(run)
        if run["selection_digest"] != entry["selection_digest"]:
            raise ValueError("Modified selection")
        if run['run_id'] in source_runs:
            raise ValueError('Duplicate source run identity')
        source_runs[run['run_id']] = run
        groups[(run["config"]["method"], run["config"]["length"])].append(run)
    if (set(outcomes) - set(source_runs)
            or evaluation['complete'] and set(outcomes) != set(source_runs)):
        raise ValueError('Held-out outcome set does not match the scheduled source runs')
    checked_settings = [
        _validate_heldout_outcome(outcome, source_runs[run_id], evaluation['seed'],
                                 allow_legacy_missing_settings=manifest.get('heldout_schema', 1) < 2)
        for run_id, outcome in outcomes.items()]
    checked_settings = [value for value in checked_settings if value is not None]
    # Even a partial report cannot reuse any scheduled development seed.
    for run in source_runs.values():
        settings = _development_settings(run)
        expected = dict(settings, seed=evaluation['seed']) if settings else None
        _validate_heldout_settings(run, expected, evaluation['seed'])
    rows = []
    constraint_keys = ('alpha', 'target_latency', 'target_area')
    policies = {(run['config'].get('goal', 'min-latency'),
                 *(run['config'].get(key) for key in constraint_keys))
                for run in source_runs.values()}
    if len(policies) > 1:
        raise ValueError('Comparison goals and constraints differ across source runs')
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
                     "constraints": {key: runs[0]['config'].get(key) for key in constraint_keys},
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
    all_runs = list(source_runs.values())
    totals = {
        'scheduled': len(all_runs),
        'heldout_valid': sum(row['heldout_valid'] for row in rows),
        'accounted_tokens': sum(run['usage']['accounted_tokens'] for run in all_runs),
        'estimated_cost_usd': sum(run['usage']['estimated_cost_usd'] for run in all_runs),
        'requests': sum(len(run.get('usage', {}).get('records', [])) for run in all_runs),
        'run_statuses': dict(Counter(run['status'] for run in all_runs)),
    }
    return {"rows": rows, "totals": totals, "complete_heldout": evaluation["complete"], "heldout_integrity": integrity,
            "heldout_settings_verified": bool(checked_settings) and all(checked_settings),
            "reported_model_identity": reported_model_identity(
                record for runs in groups.values() for run in runs
                for record in run.get('usage', {}).get('records', [])),
            "interpretation": "Descriptive results in a shared template space. Cycles and generic cell counts are not physical speed or area."}
