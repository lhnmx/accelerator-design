"""Interactive live session simulator for demonstrating multi-agent communication."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
import threading
import time
import uuid


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    temp.replace(path)


def run_live_simulation(build_dir: Path, length: int = 16, candidates: int = 3) -> str:
    run_id = f"live-{uuid.uuid4().hex[:6]}"
    run_dir = build_dir / "live-sessions" / run_id
    run_file = run_dir / "run.json"

    data = {
        "run_id": run_id,
        "status": "running",
        "started_at": now(),
        "config": {
            "team": "live-session",
            "method": "four-agent",
            "length": length,
            "candidate_limit": candidates,
            "alpha": 4.0,
            "wall_seconds": 3600,
        },
        "config_hash": f"cfg-{uuid.uuid4().hex[:16]}",
        "search_space": {
            "type": "trusted_lane_template",
            "lanes": [1, 2, 4, 8, 16],
            "template_hash": "b14f246f4cde1589638914237a5d4713e551b3570a93124cc536cf7f9b5af43b",
        },
        "resource_cap": 480,
        "baseline": {
            "candidate_hash": f"base-{uuid.uuid4().hex[:12]}",
            "latency": length,
            "resources": 120,
            "status": "pass",
        },
        "selected": {
            "latency": length,
            "resources": 120,
            "status": "pass",
        },
        "usage": {
            "accounted_tokens": 1200,
            "estimated_cost_usd": 0.003,
            "records": [],
        },
        "attempts": [],
    }

    write_json(run_file, data)

    def worker():
        time.sleep(1.5)

        # ----------------- ATTEMPT 1: Explore 4 lanes -----------------
        att1 = {
            "number": 1,
            "started_at": now(),
            "parent_hash": data["baseline"]["candidate_hash"],
            "candidate_hash": f"cand1-{uuid.uuid4().hex[:8]}",
            "action": {
                "action": "explore",
                "parent": data["baseline"]["candidate_hash"],
                "reason": "Baseline 1-lane circuit takes 16 clock cycles. Let's explore moderate parallelization (4 lanes) to assess latency reduction and cell overhead.",
            },
        }
        data["attempts"].append(att1)
        data["usage"]["accounted_tokens"] += 1400
        data["usage"]["estimated_cost_usd"] += 0.005
        write_json(run_file, data)
        time.sleep(2.5)

        # Designer turn
        att1["proposal"] = {
            "lanes": 4,
            "hypothesis": "Proposing 4 parallel MAC lanes. Vector length is 16, so 4 lanes will compute the inner product in 4 cycles (quarter latency). Expected gate count is ~240 cells, well within the 480 cap.",
        }
        data["usage"]["accounted_tokens"] += 1100
        write_json(run_file, data)
        time.sleep(2.5)

        # Tester turn
        att1["tester"] = {
            "cases": [
                {"a": [-128, 127, 0, 1], "b": [127, -128, 0, -1]},
                {"a": [10, -10, 20, -20], "b": [1, 1, 1, 1]},
            ],
            "diagnosis": "Formulated 2 targeted test cases checking signed dynamic extremes, zero operands, and negative cancellation.",
        }
        data["usage"]["accounted_tokens"] += 950
        write_json(run_file, data)
        time.sleep(2.0)

        # Hardware Evaluator (Icarus + Yosys)
        att1["result"] = {
            "status": "pass",
            "latency": 4,
            "resources": 240,
        }
        att1["feasible"] = True
        att1["selected"] = True
        data["selected"] = dict(att1["result"])
        write_json(run_file, data)
        time.sleep(2.0)

        # Benchmarker turn
        att1["benchmarker"] = {
            "interpretation": "Hardware verified: Latency dropped from 16 to 4 cycles (4.0x speedup). Logic area is 240 cells (50% of the 480 cap). Promoted to new incumbent.",
        }
        data["usage"]["accounted_tokens"] += 800
        write_json(run_file, data)
        time.sleep(3.0)

        if candidates < 2:
            data["status"] = "completed"
            data["frozen_at"] = now()
            write_json(run_file, data)
            return

        # ----------------- ATTEMPT 2: Push to 16 lanes (Over-cap) -----------------
        att2 = {
            "number": 2,
            "started_at": now(),
            "parent_hash": att1["candidate_hash"],
            "candidate_hash": f"cand2-{uuid.uuid4().hex[:8]}",
            "action": {
                "action": "explore",
                "parent": att1["candidate_hash"],
                "reason": "Previous 4-lane design succeeded comfortably. Exploring maximum parallelism (16 lanes) to attempt single-cycle throughput.",
            },
        }
        data["attempts"].append(att2)
        data["usage"]["accounted_tokens"] += 1350
        data["usage"]["estimated_cost_usd"] += 0.005
        write_json(run_file, data)
        time.sleep(2.5)

        # Designer turn
        att2["proposal"] = {
            "lanes": 16,
            "hypothesis": "Proposing 16 lanes. Every element will be multiplied and summed in parallel in a single cycle (1 clock cycle total).",
        }
        data["usage"]["accounted_tokens"] += 1200
        write_json(run_file, data)
        time.sleep(2.5)

        # Tester turn
        att2["tester"] = {
            "cases": [{"a": [-128] * 16, "b": [127] * 16}],
            "diagnosis": "Stressing all 16 parallel multipliers simultaneously with worst-case negative operands.",
        }
        write_json(run_file, data)
        time.sleep(2.0)

        # Evaluator (Area cap exceeded!)
        att2["result"] = {
            "status": "pass",
            "latency": 1,
            "resources": 620,
        }
        att2["feasible"] = False
        att2["selected"] = False
        att2["repairable"] = True
        att2["feedback"] = {
            "kind": "resource_cap_exceeded",
            "resource_cap": 480,
            "excess_resources": 140,
            "tester_diagnosis": {
                "diagnosis": "Circuit computes correct answers in 1 cycle, but synthesized area reached 620 cells. This exceeds our 480 cell cap by 140 cells (+29.1%).",
                "recommendation": "Back off parallelism to 8 lanes. An 8-lane design will require only ~380 cells while still delivering 2-cycle latency.",
            },
        }
        write_json(run_file, data)
        time.sleep(2.0)

        # Benchmarker turn
        att2["benchmarker"] = {
            "interpretation": "Single-cycle speedup confirmed, but candidate violates resource constraints. Incumbent remains at 4 cycles.",
        }
        data["usage"]["accounted_tokens"] += 900
        write_json(run_file, data)
        time.sleep(3.0)

        if candidates < 3:
            data["status"] = "completed"
            data["frozen_at"] = now()
            write_json(run_file, data)
            return

        # ----------------- ATTEMPT 3: Repair to 8 lanes -----------------
        att3 = {
            "number": 3,
            "started_at": now(),
            "parent_hash": att2["candidate_hash"],
            "candidate_hash": f"cand3-{uuid.uuid4().hex[:8]}",
            "action": {
                "action": "repair",
                "parent": att2["candidate_hash"],
                "reason": "Accepting Tester's repair advice: retreating from 16 lanes to 8 lanes to fix the gate area overrun while retaining 8x speedup.",
            },
        }
        data["attempts"].append(att3)
        data["usage"]["accounted_tokens"] += 1400
        data["usage"]["estimated_cost_usd"] += 0.005
        write_json(run_file, data)
        time.sleep(2.5)

        # Designer turn
        att3["proposal"] = {
            "lanes": 8,
            "hypothesis": "Proposing 8 parallel lanes. Cycle latency will be 2 cycles (half of 4-lane design). Estimated cells: ~380, safely below 480 cap.",
        }
        data["usage"]["accounted_tokens"] += 1150
        write_json(run_file, data)
        time.sleep(2.5)

        # Tester turn
        att3["tester"] = {
            "cases": [
                {"a": [1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6, 7, -7, 8, -8], "b": [1] * 16}
            ],
            "diagnosis": "Verifying two-phase accumulation with alternating cancellation signs across both 8-element batches.",
        }
        write_json(run_file, data)
        time.sleep(2.0)

        # Evaluator
        att3["result"] = {
            "status": "pass",
            "latency": 2,
            "resources": 380,
        }
        att3["feasible"] = True
        att3["selected"] = True
        data["selected"] = dict(att3["result"])
        write_json(run_file, data)
        time.sleep(2.0)

        # Benchmarker turn
        att3["benchmarker"] = {
            "interpretation": "Optimal feasible design found: 2 clock cycles (8.0x speedup over baseline) using 380 cells (within cap). Optimization goal achieved.",
        }
        data["usage"]["accounted_tokens"] += 900
        data["status"] = "completed"
        data["frozen_at"] = now()
        write_json(run_file, data)

    threading.Thread(target=worker, daemon=True).start()
    return run_id
