import json
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from system_audit import audit

class SystemAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report=audit(ROOT)

    def test_all_outcomes_and_independent_pairs_are_in_inventory(self):
        r=self.report
        summary=r["summary"]
        self.assertEqual(summary["outcomes"],371)
        self.assertEqual(summary["materials"],406)
        self.assertEqual(summary["phases"],24)
        self.assertEqual(summary["diagnostic_pairs"],371)
        self.assertEqual(len({o["outcome_id"] for o in r["outcomes"]}),371)
        self.assertEqual(len({d["task_id"] for o in r["outcomes"] for d in o["diagnostics"].values()}),742)
        self.assertEqual(summary["practice_tasks"],4662)
        self.assertEqual(summary["lexical_review_tasks"],1708)
        self.assertEqual(summary["audio_jobs"],188)
        self.assertEqual(summary["reviewed_audio_available"],0)
        self.assertEqual(sum(l["routable_pairs"] for l in summary["levels"].values()),263)

    def test_missing_routes_and_observation_alignment_are_not_release_ready(self):
        s=self.report["summary"]
        self.assertFalse(s["release_ready"])
        self.assertEqual(s["guided_steps"],240)
        self.assertEqual(s["blockers"]["missing_guided_phases"],22)
        self.assertEqual(s["blockers"]["unmapped_guided_outcomes"],343)
        self.assertEqual(s["blockers"]["unbound_guided_steps"],226)
        self.assertEqual(sum(row["step_alignment"]=="lexical_exposure" for row in self.report["guided_steps"]),11)
        self.assertEqual(s["blockers"]["unpassed_gates"],66)
        self.assertEqual(s["blockers"]["blocked_diagnostic_pairs"],108)
        self.assertTrue(all(not s["acoustic_evidence"] for s in self.report["guided_steps"]))
        print("INTEGRATED_AUDIT_SUMMARY="+json.dumps(s,ensure_ascii=False,sort_keys=True))

    def test_no_private_answer_or_audio_script_in_report(self):
        def visit(value):
            if isinstance(value,dict):
                self.assertFalse(set(value)&{"reference_answers","correct_index","segments","criterion","response_text","wav"})
                for child in value.values():
                    visit(child)
            elif isinstance(value,list):
                for child in value:
                    visit(child)
        visit(self.report)
