"""A failing hardware subtest must never be reported as validated hardware."""
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("check_script", Path(__file__).resolve().parents[2]/"scripts/check.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class ValidationReportTests(unittest.TestCase):
    def test_missing_and_failed_version_probes_remain_explicit(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(check.ToolRunner, 'run') as probe:
            probe.side_effect = ['Icarus fixture version\nlicense text\n',
                                 check.ToolError('tool_timeout', 'injected')]
            result = check.tool_versions({'iverilog':'/fixture/iverilog', 'vvp':None,
                                          'yosys':'/fixture/yosys'}, Path(tmp)/'versions')
        self.assertEqual(result, {
            'iverilog':{'status':'reported','version':'Icarus fixture version'},
            'vvp':{'status':'missing','version':None},
            'yosys':{'status':'tool_timeout','version':None}})
        self.assertEqual(probe.call_count, 2)

    def test_multiple_subtest_failures_count_one_unsuccessful_method(self):
        class Sample(unittest.TestCase):
            def test_pass(self):
                pass

            def test_failures(self):
                for i in range(3):
                    with self.subTest(i=i):
                        self.fail("injected")

        result = unittest.TextTestRunner(stream=io.StringIO(), resultclass=check.CountingResult).run(
            unittest.defaultTestLoader.loadTestsFromTestCase(Sample))
        self.assertEqual(check.suite_summary(result),
                         {"run": 2, "passed": 1, "failures": 3, "errors": 0, "skipped": 0})
        self.assertFalse(check.hardware_validated(result))
