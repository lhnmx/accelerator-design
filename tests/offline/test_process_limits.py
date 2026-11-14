"""Exercise real child processes without hardware tools or network access."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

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
