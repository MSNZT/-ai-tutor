"""Replay the actual first paid Flash failure, without making any network calls."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import lexical_autogen as auto

FIXTURES=Path(__file__).resolve().parent/"fixtures"


class LexicalPilotReplayTests(unittest.TestCase):
    def test_real_archived_failure_to_staged_candidate(self):
        fixture=auto.read(FIXTURES/"lexical_pilot_d_failure.json")
        revision=auto.read(FIXTURES/"lexical_pilot_d_revision.json")
        assignment=fixture["placement"]
        original=fixture["original"]
        # These digests are from the actual received response and edited placement.
        self.assertEqual(auto.digest(assignment),revision["placement_digest"])
        self.assertEqual(auto.digest(original),revision["source_response_digest"])
        # Test-only valid plan with dummy preceding chunks. No corpus rows or
        # source frequencies need to be copied into repository regression files.
        plan={"schema_version":auto.VERSION,"course":auto.fingerprint(ROOT),
              "from_level":"A0","through":"C1","chunks":[
                  {"id":"a","level":"A0","kind":"new","words":["fixturealpha","fixturebeta"]},
                  {"id":"b","level":"A1","kind":"new","words":["fixturegamma","fixturedelta"]},
                  {"id":"c","level":"A2","kind":"new","words":["fixtureepsilon","fixturezeta"]},
                  {"id":"d","level":"B1","kind":"new","words":["might","discover","online","social",
                                                               "realize","site","such","death"]}]}
        revision["plan_digest"]=auto.digest(plan)
        auto.validate_plan(ROOT,plan)
        chunk=plan["chunks"][-1]
        with self.assertRaisesRegex(ValueError,"Missing target in example or spoken context: discover"):
            auto.normalize_response(ROOT,plan,chunk,assignment,copy.deepcopy(original["response"]))
        before=(ROOT/"manifest.json").read_bytes()
        prices=auto.tariffs()
        state={"contract":auto.checkpoint_contract(plan,prices),"plan_digest":auto.digest(plan),
               "calls":[{"chunk":"d","phase":"placement","model":auto.PRO_MODEL,"status":"received",
                         "reserved_usd":.05359332},
                        {"chunk":"d","phase":"generate","model":auto.FLASH_MODEL,"status":"received",
                         "reserved_usd":.015852,"response_path":"responses/call-000002.json"}],
               "chunks":{"d":{"status":"failed","placement":assignment,
                              "error":"Missing target in example or spoken context: discover"}}}
        calls=[]
        def no_provider(body):
            self.fail("Offline repair attempted a paid call")
        def fake_review(body):
            calls.append(body["model"])
            self.assertEqual(body["model"],auto.PRO_MODEL)
            return {"approved":True,"issues":[]},{"prompt_tokens":10,"completion_tokens":10}
        with tempfile.TemporaryDirectory() as d:
            work=Path(d)
            auto.atomic_write(work/"state.json",state)
            auto.atomic_write(work/"responses/call-000002.json",original)
            offline=auto.finish_draft(ROOT,work,plan,prices,revision,client=no_provider)
            self.assertEqual(offline["status"],"awaiting_review")
            self.assertEqual(offline["paid_calls"],0)
            self.assertEqual(offline["repair"]["words"],6)
            self.assertEqual(auto.read(work/"state.json")["calls"],state["calls"])
            self.assertFalse((work/"candidate_course").exists())
            result=auto.finish_draft(ROOT,work,plan,prices,revision,budget=1,client=fake_review)
            self.assertEqual(result["status"],"staged")
            self.assertEqual(result["paid_calls"],1)
            self.assertEqual(calls,[auto.PRO_MODEL])
            self.assertEqual(result["assembly"]["approved_new_headwords"],6)
            self.assertEqual(result["assembly"]["deferred_words"],2)
            self.assertEqual(result["stage"]["new_headwords"],6)
            self.assertFalse(result["stage"]["release_ready"])
            self.assertEqual(auto.read(work/"responses/call-000002.json"),original)
            updated=auto.read(work/"state.json")
            self.assertEqual(updated["calls"][:2],state["calls"])
            self.assertEqual(updated["chunks"]["d"]["reviewed_packs_digest"],
                             auto.digest(updated["chunks"]["d"]["packs"]))
            self.assertEqual((ROOT/"manifest.json").read_bytes(),before)
            # A completed rerun never calls the provider or overwrites candidate.
            resumed=auto.finish_draft(ROOT,work,plan,prices,revision,budget=1,client=no_provider)
            self.assertEqual(resumed["paid_calls"],0)
            self.assertEqual((ROOT/"manifest.json").read_bytes(),before)
            updated["chunks"]["d"]["packs"][0]["question"]="What is different?"
            auto.atomic_write(work/"state.json",updated)
            with self.assertRaisesRegex(ValueError,"Approval is not bound"):
                auto.assemble(ROOT,work,plan,partial=True)


    def test_review_length_failure_has_offline_preview_without_approval(self):
        fixture=auto.read(FIXTURES/"lexical_pilot_d_failure.json")
        revision=auto.read(FIXTURES/"lexical_pilot_d_revision.json")
        assignment=fixture["placement"]
        plan={"schema_version":auto.VERSION,"course":auto.fingerprint(ROOT),
              "from_level":"A0","through":"C1","chunks":[
                  {"id":"a","level":"A0","kind":"new","words":["fixturealpha","fixturebeta"]},
                  {"id":"b","level":"A1","kind":"new","words":["fixturegamma","fixturedelta"]},
                  {"id":"c","level":"A2","kind":"new","words":["fixtureepsilon","fixturezeta"]},
                  {"id":"d","level":"B1","kind":"new","words":["might","discover","online","social",
                                                               "realize","site","such","death"]}]}
        packs=auto.normalize_response(ROOT,plan,plan["chunks"][-1],assignment,copy.deepcopy(revision["response"]))
        prices=auto.tariffs()
        state={"contract":auto.checkpoint_contract(plan,prices,review_v1=True),
               "plan_digest":auto.digest(plan),"calls":[
                   {"chunk":"d","phase":"placement","status":"received","reserved_usd":.05359332},
                   {"chunk":"d","phase":"generate","status":"received","reserved_usd":.015852},
                   {"chunk":"d","phase":"review","status":"failed_or_unknown","reserved_usd":.0714384,
                    "diagnostic":"finish_length"}],
               "chunks":{"d":{"status":"failed","failure_phase":"review","error":"finish_length",
                              "placement":assignment,"packs":packs}}}
        before=(ROOT/"manifest.json").read_bytes()
        with tempfile.TemporaryDirectory() as d:
            work=Path(d)
            auto.atomic_write(work/"state.json",state)
            receipt=auto.preview_draft(ROOT,work,plan,prices,"d")
            self.assertEqual(receipt["paid_calls"],0)
            self.assertEqual(receipt["new_headwords"],6)
            self.assertEqual(receipt["new_packs"],5)
            self.assertFalse(receipt["review_completed"])
            self.assertFalse(receipt["release_ready"])
            self.assertEqual(receipt["reserved_estimated_usd"],.140884)
            self.assertTrue((work/"editorial_preview_d"/"manifest.json").exists())
            self.assertEqual(auto.read(work/"state.json"),state)
            self.assertEqual(auto.preview_draft(ROOT,work,plan,prices,"d"),receipt)
            with self.assertRaisesRegex(ValueError,"No approved packs"):
                auto.assemble(ROOT,work,plan,partial=True)
            self.assertEqual((ROOT/"manifest.json").read_bytes(),before)
            result=auto.upgrade_review(ROOT,work,plan,prices)
            self.assertTrue(result["upgraded"])
            updated=auto.read(work/"state.json")
            self.assertEqual(updated["calls"],state["calls"])
            self.assertEqual(updated["chunks"],state["chunks"])
            self.assertEqual(auto.read(work/"state.before-bounded-review.json"),state)


if __name__=="__main__":
    unittest.main()
