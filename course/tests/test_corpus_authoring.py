import json
import sys
from pathlib import Path
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from corpus_workspace import digest,file_digest
from corpus_authoring import author_batch,validate_proposal

class AuthoringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=CoursePackage(ROOT,allow_draft=True)
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output=Path(tmp.name)/"draft.json"
        ref={"word":"zebra","pos":"noun","glosses":["a striped African equid"],"tags":[]}
        ref={"reference_id":digest(ref),**ref}
        goals=[{"id":o["id"],"statement":o["statement"]} for o in self.course.outcomes("A1","lexis")]
        c={"expression":"zebra","pos":"noun","level_candidate":"A1","dictionary_candidates":[ref],"goal_candidates":goals,"status":"needs_sense_theme_level_review"}
        self.c={"candidate_id":digest(c),**c}
        self.queue={"schema_version":1,"course_version":self.course.metadata()["version"],"course_manifest_sha256":file_digest(ROOT/"manifest.json"),
                    "source_fingerprints":{"lexicon":"fixture","dictionary":"fixture"},"sources":{"fixture":"synthetic"},"candidates":[self.c]}
        self.p={"reference_id":ref["reference_id"],"goal_id":goals[0]["id"],"meaning_ru":"зебра","usage_ru":"исчисляемое существительное",
                "example":"A zebra has stripes.","practice":"We saw a zebra at the zoo.","delayed":"The zebra crossed the road.","learning_target":"productive_target"}
    def test_validate_reference_and_distinct_contexts(self):
        draft=validate_proposal(self.c,self.p)
        self.assertEqual(draft["practice_cloze"],"We saw a ___ at the zoo.")
        self.assertEqual(draft["delayed_cloze"],"The ___ crossed the road.")
        with self.assertRaisesRegex(ValueError,"Unknown"):
            validate_proposal(self.c,{**self.p,"reference_id":"fake"})
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            validate_proposal(self.c,{**self.p,"delayed":self.p["practice"]})
        with self.assertRaisesRegex(ValueError,"occurrence"):
            validate_proposal(self.c,{**self.p,"example":"A zebra saw a zebra."})
    def test_screen_resume_and_no_approval(self):
        calls=[]
        def evaluate(system,user,schema):
            calls.append(user)
            return json.dumps(self.p if len(calls)==1 else {"verdict":"accept"})
        r=author_batch(self.queue,self.course,self.output,evaluate,provider_identity="fixture",limit=1)
        self.assertEqual((r["attempted"],r["screened"],r["approved"]),(1,1,0))
        self.assertEqual(len(calls),2)
        r=author_batch(self.queue,self.course,self.output,evaluate,provider_identity="fixture")
        self.assertEqual(r["attempted"],0)
        self.assertEqual(len(calls),2)
        with self.assertRaisesRegex(ValueError,"identity"):
            author_batch(self.queue,self.course,self.output,evaluate,provider_identity="different")
    def test_failure_not_consumed_and_invalid_output_rejected(self):
        def fail(*args):
            raise RuntimeError("offline")
        with self.assertRaises(RuntimeError):
            author_batch(self.queue,self.course,self.output,fail,provider_identity="fixture")
        self.assertFalse(self.output.exists())
        r=author_batch(self.queue,self.course,self.output,lambda *a:"bad JSON",provider_identity="fixture")
        self.assertEqual((r["screened"],r["rejected"]),(0,1))
    def test_tampered_queue_rejected(self):
        self.queue["candidates"][0]["expression"]="other"
        with self.assertRaisesRegex(ValueError,"changed candidate"):
            author_batch(self.queue,self.course,self.output,lambda *a:"",provider_identity="fixture")
