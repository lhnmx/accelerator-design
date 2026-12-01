"""Deterministic acceptance and selection, independent of agent claims."""
from __future__ import annotations

import math
import copy
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..baselines.templates import (
    LEGAL_ADDER_TYPES,
    LEGAL_STORAGE_MODES,
    LEGAL_TOPOLOGIES,
    architecture_space,
    legal_lanes,
    render,
)
from ..tools.reference import validate_cases
from ..agents.methods import SweepMethod
from .llm import BudgetExceededError
from .control import control_lock, requested_control
from .records import CandidateStore, digest, write_json
from .provenance import implementation_identity


class SessionControl(Exception):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def candidate_feasible(result, resource_cap, *, target_area=None, target_latency=None, goal="min-latency"):
    """Use the same acceptance constraints for selection and experiment reports."""
    if not result or result.get("status") != "pass" or resource_cap is None:
        return False
    area = min(resource_cap, target_area) if target_area is not None else resource_cap
    return (result["resources"] <= area
            and (target_latency is None or result["latency"] <= target_latency)
            and (goal != "min-delay" or result.get("effective_delay") is not None))


@dataclass(frozen=True)
class RunConfig:
    team: str
    method: str = "sweep"
    length: int = 16
    candidate_limit: int = 6
    alpha: float = 4.0
    wall_seconds: float = 3600
    max_invalid_actions: int = 3
    model_timeout: float = 60
    goal: str = "min-latency"
    prompt: str | None = None
    target_latency: int | None = None
    target_area: int | None = None
    min_candidates: int = 3
    patience: int = 3

    def __post_init__(self):
        if not self.team or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for c in self.team):
            raise ValueError("Team must contain lowercase letters, digits, - or _")
        if self.method not in ("four-agent", "single-agent", "sweep", "scripted"):
            raise ValueError("Unknown method")
        if self.length not in (16, 32, 64) or not 1 <= self.candidate_limit <= 1000:
            raise ValueError("Invalid run size")
        if not math.isfinite(self.alpha) or self.alpha < 1:
            raise ValueError("Resource cap multiplier alpha must be finite and >= 1")
        if not 0 < self.wall_seconds <= 86400 or not 0 < self.model_timeout <= self.wall_seconds:
            raise ValueError("Invalid time limits")
        if self.min_candidates < 1 or self.patience < 1:
            raise ValueError("Exploration minimum and patience must be positive")
        if self.max_invalid_actions < 1:
            raise ValueError("Invalid action limit must be positive")
        if self.goal not in ("min-latency", "min-area", "balanced", "min-delay"):
            raise ValueError("Goal must be min-latency, min-area, balanced, or min-delay")
        if self.target_latency is not None and (self.target_latency < 1 or self.target_latency > 1000):
            raise ValueError("Invalid target latency")
        if self.target_area is not None and self.target_area < 1:
            raise ValueError("Invalid target area")


