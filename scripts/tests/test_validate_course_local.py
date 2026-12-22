"""Self-tests for the local validator; never invoke the full course or a model."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPT=Path(__file__).resolve().parents[1]/"validate_course_local.py"
sys.path.insert(0,str(SCRIPT.parent))
spec=importlib.util.spec_from_file_location("validate_course_local",SCRIPT)
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class LocalValidationTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.report=Path(directory.name)
        self.validation=module.Validation(self.report)

    def test_expected_gate_is_not_arbitrary_failure(self):
        v=self.validation
        self.assertTrue(v.python("expected","-c","print('draft gate'); raise SystemExit(1)",
                                 expected_failure=True,expected_marker="draft gate"))
        self.assertFalse(v.python("unexpected_success","-c","print('draft gate')",
                                  expected_failure=True,expected_marker="draft gate"))
        self.assertFalse(v.python("unexpected_failure","-c","raise SystemExit(1)",
                                  expected_failure=True,expected_marker="draft gate"))
        self.assertFalse(v.python("crash","-c","raise ValueError('draft gate')",
                                  expected_failure=True,expected_marker="draft gate"))
        self.assertTrue(v.python("later","-c","print('independent check')"))
        self.assertEqual(v.summary(),1)
        report=json.loads((self.report/"summary.json").read_text())
        self.assertFalse(report["passed"])
        self.assertEqual(report["failed"],["unexpected_success","unexpected_failure","crash"])
        self.assertFalse(report["live_models_tested"])
        self.assertFalse(report["microphone_tested"])

    def test_mobile_validation_does_not_require_swift(self):
        v=self.validation
        v.add("svelte_unit","passed")
        v.swift_check()
        self.assertEqual(v.summary(),0)
        report=json.loads((self.report/"summary.json").read_text())
        self.assertTrue(report["passed"])
        self.assertEqual(report["product_client"],"mobile_web")
        self.assertEqual(report["not_applicable"],["swift_beta"])
        self.assertEqual(report["skipped"],[])

    def test_full_offline_report_does_not_claim_browser_acceptance(self):
        v=self.validation
        v.add("svelte_check","passed")
        v.add("svelte_unit","passed")
        v.add("svelte_build","passed")
        self.assertEqual(v.summary(),0)
        report=json.loads((self.report/"summary.json").read_text())
        self.assertTrue(report["full_validation_passed"])
        self.assertFalse(report["browser_e2e_tested"])
        self.assertTrue(report["manual_mobile_acceptance_required"])
        self.assertEqual(report["skipped"],[])

    def test_explicit_partial_run_is_not_complete(self):
        v=self.validation
        v.add("course_unit_tests","skipped",reason="explicit")
        self.assertEqual(v.summary(),2)
        report=json.loads((self.report/"summary.json").read_text())
        self.assertFalse(report["passed"])
        self.assertEqual(report["skipped"],["course_unit_tests"])

    def test_partial_mode_cannot_claim_full_validation(self):
        v=module.Validation(self.report,mode="fast")
        v.add("quick","passed")
        v.excluded("slow")
        self.assertEqual(v.summary(),0)
        report=json.loads((self.report/"summary.json").read_text())
        self.assertTrue(report["passed"])
        self.assertFalse(report["full_validation_passed"])
        self.assertEqual(report["mode"],"fast")

    def test_timeout_does_not_count_as_expected_failure(self):
        v=module.Validation(self.report,timeout_seconds=0.1)
        self.assertFalse(v.python("slow","-c","import time; time.sleep(10)",
                                  expected_failure=True))
        self.assertEqual(v.results[-1]["reason"],"stage_timeout")
        self.assertFalse(v.summary()==0)

    def test_level_selection_and_timing_report(self):
        runner=SCRIPT.with_name("course_test_runner.py")
        runner_spec=importlib.util.spec_from_file_location("course_test_runner",runner)
        r=importlib.util.module_from_spec(runner_spec)
        runner_spec.loader.exec_module(r)
        course=self.report/"fixture_course"
        tests=course/"tests"
        tests.mkdir(parents=True)
        for name in ("test_a0_example","test_a1_example","test_b2_example",
                     "test_migration_old","test_grading","test_lexical_autogen"):
            (tests/(name+".py")).write_text(
                "import unittest\nclass Example(unittest.TestCase):\n"
                "    def test_ok(self): self.assertTrue(True)\n",encoding="utf-8")
        self.assertEqual(r.select_modules(tests,"level","A1"),
                         ["test_a0_example","test_a1_example","test_grading"])
        self.assertEqual(len(r.select_modules(tests,"full")),6)
        with self.assertRaisesRegex(ValueError,"Missing FAST"):
            r.select_modules(tests,"fast")
        timing=self.report/"timing.json"
        self.assertTrue(self.validation.python("timed",runner,
            "--mode","level","--level","A1","--course-root",course,"--timings",timing,cwd=course))
        result=json.loads(timing.read_text())
        self.assertEqual(result["tests_run"],3)
        self.assertEqual(len(result["timings"]),3)
        self.assertIn("test_b2_example",result["omitted_modules"])
        self.assertTrue(result["passed"])


if __name__=="__main__":
    unittest.main()
