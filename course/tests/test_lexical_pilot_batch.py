"""Bounded multi-chunk control, including provider interruption and saved drafts."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import lexical_autogen as auto


class LexicalPilotBatchTests(unittest.TestCase):
    def run_queue(self,statuses,*,max_calls=20,budget=1.0,stage_error=False):
        plan={"chunks":[{"id":cid,"level":"A1","words":[cid+"x",cid+"y"]} for cid in "abcd"]}
        prices=auto.tariffs()
        invoked=[]
        with tempfile.TemporaryDirectory() as d:
            work=Path(d)
            state={"contract":auto.checkpoint_contract(plan,prices),"plan_digest":auto.digest(plan),"calls":[],"chunks":{}}
            auto.atomic_write(work/"state.json",state)
            def fake(root,work,plan,**kw):
                cid=kw["chunk_id"]; invoked.append(cid)
                status=statuses[cid]
                state=auto.read(work/"state.json")
                if status=="budget": return {}
                state["calls"].append({"chunk":cid,"phase":"review","reserved_usd":.02,
                    "status":"failed_or_unknown" if status=="transport" else "received"})
                state["chunks"][cid]={"status":"failed" if status=="transport" else status}
                auto.atomic_write(work/"state.json",state)
                return {}
            with patch.object(auto,"validate_plan"),patch.object(auto,"generate",side_effect=fake), \
                 patch.object(auto,"assemble",return_value={"partial":True}), \
                 patch.object(auto,"stage_all",side_effect=ValueError("candidate invalid") if stage_error else None,
                              return_value={"release_ready":False}):
                result=auto.run_pilot(ROOT,work,plan,prices,budget=budget,max_calls=max_calls)
                self.assertEqual(auto.read(work/"pilot_report.json"),result)
            return result,invoked

    def test_isolated_content_failure_keeps_later_chunks(self):
        result,invoked=self.run_queue(dict(zip("abcd",["failed","approved","deferred","approved"])))
        self.assertEqual(invoked,list("abcd"))
        self.assertEqual(result["calls_this_run"],4)
        self.assertEqual(result["stop_reason"],"queue_exhausted")
        self.assertIn("stage",result)

    def test_two_content_failures_stop_without_spending_on_remaining_chunks(self):
        result,invoked=self.run_queue(dict(zip("abcd",["failed","failed","approved","approved"])))
        self.assertEqual(invoked,["a","b"])
        self.assertEqual(result["stop_reason"],"consecutive_content_failures")

    def test_transport_stops_immediately(self):
        result,invoked=self.run_queue(dict(zip("abcd",["transport","approved","approved","approved"])))
        self.assertEqual(invoked,["a"])
        self.assertEqual(result["stop_reason"],"provider_failure")

    def test_budget_and_call_caps(self):
        statuses=dict.fromkeys("abcd","approved")
        result,invoked=self.run_queue(statuses,max_calls=1)
        self.assertEqual(invoked,["a"])
        self.assertEqual(result["stop_reason"],"budget_or_call_limit")
        result,invoked=self.run_queue(dict.fromkeys("abcd","budget"))
        self.assertEqual(invoked,["a"])
        self.assertEqual(result["calls_this_run"],0)
        self.assertEqual(result["stop_reason"],"budget_or_call_limit")

    def test_stage_error_keeps_paid_report(self):
        result,invoked=self.run_queue(dict.fromkeys("abcd","approved"),stage_error=True)
        self.assertEqual(result["stage_error"],"candidate invalid")
        self.assertEqual(result["calls_this_run"],4)
        self.assertFalse(result["release_ready"])
