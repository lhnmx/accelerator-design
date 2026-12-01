"""Exercise real child processes without hardware tools or network access."""
import os
import selectors
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from accelerator_design.cli import evaluation_config, parser
from accelerator_design.tools.process import ToolError, ToolRunner


@unittest.skipUnless(os.name == "posix", "Resource limits require POSIX")
class ProcessLimitTests(unittest.TestCase):
    def test_large_artifact_does_not_consume_log_allowance(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = ToolRunner().run([sys.executable, "-c",
                "from pathlib import Path; Path('netlist.json').write_bytes(b'x'*(17*1024*1024)); print('done')"],
                tmp, 10, "synthesize", max_log_bytes=1024)
            self.assertEqual(text.strip(), "done")
            self.assertEqual((Path(tmp)/"netlist.json").stat().st_size, 17*1024*1024)

    def test_log_flood_is_bounded_and_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ToolError) as error:
                ToolRunner().run([sys.executable, "-c",
                    "import os; data=b'x'*65536\nwhile True: os.write(1, data)"],
                    tmp, 10, "synthesize", max_log_bytes=4096)
            self.assertEqual(error.exception.status, "log_limit")
            self.assertEqual((Path(tmp)/"synthesize.log").stat().st_size, 4096)

    def test_artifact_limit_is_explicit(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ToolError) as error:
                ToolRunner().run([sys.executable, "-c",
                    "from pathlib import Path; Path('netlist.json').write_bytes(b'x'*131072)"],
                    tmp, 10, "synthesize", max_artifact_bytes=65536)
            self.assertEqual(error.exception.status, "artifact_limit")
            self.assertEqual((Path(tmp)/"netlist.json").stat().st_size, 65536)

    def test_closed_stdout_does_not_escape_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ToolError) as error:
                ToolRunner().run([sys.executable, "-c",
                    "import os,time; os.close(1); os.close(2); time.sleep(10)"],
                    tmp, 0.2, "synthesize")
            self.assertEqual(error.exception.status, "tool_timeout")

    def test_session_deadline_is_not_a_repairable_tool_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = ToolRunner(seconds=0.2)
            with self.assertRaises(ToolError) as error:
                runner.run([sys.executable, "-c", "import time; time.sleep(10)"],
                           tmp, 10, "synthesize")
            self.assertEqual(error.exception.status, "wall_timeout")
            self.assertEqual(runner.calls, 1)

    def test_process_startup_does_not_extend_session_deadline(self):
        import subprocess
        popen = subprocess.Popen
        def slow_start(*args, **kwargs):
            child = popen(*args, **kwargs)
            time.sleep(0.25)
            return child
        for seconds, expected in ((0.2, "wall_timeout"), (10, "tool_timeout")):
            with self.subTest(seconds=seconds), tempfile.TemporaryDirectory() as tmp:
                runner = ToolRunner(seconds=seconds)
                selector = selectors.DefaultSelector()
                with patch("accelerator_design.tools.process.subprocess.Popen", side_effect=slow_start), \
                     patch("accelerator_design.tools.process.selectors.DefaultSelector", return_value=selector), \
                     patch.object(selector, "select", wraps=selector.select) as wait:
                    with self.assertRaises(ToolError) as error:
                        runner.run([sys.executable, "-c", "import time; time.sleep(10)"],
                                   tmp, 0.2, "synthesize")
                    # Setup already exhausted the winning budget: never wait again.
                    wait.assert_not_called()
                self.assertEqual(error.exception.status, expected)

    def test_cli_limits_reach_evaluation_config(self):
        args = parser().parse_args(["run", "--team", "test", "--tool-timeout", "12",
            "--synthesis-timeout", "240", "--synthesis-flow", "standard",
            "--max-log-mib", "2", "--max-artifact-mib", "64"])
        config = evaluation_config(args)
        self.assertEqual((config.tool_timeout, config.synthesis_timeout), (12, 240))
        self.assertEqual((config.max_log_bytes, config.max_artifact_bytes), (2*1024*1024, 64*1024*1024))
        self.assertEqual(args.wall_seconds, 3600)
        self.assertEqual(config.synthesis_flow, "standard")


if __name__ == "__main__":
    unittest.main()
