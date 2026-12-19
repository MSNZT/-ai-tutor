import sys
import unittest
from pathlib import Path
from copy import deepcopy
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from bridge_acceptance import BridgePilot,inventory

class BridgePilotTests(unittest.TestCase):
    def setUp(self):
        self.pilot=BridgePilot(ROOT)

    def observations(self,stage):
        form=self.pilot.public_form(stage)
        keys={k["id"]:k for k in self.pilot.examiner_form(stage)["keys"]}
        result={}
        for t in form["tasks"]:
            key=keys[t["id"]]
            if t["modality"]=="dialogue":
                result[t["id"]]={"assisted":False,"human_heard":True,"technical_failure":False,
                    "ratings":{c["id"]:"demonstrated" for c in key["components"]}}
            else:
                result[t["id"]]={"assisted":False,"delivered":True,"technical_failure":False,"answer":key["correct"]}
        return result

    def review(self,stage,rows,at="2026-01-01T10:00:00+00:00"):
        return self.pilot.review(stage,rows,participant="fixture-01",reviewer="fixture",observed_at=at,previously_exposed=[])

    def test_inventory_and_no_keys_in_public_forms(self):
        self.assertEqual(inventory(ROOT)["tasks"],12)
        for stage in ("initial","delayed"):
            form=self.pilot.public_form(stage)
            for task in form["tasks"]:
                self.assertEqual(set(task),{"id","topic","modality","prompt","stimulus","options"})
                if task["modality"]=="listening_choice":
                    self.assertEqual(task["stimulus"],"")

    def test_assistance_and_failed_delivery_do_not_count(self):
        rows=self.observations("initial")
        rows["a0.bridge.initial.price"]["delivered"]=False
        rows["a0.bridge.initial.order"]["assisted"]=True
        rows["a0.bridge.initial.interaction"]["human_heard"]=False
        result=self.review("initial",rows)
        observed={r["topic"]:r for r in result["tasks"]}
        self.assertEqual(observed["price"]["ratings"]["choice"],"uncertain")
        self.assertFalse(observed["order"]["independent_demonstrated"])
        self.assertFalse(observed["interaction"]["independent_demonstrated"])
        self.assertIsNone(result["level_awarded"])
        self.assertFalse(result["release_evidence"])

    def test_reject_reexposure_incomplete_and_incorrect_choice(self):
        rows=self.observations("initial")
        with self.assertRaisesRegex(ValueError,"previously exposed"):
            self.pilot.review("initial",rows,participant="fixture-01",reviewer="fixture",observed_at="2026-01-01T10:00:00+00:00",previously_exposed=list(rows))
        rows["a0.bridge.initial.price"]["answer"]="invalid"
        with self.assertRaisesRegex(ValueError,"not in public choices"):
            self.review("initial",rows)
        rows=self.observations("initial")
        del rows["a0.bridge.initial.date"]
        with self.assertRaisesRegex(ValueError,"One observation"):
            self.review("initial",rows)

    def test_delayed_pair_and_no_level_award(self):
        initial=self.review("initial",self.observations("initial"))
        delayed=self.review("delayed",self.observations("delayed"))
        with self.assertRaisesRegex(ValueError,"24 hours"):
            self.pilot.paired_report(initial,delayed)
        rows=self.observations("delayed")
        rows["a0.bridge.delayed.order"]["ratings"]["price_understood"]="not_demonstrated"
        delayed=self.review("delayed",rows,"2026-01-03T10:00:00+00:00")
        result=self.pilot.paired_report(initial,delayed)
        self.assertEqual(result["needs_followup"],["order"])
        self.assertIsNone(result["level_awarded"])
        forged=deepcopy(delayed)
        forged["tasks"][4]["independent_demonstrated"]=True
        with self.assertRaisesRegex(ValueError,"ratings mismatch"):
            self.pilot.paired_report(initial,forged)

    def test_pair_rejects_different_participant(self):
        initial=self.review("initial",self.observations("initial"))
        delayed=self.pilot.review("delayed",self.observations("delayed"),
            participant="different-fixture",reviewer="fixture",observed_at="2026-01-03T10:00:00+00:00",previously_exposed=[])
        with self.assertRaisesRegex(ValueError,"same participant"):
            self.pilot.paired_report(initial,delayed)