class Controller:
    def __init__(self, root, evaluator, method, config, tracker=None, previous=None, *, started_monotonic=None):
        self.started_monotonic = time.monotonic() if started_monotonic is None else started_monotonic
        implementation = implementation_identity()
        if previous and previous.get('implementation') and previous['implementation'] != implementation:
            raise ValueError('Agent or controller implementation changed; start a new session')
        self.root = Path(root).resolve()
        # Every segment has its own directory; finalized parents remain immutable.
        self.root.mkdir(parents=True, exist_ok=False)
        self.store = CandidateStore(self.root / "candidates")
        self.evaluator = evaluator
        self.method = method
        self.config = config
        self.tracker = tracker
        self.previous = previous
        self.previous_seconds = previous.get("wall_seconds", 0) if previous else 0
        self.deadline = self.started_monotonic + config.wall_seconds - self.previous_seconds
        self.space = architecture_space(config.length)
        self.space_hash = digest([(p, digest(render(**p))) for p in self.space])
        self.space_ids = {digest(render(**p)) for p in self.space}
        self.space_by_id = {digest(render(**p)): p for p in self.space}
        if previous and previous["search_space"].get("space_hash") != self.space_hash:
            raise ValueError("Architecture space changed; start a new session")
        if hasattr(evaluator, "runner"):
            self.deadline = min(evaluator.runner.deadline, self.deadline)
            evaluator.runner.deadline = self.deadline
        self.records = []
        self.cache = {}
        self.best = None
        self.cap = None
        self.data = {"schema": 2, "run_id": self.root.name, "started_at": now(),
                     "implementation": implementation if not previous or previous.get('implementation') else None,
                     "config": asdict(config), "config_hash": digest(asdict(config)),
                     "search_space": {"type": "trusted_architecture_template", "lanes": legal_lanes(config.length),
                                      "template_hash": digest(render(1)), "space_hash": self.space_hash,
                                      "unique_designs": len(self.space), "coverage": "budgeted shared-space search",
                                      "proposal_policy": "agents-skip-evaluated-rtl-v1"},
                     "status": "running", "attempts": self.records, "baseline": None,
                     "selected": None, "termination_reason": None}
        if self.data['implementation'] is None:
            # A new segment cannot retroactively attest unversioned parent work.
            self.data['segment_implementation'] = implementation

        self.data["session_id"] = previous.get("session_id", previous["run_id"]) if previous else self.root.name
        self.data["parent_run_id"] = previous["run_id"] if previous else None
        self.data["exploration_start"] = (previous.get("exploration_start", 0) if previous and previous["status"] in ("paused", "budget_stopped")
                                          and len(previous["attempts"]) < previous["config"]["candidate_limit"]
                                          else len(previous["attempts"]) if previous else 0)
        if previous:
            self.data["budget_revisions"] = copy.deepcopy(previous.get("budget_revisions", []))
            if previous.get("budget_revision", {}).get("explicitly_changed"):
                self.data["budget_revisions"].append(dict(previous["budget_revision"], at=now()))
            self.best = copy.deepcopy(previous["selected"])
            self.cap = previous["resource_cap"]
            self.data["baseline"] = copy.deepcopy(previous["baseline"])
            self.data["revalidation_pending"] = True
            old_store = CandidateStore(Path(previous["source_run"]).parent / "candidates")
            identities = {previous["baseline"]["candidate_hash"], previous["selected"]["candidate_hash"]}
            identities.update(a["candidate_hash"] for a in previous["attempts"] if a.get("candidate_hash"))
            for identity in identities:
                self.store.create(old_store.read(identity))
            self.records.extend(copy.deepcopy(previous["attempts"]))
            self.method.decisions = copy.deepcopy(previous.get("decisions", []))
            if hasattr(self.method, "contexts"):
                self.method.contexts = copy.deepcopy(previous.get("agent_contexts", {}))
            if hasattr(self.method, "index"):
                self.method.index = previous.get("method_index", len(self.records))
            if hasattr(evaluator, "runner"):
                evaluator.runner.calls = previous.get("tool_calls") or 0
        if self.tracker:
            self.tracker.bind_journal(self.root / 'usage.json')

    def control_boundary(self):
        action = requested_control(self.root)
        if action:
            raise SessionControl(action)
        if time.monotonic() >= self.deadline:
            raise BudgetExceededError("Session wall time exhausted", code="wall_time",
                                      details={"wall_seconds_limit": self.config.wall_seconds,
                                               "wall_seconds_remaining": 0})

    def stopping_reason(self):
        all_evaluated = [a for a in self.records if a.get("result")]
        all_distinct = {a["candidate_hash"] for a in all_evaluated}
        if self.space_ids <= all_distinct | {digest(render(1))}:
            return "search_space_exhausted"
        evaluated = [a for a in self.records[self.data["exploration_start"]:] if a.get("result")
                     and a["candidate_hash"] != digest(render(1))]
        distinct = {a["candidate_hash"] for a in evaluated}
        if len(distinct) < self.minimum_distinct():
            return None
        has_target = ((self.config.goal == "min-latency" and self.config.target_latency is not None)
                      or (self.config.goal == "min-area" and self.config.target_area is not None)
                      or (self.config.goal == "balanced" and self.config.target_latency is not None
                          and self.config.target_area is not None))
        if has_target and self.is_feasible(self.best):
            return "target_achieved"
        # Only distinct evaluated candidates count toward stagnation.
        unique, seen = [], set()
        for a in evaluated:
            if a["candidate_hash"] not in seen:
                seen.add(a["candidate_hash"])
                unique.append(a)
        if len(unique) >= self.config.patience and not any(a.get("selected") for a in unique[-self.config.patience:]):
            return "stagnation"
        return None

    def minimum_distinct(self):
        return min(self.config.min_candidates, self.config.candidate_limit - self.data['exploration_start'])

    def is_feasible(self, result):
        return candidate_feasible(result, self.cap, target_area=self.config.target_area,
                                  target_latency=self.config.target_latency, goal=self.config.goal)

    def checkpoint(self, *, finalize=False):
        if self.data.get('selection_digest') or self.data.get('frozen_at') and not finalize:
            raise ValueError('Cannot checkpoint an already finalized run')
        if finalize and not self.data.get('frozen_at'):
            raise ValueError('Cannot finalize an unfinished run')
        self.data["selected"] = self.best
        self.data["resource_cap"] = self.cap
        self.data["effective_resource_cap"] = min(self.cap, self.config.target_area) if self.cap and self.config.target_area is not None else self.cap
        self.data["usage"] = self.tracker.to_dict() if self.tracker else {
            "accounted_tokens": 0, "estimated_cost_usd": 0, "records": []}
        self.data["tool_calls"] = getattr(getattr(self.evaluator, "runner", None), "calls", None)
        self.data["decisions"] = self.method.decisions
        self.data["agent_contexts"] = getattr(self.method, "contexts", {})
        self.data["method_index"] = getattr(self.method, "index", 0)
        baseline_hash = digest(render(1))
        def distinct(records):
            return len({a['candidate_hash'] for a in records if a.get('result') and a['candidate_hash'] != baseline_hash})
        segment_distinct = distinct(self.records[self.data['exploration_start']:])
        self.data["progress"] = {"attempts": len(self.records), "limit": self.config.candidate_limit,
            "distinct_evaluated": distinct(self.records),
            "segment_distinct_evaluated": segment_distinct,
            "minimum": self.minimum_distinct(), "minimum_met": segment_distinct >= self.minimum_distinct(),
            "patience": self.config.patience, "feasible": self.is_feasible(self.best) if self.cap else False}
        if finalize:
            self.data['selection_digest'] = digest(self.data)
        write_json(self.root / "run.json", self.data)

    def set_phase(self, phase, detail=None):
        self.data["phase"] = phase
        self.data["phase_detail"] = detail
        self.checkpoint()

    def guarded_call(self, operation, state):
        self.control_boundary()
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise BudgetExceededError("Session wall time exhausted", code="wall_time",
                                      details={"wall_seconds_limit": self.config.wall_seconds,
                                               "wall_seconds_remaining": 0})
        if hasattr(self.method, "service"):
            if remaining < self.config.model_timeout:
                raise BudgetExceededError("Insufficient wall time for another bounded model call", code="wall_time",
                                          details={"wall_seconds_remaining": max(0, remaining),
                                                   "next_request_timeout_seconds": self.config.model_timeout})
            self.method.service.timeout = self.config.model_timeout
        return operation(state)

    def state(self):
        evaluated = {a['candidate_hash'] for a in self.records if a.get('result')}
        evaluated.add(digest(render(1)))
        return {"length": self.config.length, "best_hash": self.best["candidate_hash"],
                "best": self.best, "resource_cap": self.cap,
                "goal": self.config.goal,
                "user_prompt": self.config.prompt,
                "target_latency": self.config.target_latency,
                "target_area": self.config.target_area,
                "attempts_remaining": self.config.candidate_limit-len(self.records),
                "remaining_tokens": self.tracker.remaining_tokens if self.tracker else None,
                "action_options": {
                    "explore_parent": self.best["candidate_hash"],
                    "repair_parents": sorted({a["candidate_hash"] for a in self.records
                                              if a.get("repairable") and a.get("candidate_hash")}),
                },
                "recent_attempts": self.records[-8:],
                "stop_policy": {"minimum_distinct": self.minimum_distinct(),
                                "patience": self.config.patience, "allowed_reason": self.stopping_reason()},
                "tested_architectures": [a.get("proposal") for a in self.records if a.get("proposal")],
                "untested_architectures": [p for identity, p in self.space_by_id.items() if identity not in evaluated]}

    def evaluate(self, source, supplemental):
        self.control_boundary()
        key = (digest(source), self.evaluator.config_hash, digest(supplemental))
        if key in self.cache:
            return dict(self.cache[key], cached=True)
        result = self.evaluator.evaluate(source, supplemental)
        # Never cache transient infrastructure failures.
        if result["status"] == "pass":
            self.cache[(digest(source), self.evaluator.config_hash, digest(supplemental))] = result
        return result

    def eligible(self, result, candidate, supplemental):
        return (result.get("status") == "pass"
                and result.get("candidate_hash") == candidate
                and result.get("config_hash") == self.evaluator.config_hash
                and result.get("supplemental_hash") == digest(supplemental)
                and type(result.get("latency")) is int and result["latency"] > 0
                and type(result.get("resources")) is int and result["resources"] > 0)

    def run(self):
        if self.data["status"] != "running":
            raise ValueError("This run is already frozen; create a fresh controller")
        reason = "candidate_limit"
        interrupted = False
        try:
            self.set_phase("baseline", "Validating 1-lane baseline")
            baseline_source = render(1)
            baseline_hash = self.store.create(baseline_source)
            baseline = self.evaluate(baseline_source, [])
            self.data["baseline"] = baseline
            if not self.eligible(baseline, baseline_hash, []):
                self.data["status"] = "setup_failed"
                reason = "Baseline validation failed: " + baseline.get("status", "unknown")
                return self.data
            self.cap = math.ceil(self.config.alpha * baseline["resources"])
            if not self.previous:
                self.best = baseline
            if self.previous:
                old_baseline = self.previous["baseline"]
                if baseline["config_hash"] != old_baseline["config_hash"]:
                    raise ValueError("Evaluator settings, source or tool versions changed; start a new session")
                old_store = CandidateStore(Path(self.previous["source_run"]).parent / "candidates")
                for key in ("latency", "resources", "logic_depth", "effective_delay"):
                    if baseline.get(key) != old_baseline.get(key):
                        raise ValueError("Saved baseline measurements drifted")
                incumbent = self.previous["selected"]
                attempt = next((a for a in self.records if a.get("candidate_hash") == incumbent["candidate_hash"]
                                and a.get("result", {}).get("supplemental_hash") == incumbent["supplemental_hash"]), {})
                cases = attempt.get("tester", {}).get("cases", [])
                checked = self.evaluate(old_store.read(incumbent["candidate_hash"]), cases)
                if not self.eligible(checked, incumbent["candidate_hash"], cases):
                    raise ValueError("Saved incumbent failed revalidation")
                for key in ("latency", "resources", "logic_depth", "effective_delay"):
                    if checked.get(key) != incumbent.get(key):
                        raise ValueError("Saved incumbent measurements drifted")
                self.best = checked
                self.data["revalidation_pending"] = False
            self.checkpoint()
            invalid_actions = 0
            action_feedback = None
            while len(self.records) < self.config.candidate_limit:
                self.control_boundary()
                policy_reason = self.stopping_reason()
                if policy_reason and self.config.method in ("four-agent", "single-agent"):
                    reason = policy_reason
                    break
                state = self.state()
                if action_feedback is not None:
                    state["action_feedback"] = action_feedback
                try:
                    self.set_phase("orchestrator", f"Attempt {len(self.records)+1}: deciding next action")
                    action = self.guarded_call(self.method.action, state)
                    if action.get("action") == "stop":
                        if self.config.method not in ("four-agent", "single-agent"):
                            reason = "search_space_exhausted" if type(self.method) is SweepMethod else "explicit_stop"
                            break
                        self.data.setdefault("stop_recommendations", []).append({"after_attempt": len(self.records),
                            "accepted": False, "reason": action.get("reason"),
                            "controller_reason": "Exploration minimum or evidence-based stopping condition not met"})
                        action = {"action": "explore", "parent": self.best["candidate_hash"],
                                  "reason": "Controller requires further distinct exploration"}
                    parent = action.get("parent")
                    if action.get("action") == "explore":
                        if parent != self.best["candidate_hash"]:
                            raise ValueError("Exploration must start from incumbent")
                        feedback = None
                    elif action.get("action") == "repair":
                        failed = [r for r in self.records if r.get("candidate_hash") == parent
                                  and r.get("repairable", False)]
                        if not failed:
                            raise ValueError("Repair requires a recorded repairable parent: evaluation failure or unmet constraint")
                        feedback = failed[-1]["feedback"]
                    else:
                        raise ValueError("Invalid action")
                except (ValueError, TypeError, KeyError) as error:
                    invalid_actions += 1
                    action_feedback = {"error": str(error),
                                       "consecutive_rejections": invalid_actions,
                                       "rejections_until_stop": self.config.max_invalid_actions - invalid_actions}
                    self.data.setdefault("invalid_actions", []).append(str(error))
                    self.checkpoint()
                    if invalid_actions >= self.config.max_invalid_actions:
                        reason = "invalid_action_limit"
                        self.data["status"] = "run_failed"
                        break
                    continue
                invalid_actions = 0
                action_feedback = None
                state.pop("action_feedback", None)
                attempt = {"number": len(self.records)+1, "parent_hash": parent,
                           "action": action, "started_at": now(), "repairable": False}
                self.records.append(attempt)  # Charge before proposing, including malformed replies.
                self.checkpoint()
                try:
                    parent_attempt = next((a for a in reversed(self.records[:-1])
                                           if a.get("candidate_hash") == parent), {})
                    parent_architecture = parent_attempt.get("proposal") or {
                        "lanes": 1, "topology": "ripple", "pipelined": False,
                        "storage_mode": "mux", "adder_type": "behavioral"}
                    context = dict(state, parent_hash=parent, parent_architecture=parent_architecture,
                                   parent_source=self.store.read(parent), feedback=feedback)
                    self.set_phase("designer", f"Attempt {attempt['number']}: proposing architecture")
                    proposal = self.guarded_call(self.method.proposal, context)
                    lanes = proposal.get("lanes")
                    if type(lanes) is not int or lanes not in legal_lanes(self.config.length):
                        raise ValueError("Invalid proposal")
                    topology = proposal.get("topology", "ripple")
                    if topology not in LEGAL_TOPOLOGIES:
                        raise ValueError("Invalid topology proposal")
                    pipelined = proposal.get("pipelined", False)
                    if not isinstance(pipelined, bool):
                        raise ValueError("Invalid pipelined proposal")
                    storage_mode = proposal.get("storage_mode", "mux")
                    if storage_mode not in LEGAL_STORAGE_MODES:
                        raise ValueError("Invalid storage_mode proposal")
                    adder_type = proposal.get("adder_type", "behavioral")
                    if adder_type not in LEGAL_ADDER_TYPES:
                        raise ValueError("Invalid adder_type proposal")
                    source = render(
                        lanes,
                        topology=topology,
                        pipelined=pipelined,
                        storage_mode=storage_mode,
                        adder_type=adder_type,
                    )
                    candidate = self.store.create(source)
                    attempt.update(candidate_hash=candidate, proposal=proposal)
                    if self.config.method in ("four-agent", "single-agent"):
                        prior = next((a for a in reversed(self.records[:-1])
                                      if a.get('candidate_hash') == candidate and a.get('result')), None)
                        baseline_repeat = candidate == self.data['baseline']['candidate_hash']
                        if baseline_repeat or prior is not None:
                            previous_number = 'baseline' if baseline_repeat else prior['number']
                            attempt.update(status='duplicate_proposal', duplicate_of=previous_number,
                                selected=False, feasible=False,
                                feedback={'kind': 'duplicate_proposal', 'previous_attempt': previous_number,
                                          'evaluation': self.data['baseline'] if baseline_repeat else prior['result'],
                                          'recommendation': 'Choose a row from untested_architectures. '
                                              'These parameters generate RTL that was already evaluated; '
                                              'changing only equivalent parameters cannot repair it.'})
                            self.checkpoint()
                            continue
                    self.set_phase("tester", f"Attempt {attempt['number']}: generating test vectors")
                    testing = self.guarded_call(self.method.tests, dict(context, candidate_hash=candidate,
                                                                       candidate_source=source, candidate_architecture=proposal))
                    cases = validate_cases(testing.get("cases"), self.config.length, maximum=8)
                    attempt["tester"] = testing
                    self.set_phase("evaluating", f"Attempt {attempt['number']}: Icarus simulation + Yosys synthesis")
                    result = self.evaluate(source, cases)
                    attempt["result"] = result
                    eligible = self.eligible(result, candidate, cases)
                    attempt.update(feasible=False, selected=False)
                    # Infrastructure and global budget failures cannot be repaired
                    # by changing RTL. Stop before spending tokens on diagnosis.
                    terminal_statuses = {"infrastructure_error": "infrastructure_failed",
                                         "artifact_limit": "infrastructure_failed",
                                         "log_limit": "infrastructure_failed",
                                         "wall_timeout": "budget_stopped",
                                         "tool_budget": "budget_stopped"}
                    if result["status"] in terminal_statuses:
                        reason = result["status"]
                        self.data["status"] = terminal_statuses[reason]
                        if reason in ("wall_timeout", "tool_budget"):
                            runner = getattr(self.evaluator, 'runner', None)
                            self.data['budget_stop'] = {
                                'code': reason,
                                'message': 'Session wall time exhausted during hardware evaluation' if reason == 'wall_timeout'
                                           else 'Session hardware tool-call limit reached',
                                'tool_calls_used': getattr(runner, 'calls', None),
                                'tool_call_limit': getattr(runner, 'max_calls', None),
                                'wall_seconds_limit': self.config.wall_seconds}
                        break
                    if result["status"] == "pass" and not eligible:
                        reason = "invalid_evaluation_evidence"
                        self.data["status"] = "infrastructure_failed"
                        break
                    area_cap = min(self.cap, self.config.target_area) if self.config.target_area is not None else self.cap
                    feasible = eligible and self.is_feasible(result)
                    if not feasible:
                        improved = False
                    elif not self.is_feasible(self.best):
                        improved = True
                    elif self.config.goal == "min-latency":
                        improved = feasible and (self.best is None or result["latency"] < self.best["latency"] or (result["latency"] == self.best["latency"] and result["resources"] < self.best["resources"]))
                    elif self.config.goal == "min-area":
                        latency_ok = (self.config.target_latency is None or result["latency"] <= self.config.target_latency)
                        feasible = feasible and latency_ok
                        best_latency_ok = (self.best is not None and (self.config.target_latency is None or self.best["latency"] <= self.config.target_latency))
                        if not best_latency_ok:
                            improved = feasible
                        else:
                            improved = feasible and (result["resources"] < self.best["resources"] or (result["resources"] == self.best["resources"] and result["latency"] < self.best["latency"]))
                    elif self.config.goal == "min-delay":
                        delay = result.get("effective_delay") if result.get("effective_delay") is not None else float("inf")
                        best_delay = (self.best.get("effective_delay") if self.best.get("effective_delay") is not None else float("inf")) if self.best else float("inf")
                        improved = feasible and (
                            self.best is None
                            or delay < best_delay
                            or (delay == best_delay and result["resources"] < self.best["resources"])
                        )
                    elif self.config.goal == "balanced":
                        score = result["latency"] * result["resources"]
                        best_score = self.best["latency"] * self.best["resources"] if self.best else float("inf")
                        improved = feasible and score < best_score
                    else:
                        improved = feasible and result["latency"] < self.best["latency"]
                    attempt.update(feasible=feasible, selected=improved)
                    if improved:
                        self.best = result
                    self.checkpoint()  # Keep verified improvement even if interpretation fails.
                    if not feasible:
                        kind = ("resource_cap_exceeded" if result.get("resources", 0) > area_cap else "constraint_not_met") if eligible else "evaluation_failed"
                        failure = {"kind": kind, "evaluation": result, "resource_cap": area_cap,
                                   "target_latency": self.config.target_latency, "goal": self.config.goal}
                        if eligible and result["resources"] > area_cap:
                            failure["excess_resources"] = result["resources"] - area_cap
                        attempt.update(repairable=True, feedback=failure)
                        self.checkpoint()  # Preserve failure evidence if diagnosis cannot finish.
                        try:
                            diagnosis = self.guarded_call(self.method.diagnose, {
                                "length": self.config.length, "candidate_hash": candidate,
                                "candidate_source": source, "candidate_architecture": proposal, "cases": cases, "feedback": failure})
                            if (not isinstance(diagnosis, dict) or any(
                                    not isinstance(diagnosis.get(key), str)
                                    for key in ("diagnosis", "recommendation"))):
                                raise ValueError("Invalid post-evaluation diagnosis")
                            failure["tester_diagnosis"] = diagnosis
                        except (ValueError, TypeError, KeyError) as error:
                            # Malformed commentary must not discard measured evidence
                            # or prevent the orchestrator from using the repair path.
                            attempt["diagnosis_error"] = str(error)
                        self.checkpoint()
                    if eligible:
                        self.set_phase("benchmarker", f"Attempt {attempt['number']}: interpreting measurements")
                        attempt["benchmarker"] = self.guarded_call(self.method.interpret, {"metrics": result,
                                                                                       "selected": improved,
                                                                                       "resource_cap": self.cap})
                except (ValueError, TypeError, KeyError) as error:
                    attempt["error"] = str(error)
                    attempt["status"] = "invalid_proposal_or_role_output"
                self.checkpoint()
            if self.data["status"] == "running":
                self.data["status"] = "completed"
        except SessionControl as control:
            reason = "user_" + str(control)
            self.data["status"] = "paused" if str(control) == "pause" else "stopped"
        except BudgetExceededError as error:
            reason = str(error)
            self.data["budget_stop"] = {"code": error.code, "message": str(error), **error.details}
            self.data["status"] = "budget_stopped" if self.best else "setup_failed"
        except KeyboardInterrupt:
            reason = "interrupted"
            self.data["status"] = "interrupted"
            interrupted = True
        except Exception as error:
            reason = type(error).__name__ + ": " + str(error)
            self.data["status"] = "run_failed"
        finally:
            with control_lock(self.root):
                # No later iteration exists to observe a request made during
                # the final role. Save that role's response and usage, then honor
                # control before freezing. Late dashboard requests use this lock
                # and reject an already finalized record instead of acknowledging it.
                if self.data['status'] in ('completed', 'paused', 'budget_stopped'):
                    try:
                        action = requested_control(self.root)
                        if action == 'stop' or action == 'pause' and self.data['status'] == 'completed':
                            self.data['status'] = 'stopped' if action == 'stop' else 'paused'
                            reason = 'user_' + action
                    except (ValueError, OSError, AttributeError) as error:
                        self.data['status'] = 'run_failed'
                        reason = 'Invalid session control: ' + str(error)
                self.data.update(termination_reason=reason, frozen_at=now(),
                                 wall_seconds=self.previous_seconds + time.monotonic()-self.started_monotonic,
                                 wall_time_policy='includes-initialization-v2')
                self.checkpoint(finalize=True)
        if interrupted:
            raise KeyboardInterrupt
        return self.data
