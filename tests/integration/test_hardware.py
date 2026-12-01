"""Real Icarus/Yosys checks. Skipped explicitly when required tools are absent."""
import shutil
import tempfile
import unittest
from pathlib import Path

from accelerator_design.baselines.templates import architecture_space, legal_lanes, render
from accelerator_design.tools.evaluator import EvaluationConfig, Evaluator
from accelerator_design.tools.process import ToolRunner

AVAILABLE = all(shutil.which(tool) for tool in ("iverilog", "vvp", "yosys"))


@unittest.skipUnless(AVAILABLE, "Requires iverilog, vvp and yosys")
class HardwareTests(unittest.TestCase):
    def test_complete_search_space_simulation(self):
        # Every distinct source offered to the agents, at every supported N.
        for length in (16, 32, 64):
            evaluator = Evaluator(Path(self.temp.name)/f'n{length}',
                EvaluationConfig(length=length, random_cases=20), ToolRunner(600, 2000))
            for architecture in architecture_space(length):
                with self.subTest(length=length, architecture=architecture):
                    result = evaluator.evaluate(render(**architecture), synthesize=False)
                    self.assertEqual(result['status'], 'pass', result)
                    self.assertEqual(result['latency'], length//architecture['lanes'] + int(architecture['pipelined']))

    def evaluate(self, source, length=16):
        root = Path(self.temp.name)
        config = EvaluationConfig(length=length, random_cases=20)
        return Evaluator(root, config, ToolRunner(600)).evaluate(source)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def test_every_legal_lane_count_all_lengths(self):
        for length in (16, 32, 64):
            for lanes in legal_lanes(length):
                with self.subTest(length=length, lanes=lanes):
                    result = self.evaluate(render(lanes), length)
                    self.assertEqual(result["status"], "pass", result)
                    self.assertEqual(result["latency"], length//lanes)
                    self.assertGreater(result["resources"], 0)

    def test_extended_architectures(self):
        # Exercise every binary option combination at 4 lanes, including signed
        # arithmetic, reset, busy starts, pipelined completion and synthesis.
        from itertools import product
        for topology, pipelined, storage, adder in product(
                ("ripple", "tree"), (False, True), ("mux", "shift"), ("behavioral", "carry_save")):
            with self.subTest(topology=topology, pipelined=pipelined, storage=storage, adder=adder):
                result = self.evaluate(render(4, topology=topology, pipelined=pipelined,
                                              storage_mode=storage, adder_type=adder))
                self.assertEqual(result["status"], "pass", result)
                self.assertEqual(result["latency"], 4 + int(pipelined))
                self.assertIsInstance(result["logic_depth"], int)
                self.assertGreater(result["logic_depth"], 0)

    def test_existing_starter_baseline(self):
        source = (Path(__file__).resolve().parents[2]/"rtl/dot_product.sv").read_text()
        result = self.evaluate(source)
        self.assertEqual(result["status"], "pass", result)
        self.assertEqual(result["latency"], 16)

    def test_broken_arithmetic_rejected(self):
        source = render(2).replace("av * bv", "av + bv")
        result = self.evaluate(source)
        self.assertEqual(result["status"], "simulate_failed", result)
        self.assertIsNone(result["resources"])

    def test_busy_start_and_reset_bugs_rejected(self):
        mutations = [
            render(2).replace("if (busy) begin", "if (busy && !start) begin"),
            render(2).replace("if (reset) begin", "if (reset && !busy) begin"),
            render(2).replace("a_saved <= a; b_saved <= b;", "a_saved <= 0; b_saved <= 0;"),
        ]
        for source in mutations:
            with self.subTest(source=source):
                self.assertNotEqual(self.evaluate(source)["status"], "pass")

    def test_repeatable_resources(self):
        first = self.evaluate(render(2))
        second = self.evaluate(render(2))
        self.assertEqual(first["status"], "pass", first)
        self.assertEqual(second["status"], "pass", second)
        self.assertEqual(first["resources"], second["resources"])
        self.assertEqual(first["cell_types"], second["cell_types"])


if __name__ == "__main__":
    unittest.main()
