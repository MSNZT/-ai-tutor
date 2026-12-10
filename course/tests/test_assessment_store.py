import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from assessment import AssessmentPackage
from assessment_store import AssessmentStore
from assessment_schema import DIMENSIONS

class StoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.package=AssessmentPackage(ROOT,allow_draft=True)
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"learner.sqlite"
        self.store=AssessmentStore(self.path,self.package,consent_to_store_artifacts=True)
    def observation(self,t,profile="p",**kw):
        return {"task_id":t["id"],"artifacts":{k:self.store.put_artifact(profile,k,("fixture "+k).encode()) for k in t["requirements"]},"assistance_used":False,"technical_failure":False,"elapsed_seconds":12,
                "ratings":{k:"demonstrated" for k in DIMENSIONS[t["domain"]]},"reviewer":"fixture","evidence_notes":"synthetic protocol fixture",**kw}
    def test_persistent_resume_and_exposure(self):
        aid=self.store.start("p","assessment.en.a0.a")
        t=self.store.present("p",aid)
        self.store.submit("p",aid,self.observation(t))
        reopened=AssessmentStore(self.path,self.package,consent_to_store_artifacts=True)
        self.assertEqual(reopened.active_attempt("p"),aid)
        self.assertNotEqual(reopened.present("p",aid)["id"],t["id"])
        with self.assertRaisesRegex(ValueError,"Resume"):
            reopened.start("p","assessment.en.a0.b")
        reopened.abandon("p",aid)
        second=reopened.start("p","assessment.en.a0.a")
        self.assertNotEqual(second,aid)
        while True:
            task=reopened.present("p",second)
            if reopened.submit("p",second,self.observation(task))=="complete":
                break
        report=reopened.report("p",second)
        self.assertTrue(all("previous_exposure" in item["reasons"] for item in report["items"]))
        self.assertIsNone(report["level_awarded"])
    def test_profile_isolation_and_no_fake_hash(self):
        aid=self.store.start("p","assessment.en.a0.a")
        with self.assertRaises(KeyError):
            self.store.present("other",aid)
        t=self.store.present("p",aid)
        r=self.observation(t,profile="other")
        with self.assertRaisesRegex(ValueError,"Missing or corrupt"):
            self.store.submit("p",aid,r)
        self.assertEqual(self.store.present("p",aid)["id"],t["id"])
    def test_no_submission_before_presentation_or_twice(self):
        aid=self.store.start("p","assessment.en.a0.a")
        t=self.package.public_form("assessment.en.a0.a")["tasks"][0]
        r=self.observation(t)
        with self.assertRaisesRegex(ValueError,"Present"):
            self.store.submit("p",aid,r)
        self.store.present("p",aid)
        self.store.submit("p",aid,r)
        with self.assertRaises(ValueError):
            self.store.submit("p",aid,r)
        with self.assertRaisesRegex(ValueError,"withheld"):
            self.store.report("p",aid)
    def test_consent_and_delete(self):
        s=AssessmentStore(self.path,self.package)
        with self.assertRaisesRegex(ValueError,"consent"):
            s.put_artifact("p","written_response",b"fixture")
        aid=s.start("p","assessment.en.a0.a")
        s.delete_profile("p")
        self.assertEqual(s.history("p"),[])
        with self.assertRaises(KeyError):
            s.present("p",aid)
    def test_no_level_even_with_positive_artifact_hashes(self):
        aid=self.store.start("p","assessment.en.a0.b")
        while True:
            t=self.store.present("p",aid)
            if self.store.submit("p",aid,self.observation(t))=="complete":
                break
        report=self.store.report("p",aid)
        self.assertIsNone(report["level_awarded"])
        self.assertTrue(any("reviewed_audio_unavailable" in x["reasons"] for x in report["items"]))
