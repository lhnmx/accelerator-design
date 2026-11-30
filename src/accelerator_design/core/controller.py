"""Deterministic acceptance and selection, independent of agent claims."""
from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..baselines.templates import (
    LEGAL_ADDER_TYPES,
    LEGAL_STORAGE_MODES,
    LEGAL_TOPOLOGIES,
    legal_lanes,
    render,
)
from ..tools.reference import validate_cases
from .llm import BudgetExceededError
from .records import CandidateStore, digest, write_json


def now():
    return datetime.now(timezone.utc).isoformat()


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
        if self.max_invalid_actions < 1:
            raise ValueError("Invalid action limit must be positive")
        if self.goal not in ("min-latency", "min-area", "balanced", "min-delay"):
            raise ValueError("Goal must be min-latency, min-area, balanced, or min-delay")
        if self.target_latency is not None and (self.target_latency < 1 or self.target_latency > 1000):
            raise ValueError("Invalid target latency")
        if self.target_area is not None and self.target_area < 1:
            raise ValueError("Invalid target area")


class Controller:
    def __init__(self, root, evaluator, method, config, tracker=None):
        self.root = Path(root).resolve()
        # Refuse overwrite/resume so every run gets fresh state and contexts.
        self.root.mkdir(parents=True, exist_ok=False)
        self.store = CandidateStore(self.root / "candidates")
        self.evaluator = evaluator
        self.method = method
        self.config = config
        self.tracker = tracker
        self.deadline = time.monotonic() + config.wall_seconds
        if hasattr(evaluator, "runner"):
            evaluator.runner.deadline = min(evaluator.runner.deadline, self.deadline)
        self.records = []
        self.cache = {}
        self.best = None
        self.cap = None
        self.data = {"schema": 1, "run_id": self.root.name, "started_at": now(),
                     "config": asdict(config), "config_hash": digest(asdict(config)),
                     "search_space": {"type": "trusted_lane_template", "lanes": legal_lanes(config.length),
                                      "template_hash": digest(render(1))},
                     "status": "running", "attempts": self.records, "baseline": None,
                     "selected": None, "termination_reason": None}

    def checkpoint(self):
        self.data["selected"] = self.best
        self.data["resource_cap"] = self.cap
        self.data["usage"] = self.tracker.to_dict() if self.tracker else {
            "accounted_tokens": 0, "estimated_cost_usd": 0, "records": []}
        self.data["tool_calls"] = getattr(getattr(self.evaluator, "runner", None), "calls", None)
        self.data["decisions"] = self.method.decisions
        write_json(self.root / "run.json", self.data)

    def set_phase(self, phase, detail=None):
        self.data["phase"] = phase
        self.data["phase_detail"] = detail
        self.checkpoint()

    def guarded_call(self, operation, state):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise BudgetExceededError("Run wall time exhausted")
        if hasattr(self.method, "service"):
            if remaining < self.config.model_timeout:
                raise BudgetExceededError("Insufficient wall time for another bounded model call")
            self.method.service.timeout = self.config.model_timeout
        return operation(state)

    def state(self):
        return {"length": self.config.length, "best_hash": self.best["candidate_hash"],
                "best": self.best, "resource_cap": self.cap,
                "goal": self.config.goal,
                "user_prompt": self.config.prompt,
                "target_latency": self.config.target_latency,
                "target_area": self.config.target_area,
                "attempts_remaining": self.config.candidate_limit-len(self.records),
                "remaining_tokens": self.tracker.remaining_tokens if self.tracker else None,
                "recent_attempts": self.records[-8:]}

    def evaluate(self, source, supplemental):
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
        started = time.monotonic()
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
            self.best = baseline
            self.checkpoint()
            invalid_actions = 0
            while len(self.records) < self.config.candidate_limit:
                state = self.state()
                try:
                    self.set_phase("orchestrator", f"Attempt {len(self.records)+1}: deciding next action")
                    action = self.guarded_call(self.method.action, state)
                    if action.get("action") == "stop":
                        reason = "explicit_stop"
                        break
                    parent = action.get("parent")
                    if action.get("action") == "explore":
                        if parent != self.best["candidate_hash"]:
                            raise ValueError("Exploration must start from incumbent")
                        feedback = None
                    elif action.get("action") == "repair":
                        failed = [r for r in self.records if r.get("candidate_hash") == parent
                                  and r.get("repairable", False)]
                        if not failed:
                            raise ValueError("Repair requires a recorded failed or over-cap parent")
                        feedback = failed[-1]["feedback"]
                    else:
                        raise ValueError("Invalid action")
                except (ValueError, TypeError, KeyError) as error:
                    invalid_actions += 1
                    self.data.setdefault("invalid_actions", []).append(str(error))
                    self.checkpoint()
                    if invalid_actions >= self.config.max_invalid_actions:
                        reason = "invalid_action_limit"
                        self.data["status"] = "run_failed"
                        break
                    continue
                invalid_actions = 0
                attempt = {"number": len(self.records)+1, "parent_hash": parent,
                           "action": action, "started_at": now(), "repairable": False}
                self.records.append(attempt)  # Charge before proposing, including malformed replies.
                self.checkpoint()
                try:
                    context = dict(state, parent_hash=parent,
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
                    self.set_phase("tester", f"Attempt {attempt['number']}: generating test vectors")
                    testing = self.guarded_call(self.method.tests, dict(context, candidate_hash=candidate,
                                                                       candidate_source=source))
                    cases = validate_cases(testing.get("cases"), self.config.length, maximum=8)
                    attempt["tester"] = testing
                    self.set_phase("evaluating", f"Attempt {attempt['number']}: Icarus simulation + Yosys synthesis")
                    result = self.evaluate(source, cases)
                    attempt["result"] = result
                    eligible = self.eligible(result, candidate, cases)
                    area_cap = self.config.target_area if self.config.target_area is not None else self.cap
                    feasible = eligible and result["resources"] <= area_cap
                    if self.config.goal == "min-latency":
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
                        delay = result.get("effective_delay") or result["latency"]
                        best_delay = (self.best.get("effective_delay") or self.best["latency"]) if self.best else float("inf")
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
                        break
                    if result["status"] == "pass" and not eligible:
                        reason = "invalid_evaluation_evidence"
                        self.data["status"] = "infrastructure_failed"
                        break
                    if not feasible:
                        failure = {"kind": "resource_cap_exceeded" if eligible else "evaluation_failed",
                                   "evaluation": result, "resource_cap": self.cap}
                        if eligible:
                            failure["excess_resources"] = result["resources"] - self.cap
                        attempt.update(repairable=True, feedback=failure)
                        self.checkpoint()  # Preserve failure evidence if diagnosis cannot finish.
                        try:
                            diagnosis = self.guarded_call(self.method.diagnose, {
                                "length": self.config.length, "candidate_hash": candidate,
                                "candidate_source": source, "cases": cases, "feedback": failure})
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
        except BudgetExceededError as error:
            reason = str(error)
            self.data["status"] = "budget_stopped" if self.best else "setup_failed"
        except KeyboardInterrupt:
            reason = "interrupted"
            self.data["status"] = "interrupted"
            interrupted = True
        except Exception as error:
            reason = type(error).__name__ + ": " + str(error)
            self.data["status"] = "run_failed"
        finally:
            self.data.update(termination_reason=reason, frozen_at=now(),
                             wall_seconds=time.monotonic()-started)
            self.checkpoint()
            self.data["selection_digest"] = digest(self.data)
            write_json(self.root / "run.json", self.data)
        if interrupted:
            raise KeyboardInterrupt
        return self.data
