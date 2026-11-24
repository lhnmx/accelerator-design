import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from accelerator_design.baselines.templates import legal_lanes, render, LEGAL_TOPOLOGIES, LEGAL_PIPELINED
from accelerator_design.cli import parser
from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.tools.evaluator import validate_source


class ExtendedTemplatesTest(unittest.TestCase):
    def test_legal_options(self):
        self.assertEqual(LEGAL_TOPOLOGIES, ("ripple", "tree"))
        self.assertEqual(LEGAL_PIPELINED, (False, True))

    def test_render_validation(self):
        for lanes in (1, 2, 4, 8, 16):
            for topo in ("ripple", "tree"):
                for pipe in (False, True):
                    src = render(lanes, topology=topo, pipelined=pipe)
                    validate_source(src)
                    self.assertIn("module dot_product", src)

    def test_invalid_render_options(self):
        with self.assertRaises(ValueError):
            render(3)
        with self.assertRaises(ValueError):
            render(4, topology="invalid")
        with self.assertRaises(ValueError):
            render(4, pipelined="yes")


class ConfigAndCliTest(unittest.TestCase):
    def test_cli_parsing(self):
        p = parser()
        args = p.parse_args([
            "run", "--team", "my-team", "--goal", "min-area",
            "--prompt", "Design for edge FPGA",
            "--target-latency", "4", "--target-area", "5000"
        ])
        self.assertEqual(args.goal, "min-area")
        self.assertEqual(args.prompt, "Design for edge FPGA")
        self.assertEqual(args.target_latency, 4)
        self.assertEqual(args.target_area, 5000)

    def test_run_config_validation(self):
        cfg = RunConfig("my-team", goal="balanced", prompt="Optimize ADP")
        self.assertEqual(cfg.goal, "balanced")
        self.assertEqual(cfg.prompt, "Optimize ADP")

        with self.assertRaises(ValueError):
            RunConfig("my-team", goal="invalid-goal")
        with self.assertRaises(ValueError):
            RunConfig("my-team", target_latency=-1)
        with self.assertRaises(ValueError):
            RunConfig("my-team", target_area=0)


from accelerator_design.core.records import digest


class MockEvaluator:
    def __init__(self):
        self.config_hash = digest({"mock": True})

    def evaluate(self, source, supplemental=None):
        import re
        lanes = int(re.search(r"LANES = (\d+)", source)[1])
        pipelined = "reg pipe_valid" in source
        if lanes == 8:
            latency = 3 if pipelined else 2
            resources = 6480
        elif lanes == 4:
            latency = 5 if pipelined else 4
            resources = 3812
        elif lanes == 2:
            latency = 9 if pipelined else 8
            resources = 2497
        else:
            latency = 17 if pipelined else 16
            resources = 2219

        return {
            "status": "pass",
            "candidate_hash": digest(source),
            "config_hash": self.config_hash,
            "supplemental_hash": digest(supplemental or []),
            "latency": latency,
            "resources": resources
        }


class GoalSelectionTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()

    def tearDown(self):
        self.temp.cleanup()

    def test_min_area_goal_selection(self):
        class MockMethod:
            def __init__(self):
                self.decisions = []
                self.proposals = [
                    {"lanes": 8, "topology": "ripple", "pipelined": False, "hypothesis": "fast but large"},
                    {"lanes": 4, "topology": "ripple", "pipelined": False, "hypothesis": "meets latency <= 4 with fewer gates"},
                ]
                self.idx = 0

            def action(self, state):
                return {"action": "explore" if self.idx < len(self.proposals) else "stop",
                        "parent": state["best_hash"], "reason": "test"}

            def proposal(self, state):
                p = self.proposals[self.idx]
                self.idx += 1
                return p

            def tests(self, state):
                return {"cases": [], "diagnosis": "ok"}

            def interpret(self, state):
                return {"interpretation": "ok"}

        evaluator = MockEvaluator()
        method = MockMethod()
        config = RunConfig("team", method="sweep", goal="min-area", target_latency=4, candidate_limit=2)
        controller = Controller(Path(self.temp.name) / "run", evaluator, method, config)
        res = controller.run()
        self.assertEqual(res["status"], "completed")
        # In min-area with target_latency=4, the 4-lane design (3812 cells) should be preferred over the 8-lane design (6480 cells)
        self.assertEqual(res["selected"]["resources"], 3812)
        self.assertEqual(res["selected"]["latency"], 4)


if __name__ == "__main__":
    unittest.main()
