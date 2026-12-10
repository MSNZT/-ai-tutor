import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from assessment import AssessmentPackage

class AssessmentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p=AssessmentPackage(ROOT,allow_draft=True)

    def test_explicit_draft(self):
        with self.assertRaisesRegex(ValueError,"opt-in"):
            AssessmentPackage(ROOT)

    def test_catalog_and_public_boundary(self):
        self.assertEqual(len(self.p.catalog()),12)
        self.assertEqual(len(self.p.catalog("A0")),2)
        ids=set()
        for f in self.p.catalog():
            public=self.p.public_form(f["id"])
            self.assertEqual(len(public["tasks"]),9)
            for t in public["tasks"]:
                ids.add(t["id"])
                for key in ("criterion","segments","role","dimensions","reference"):
                    self.assertNotIn(key,t)
        self.assertEqual(len(ids),108)

    def observation(self,t,**kwargs):
        dims={"grammar":["target_form","meaning"],"lexis":["target_sense","appropriateness"],"reading":["comprehension","source_fidelity"],"writing":["task_fulfilment","organisation","language_control","register"],"listening":["comprehension","source_fidelity"],"speaking":["task_fulfilment","language_control","coherence","interaction","intelligibility"],"phonology":["target_acoustic_feature","intelligibility"],"pragmatics":["appropriateness","source_fidelity","interaction_or_mediation"],"integration":["task_fulfilment","source_fidelity","modality_evidence"]}
        return {"task_id":t["id"],"artifacts":{k:"a"*64 for k in t["requirements"]},"assistance_used":False,"technical_failure":False,"elapsed_seconds":12,"ratings":{k:"demonstrated" for k in dims[t["domain"]]},"reviewer":"synthetic fixture","evidence_notes":"fixture only",**kwargs}

    def test_sequence_and_version_pin(self):
        s=self.p.begin("assessment.en.a0.a",previously_exposed=False)
        t=self.p.next_task(s)
        new=self.p.submit(s,self.observation(t))
        self.assertEqual(s["submitted"],[])
        with self.assertRaisesRegex(ValueError,"current task"):
            self.p.submit(new,self.observation(t))
        new["revision"]=99
        with self.assertRaisesRegex(ValueError,"revision"):
            self.p.next_task(new)

    def test_all_positive_does_not_award_level(self):
        s=self.p.begin("assessment.en.a0.a",previously_exposed=False)
        while (t:=self.p.next_task(s)) is not None:
            s=self.p.submit(s,self.observation(t))
        report=self.p.diagnostic_report(s)
        self.assertTrue(report["completed"])
        self.assertIsNone(report["level_awarded"])
        self.assertEqual(report["mastery_updates"],[])
        self.assertTrue(any("reviewed_audio_unavailable" in x["reasons"] for x in report["items"]))

    def test_assisted_exposed_and_missing_evidence(self):
        s=self.p.begin("assessment.en.a0.a",previously_exposed=True)
        s=self.p.submit(s,self.observation(self.p.next_task(s),assistance_used=True,artifacts={}))
        with self.assertRaisesRegex(ValueError,"withheld"):
            self.p.diagnostic_report(s)
        while (t:=self.p.next_task(s)) is not None:
            s=self.p.submit(s,self.observation(t))
        r=self.p.diagnostic_report(s)["items"][0]
        self.assertEqual(r["observation_status"],"ungraded")
        self.assertEqual(set(r["reasons"]),{"previous_exposure","assisted","missing_required_evidence"})

    def test_role_separate_from_rubric(self):
        s=self.p.begin("assessment.en.a1.a",previously_exposed=False)
        while self.p.next_task(s)["domain"]!="speaking":
            s=self.p.submit(s,self.observation(self.p.next_task(s)))
        role=self.p.examiner_role(s)
        self.assertIn("£",role)
        self.assertNotIn("criterion",role)
        self.assertNotIn("role",self.p.next_task(s))
