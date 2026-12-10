"""Command-line evaluation, bounded runs, and comparison experiments."""
from __future__ import annotations

import argparse
import json
import math
import secrets
import time
import uuid
from dataclasses import asdict
from pathlib import Path

from .agents.methods import AGENT_METHODS, AgentMethod, ScriptedMethod, SweepMethod
from .core.controller import Controller, RunConfig
from .core.llm import BudgetExceededError, BudgetTracker, LLMService
from .core.records import digest, write_json, write_json_exclusive
from .core.provenance import implementation_identity
from .core.sessions import load_previous, restore_usage, revised_limits, continuation_attempt_limit
from .experiments import freeze_manifest, heldout, summarize, reported_model_identity
from .tools.evaluator import EvaluationConfig, Evaluator
from .tools.process import ToolRunner


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    sub = result.add_subparsers(dest="command", required=True)
    report = sub.add_parser('report', help='Verify and summarize saved comparison evidence without running models or tools')
    report.add_argument('comparison', type=Path, help='Directory containing selection_manifest.json and heldout.json')
    report.add_argument('--output', type=Path, help='Also save the verified summary to a new JSON file; never overwrite')
    for name in ("evaluate", "run", "compare"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--team", required=True)
        cmd.add_argument("--output", type=Path, default=Path("build"))
        cmd.add_argument("--length", type=int, choices=(16, 32, 64), default=16)
        cmd.add_argument("--seed", type=int, default=2026)
        cmd.add_argument("--random-cases", type=int, default=100)
        cmd.add_argument("--cycle-limit", type=int, default=256)
        cmd.add_argument("--tool-timeout", type=float, default=60)
        cmd.add_argument("--synthesis-timeout", type=float, default=300)
        cmd.add_argument("--synthesis-flow", choices=("bounded", "standard"), default="bounded")
        cmd.add_argument("--max-log-mib", type=int, default=16)
        cmd.add_argument("--max-artifact-mib", type=int, default=128)
        cmd.add_argument("--wall-seconds", type=float, default=3600)
        cmd.add_argument("--tool-calls", type=int, default=200)
        cmd.add_argument("--iverilog", default="iverilog")
        cmd.add_argument("--vvp", default="vvp")
        cmd.add_argument("--yosys", default="yosys")
        if name == "evaluate":
            cmd.add_argument("--rtl", required=True, type=Path,
                             help="Trusted local source only; agents cannot supply arbitrary RTL")
            continue
        cmd.add_argument("--candidates", type=int, default=6)
        cmd.add_argument("--min-candidates", type=int, default=3)
        cmd.add_argument("--patience", type=int, default=3)
        cmd.add_argument("--alpha", type=float, default=4.0)
        cmd.add_argument("--live", action="store_true", help="Explicitly authorize real model calls")
        cmd.add_argument("--provider", choices=("openai",))
        cmd.add_argument("--model")
        cmd.add_argument("--response-format", choices=('auto', 'json_object', 'json_schema'), default='auto',
                         help="Auto uses strict role schemas for supported GPT-4o/4.1 models")
        cmd.add_argument("--tokens", type=int, default=100000)
        cmd.add_argument("--dollars-per-run", type=float)
        cmd.add_argument("--input-usd-per-million", type=float)
        cmd.add_argument("--output-usd-per-million", type=float)
        cmd.add_argument("--completion-tokens", type=int, default=2048)
        cmd.add_argument("--model-timeout", type=float, default=60)
        cmd.add_argument("--goal", choices=("min-latency", "min-area", "balanced", "min-delay"), default="min-latency",
                         help="Optimization goal: min-latency, min-area, balanced (ADP), or min-delay")
        cmd.add_argument("--prompt", help="Natural-language design directive passed to agents")
        cmd.add_argument("--target-latency", type=int, help="Optional latency target in clock cycles")
        cmd.add_argument("--target-area", type=int, help="Optional gate count ceiling")
        if name == "run":
            cmd.add_argument("--run-id", help="Explicit local run identity")
            cmd.add_argument("--resume", type=Path, help="Continue a finalized non-comparison segment")
            cmd.add_argument("--resume-token-limit", type=int, help="Explicit new TOTAL session token limit")
            cmd.add_argument("--resume-dollar-limit", type=float, help="Explicit new TOTAL session dollar limit")
            cmd.add_argument("--method", choices=("sweep", "scripted", "single-agent", "four-agent", "four-agent-no-supplemental"), default="sweep")
        else:
            cmd.add_argument("--methods", nargs="+", choices=("sweep", "single-agent", "four-agent", "four-agent-no-supplemental"),
                             default=["sweep", "single-agent", "four-agent"])
            cmd.add_argument("--lengths", nargs="+", type=int, choices=(16, 32, 64), default=[16, 32, 64])
            cmd.add_argument("--repetitions", type=int, default=5)
            cmd.add_argument("--heldout-seed", type=int,
                             help="Optional reproducibility seed; otherwise generated after selection freeze")
            cmd.add_argument("--total-dollar-limit", type=float)
    return result


def evaluation_config(args, length=None, seed=None):
    return EvaluationConfig(length=args.length if length is None else length,
                            seed=args.seed if seed is None else seed,
                            random_cases=args.random_cases, cycle_limit=args.cycle_limit,
                            tool_timeout=args.tool_timeout,
                            synthesis_timeout=args.synthesis_timeout,
                            synthesis_flow=args.synthesis_flow,
                            max_log_bytes=args.max_log_mib*1024*1024,
                            max_artifact_bytes=args.max_artifact_mib*1024*1024,
                            iverilog=args.iverilog, vvp=args.vvp, yosys=args.yosys)


def validate_live(args, methods, model_runs):
    if not set(methods) & set(AGENT_METHODS):
        return
    if not args.live or args.provider != "openai" or not args.model:
        raise ValueError("Live agent runs require --live --provider openai --model MODEL")
    values = (args.dollars_per_run, args.input_usd_per_million, args.output_usd_per_million)
    if any(x is None or not math.isfinite(x) or x <= 0 for x in values):
        raise ValueError("Explicit positive dollar cap and frozen input/output prices are required")
    if args.command == "compare":
        if args.total_dollar_limit is None or not math.isfinite(args.total_dollar_limit):
            raise ValueError("Comparison requires --total-dollar-limit")
        if model_runs * args.dollars_per_run > args.total_dollar_limit:
            raise ValueError("Sum of per-run dollar caps exceeds the authorized comparison limit")


def execute_run(args, root, method, length, seed, previous=None, *, expected_implementation=None):
    started_monotonic = time.monotonic()
    if expected_implementation is not None and implementation_identity() != expected_implementation:
        raise ValueError('Implementation changed during comparison; no new run was started')
    goal = getattr(args, "goal", "min-latency")
    prompt = getattr(args, "prompt", None)
    target_latency = getattr(args, "target_latency", None)
    target_area = getattr(args, "target_area", None)
    config = RunConfig(args.team, method, length, args.candidates, args.alpha,
                       args.wall_seconds, model_timeout=args.model_timeout,
                       goal=goal, prompt=prompt,
                       target_latency=target_latency, target_area=target_area,
                       min_candidates=args.min_candidates, patience=args.patience)
    tracker = None
    service = None
    if method == "sweep":
        strategy = SweepMethod(length, seed)
    elif method == "scripted":
        strategy = ScriptedMethod(length)
    else:
        tracker = BudgetTracker(args.tokens, args.dollars_per_run,
                                (args.input_usd_per_million, args.output_usd_per_million))
        if previous:
            restore_usage(tracker, previous["usage"])
        service = LLMService(tracker, args.model, timeout=args.model_timeout,
                             transcript_path=root / 'model_calls.jsonl')
        strategy = AgentMethod(service, length, single=method == "single-agent",
                               completion_tokens=args.completion_tokens,
                               prompt=prompt, goal=goal,
                               target_latency=target_latency, target_area=target_area,
                               response_format=args.response_format,
                               supplemental_cases=method != "four-agent-no-supplemental")
    evaluator = Evaluator(root.parent / (root.name + "-tools"), evaluation_config(args, length, seed),
                          ToolRunner(args.wall_seconds, args.tool_calls))
    controller = Controller(root, evaluator, strategy, config, tracker, previous,
                            started_monotonic=started_monotonic)
    if expected_implementation is not None and controller.data['implementation'] != expected_implementation:
        raise ValueError('Implementation changed during initialization; no model calls were started')
    controller.data["cli_arguments"] = {k: str(v) if isinstance(v, Path) else v
                                        for k, v in vars(args).items() if k not in ("resume", "run_id", "resume_token_limit", "resume_dollar_limit")}
    controller.data["evaluation_settings"] = asdict(evaluator.config)
    controller.data["inference_settings"] = None if tracker is None else {
        "provider": args.provider, "model": args.model, "tokens": args.tokens,
        "dollars": args.dollars_per_run, "pricing_per_million": list(tracker.pricing),
        "completion_tokens": args.completion_tokens, "temperature": 0.2,
        "sdk_retries": 0, "model_timeout": args.model_timeout,
        "response_format": strategy.response_format, "context_policy": "compact-indexed-designs-v5",
        "response_schema_policy": "legal-actions-indexed-designs-v3" if strategy.response_format == 'json_schema' else None,
        "token_reservation_policy": "tiktoken15pct128-schema-bytes-v2"}
    try:
        return controller.run()
    finally:
        if service is not None:
            service.close()


def main(argv=None):
    argparser = parser()
    args = argparser.parse_args(argv)
    try:
        if args.command == 'report':
            try:
                report = summarize(args.comparison/'selection_manifest.json', args.comparison/'heldout.json')
            except (KeyError, TypeError, AttributeError) as error:
                raise ValueError('Malformed comparison evidence') from error
            if args.output is not None:
                write_json_exclusive(args.output, report)
            print(json.dumps(report, indent=2))
            return 0
        previous = None
        if args.command == "run" and args.resume:
            previous = load_previous(args.resume)
            requested_limit, run_id, output = args.candidates, args.run_id, args.output
            requested_tokens, requested_dollars = args.resume_token_limit, args.resume_dollar_limit
            saved = previous["cli_arguments"]
            for key, value in saved.items():
                setattr(args, key, value)
            args.output, args.run_id = output, run_id
            args.tokens, args.dollars_per_run = revised_limits(saved, requested_tokens, requested_dollars)
            previous["budget_revision"] = {
                "previous_token_limit": saved["tokens"], "token_limit": args.tokens,
                "previous_dollar_limit": saved["dollars_per_run"], "dollar_limit": args.dollars_per_run,
                "explicitly_changed": requested_tokens is not None or requested_dollars is not None}
            args.candidates = continuation_attempt_limit(previous, requested_limit)
            if previous.get("wall_seconds", 0) >= args.wall_seconds:
                raise ValueError("Session wall budget exhausted")
        if args.command == "run" and not args.resume and (args.resume_token_limit is not None or args.resume_dollar_limit is not None):
            raise ValueError("Budget extension requires --resume")
        if not args.team or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for c in args.team):
            raise ValueError("Invalid team name")
        if not 0 < args.wall_seconds <= 86400 or not 1 <= args.tool_calls <= 100000:
            raise ValueError("Invalid process budget")
        run_id = getattr(args, "run_id", None) or (args.command + "-" + uuid.uuid4().hex[:12])
        if not run_id or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for c in run_id):
            raise ValueError("Invalid run ID")
        root = Path(args.output).resolve() / args.team / run_id
        if args.command == "evaluate":
            evaluator = Evaluator(root, evaluation_config(args), ToolRunner(args.wall_seconds, args.tool_calls))
            outcome = evaluator.evaluate(args.rtl.read_text())
            print(json.dumps(outcome, indent=2))
            return 0 if outcome["status"] == "pass" else 1
        methods = [args.method] if args.command == "run" else args.methods
        count = 1 if args.command == "run" else args.repetitions*len(args.lengths)*sum(
            m != "sweep" for m in methods)
        validate_live(args, methods, count)
        if args.command == "run":
            claim = None
            if previous:
                RunConfig(**dict(previous["config"], candidate_limit=args.candidates))
                if root.exists():
                    raise ValueError("Run directory already exists")
                if (previous.get("tool_calls") or 0) >= args.tool_calls:
                    raise ValueError("Session tool-call budget exhausted")
                if args.method in AGENT_METHODS:
                    preflight = BudgetTracker(args.tokens, args.dollars_per_run,
                                              (args.input_usd_per_million, args.output_usd_per_million))
                    restore_usage(preflight, previous["usage"])
                # Exclusive claim prevents branching the same cumulative budget twice.
                claim = Path(previous["source_run"]).parent / "continued-to.json"
                write_json_exclusive(claim, {"run": str(root / "run.json")})
            try:
                outcome = execute_run(args, root, args.method, args.length, args.seed, previous)
            except BaseException:
                # Initialization can fail before a segment exists (for example,
                # missing candidate files). No model calls occur before the
                # first checkpoint. Keep claims once any run record exists.
                if claim is not None and not (root / "run.json").exists():
                    claim.unlink(missing_ok=True)
                raise
            print(json.dumps({"run": str(root / "run.json"), "status": outcome["status"],
                              "reason": outcome["termination_reason"]}, indent=2))
            return 0 if outcome["status"] in ("completed", "budget_stopped", "paused", "stopped") else 1
        if not 1 <= args.repetitions <= 100 or len(set(methods)) != len(methods) or len(set(args.lengths)) != len(args.lengths):
            raise ValueError("Invalid or duplicate comparison dimensions")
        if args.heldout_seed is not None and args.heldout_seed in range(args.seed, args.seed + args.repetitions):
            raise ValueError("Held-out seed must differ from every development seed")
        root.mkdir(parents=True)
        runs, planned = [], []
        # Interleave methods within each workload/repetition. All sweep repetitions
        # remain explicit, including exhaustive repeats, for simple matched suites.
        for repetition in range(args.repetitions):
            for length in args.lengths:
                order = methods[repetition % len(methods):] + methods[:repetition % len(methods)]
                for method in order:
                    run_root = root / f"n{length}-r{repetition}-{method}"
                    planned.append({"method": method, "length": length})
                    runs.append(run_root / "run.json")
        frozen = {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()
                  if k != "heldout_seed"}
        implementation = implementation_identity()
        plan = {"scheduled": planned, "settings": frozen, "created_before_runs": True,
                "implementation": implementation}
        plan["digest"] = digest(plan)
        write_json(root / "plan.json", plan)
        inference_records = []
        for run_path, spec in zip(runs, planned):
            repetition = int(run_path.parent.name.split("-r")[1].split("-")[0])
            outcome = execute_run(args, run_path.parent, spec["method"], spec["length"], args.seed+repetition,
                                  expected_implementation=implementation)
            inference_records.extend(outcome.get('usage', {}).get('records', []))
            if reported_model_identity(inference_records)['status'] == 'mixed':
                raise ValueError('Provider-reported model identity changed; comparison stopped before another run')
        if implementation_identity() != implementation:
            raise ValueError('Implementation changed during comparison; held-out evaluation was not started')
        manifest = freeze_manifest(root, runs, planned)
        heldout_seed = args.heldout_seed if args.heldout_seed is not None else secrets.randbits(63)
        while heldout_seed in range(args.seed, args.seed + args.repetitions):
            heldout_seed = secrets.randbits(63)
        outcomes = heldout(manifest, evaluation_config(args), heldout_seed)
        report = summarize(manifest, outcomes)
        write_json(root / "summary.json", report)
        print(json.dumps({"directory": str(root), "summary": report}, indent=2))
        return 0 if all(r["heldout_valid"] == r["scheduled"] for r in report["rows"]) else 1
    except (ValueError, OSError, BudgetExceededError) as error:
        argparser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
