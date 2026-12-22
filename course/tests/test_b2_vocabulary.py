"""Complete B2 sense paths and profile-scoped lexical exposure (no live model)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from guided_lexical_packs import GuidedLexicalPacks,load_all_packs,load_packs,library_groups
from a1_extension_audit import inventory
from guided_test_fixtures import complete_step_fixture,positive_judge,create_ui_profile
from ui_catalog import public_dashboard

class B2VocabularyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/"test.sqlite"
        self.session=CourseSession(self.db,ROOT,allow_draft=True)
        self.profile=create_ui_profile(self.session)
        self.course=self.session.practice.course
        self.planner=self.session.guided_planner(self.profile,"B2","b2.phase.01")

    def test_inventory_and_receptive_first_senses(self):
        report=inventory(self.course,"B2")
        self.assertEqual(report["lexical_bank_senses"],364)
        self.assertEqual(report["authored_introduction_senses"],364)
        self.assertEqual(report["missing_introduction_sense_ids"],[])
        self.assertEqual(report["contextual_opening_senses"],183)
        self.assertEqual(report["supplemental_library_senses"],181)
        self.assertEqual(report["opening_packs"],43)
        self.assertEqual(report["library_extra_packs"],46)
        self.assertFalse(report["independent_mastery_established"])
        all_packs=load_all_packs(self.course,level="B2")
        targets={i["target"] for route in all_packs.values() for pack in route.values() for i in pack["items"]}
        receptive={t for t in targets if self.course.lesson(t)["senses"][0]["learning_target"]=="receptive_first"}
        self.assertEqual(len(receptive),34)
        for route in all_packs.values():
            for pack in route.values():
                if any(i["target"] in receptive for i in pack["items"]):
                    self.assertRegex(pack["scene"].lower(),r"понима|рецептив")
        self.assertEqual(inventory(self.course,"B1")["authored_introduction_senses"],441)

    def test_opening_persistence_without_progress_or_mastery(self):
        manager=GuidedLexicalPacks(self.planner)
        lesson=self.planner.next()["lesson"]["id"]
        pack=manager.offer(lesson)
        self.assertIsNotNone(pack)
        self.assertEqual(lesson,"b2_discussion_foundations")
        self.assertFalse(manager.resolve(lesson,"acknowledged"))
        self.assertTrue(manager.presented(lesson))
        self.assertEqual(manager.exposures(),[])
        self.assertTrue(manager.resolve(lesson,"acknowledged"))
        self.assertFalse(manager.resolve(lesson,"acknowledged"))
        expected={i["target"] for i in pack["items"]}
        self.assertEqual({w["id"] for w in public_dashboard(self.db,ROOT,level="A0")["vocabulary"]},expected)
        self.assertEqual(self.planner.completed(),set())
        self.assertEqual(self.session.practice.history(self.profile),[])
        snapshot=self.session.snapshot(self.profile)
        self.assertEqual({r["target"] for r in snapshot["guided_lexical_exposure"]},expected)
        self.assertTrue(all(not r["independent_mastery"] for r in snapshot["guided_lexical_exposure"]))
        self.assertEqual(library_groups(self.planner),[])
        other=self.session.guided_planner("other-profile","B2","b2.phase.01")
        self.assertEqual(GuidedLexicalPacks(other).exposures(),[])
        self.assertEqual(public_dashboard(self.db,ROOT,level="B2")["mastery_status"],"not_validated")

    def test_skipped_pack_can_be_reopened_after_phase_completion(self):
        manager=GuidedLexicalPacks(self.planner)
        lesson=self.planner.next()["lesson"]["id"]
        self.assertTrue(manager.resolve(lesson,"skipped"))
        self.assertIsNone(manager.offer(lesson))
        side=json.loads((ROOT/"authoring/lessons/b2_decisions_authoring.json").read_bytes())
        while True:
            action=self.planner.next()
            if action["action"]=="guided_route_complete":
                break
            step=action["step"]
            if step["kind"]=="conversation":
                turns=[]
                for cue,response in zip(step["cues"],side["fixtures"][step["id"]],strict=True):
                    turns.extend(({"role":"interlocutor","text":cue},
                                  {"role":"learner","text":response,"confirmed":True}))
                result=self.planner.observe_conversation(step["id"],turns=turns,evaluate=positive_judge,
                                                         transcript_reviewed=True,queue_reply=True)
                self.assertTrue(result["accepted"],step["id"])
                if step["closing"]:
                    self.planner.acknowledge_reply(step["id"])
            else:
                complete_step_fixture(self,self.planner,step)
        before=self.planner.completed()
        groups=library_groups(self.session.guided_planner(self.profile,"B2","b2.phase.02"))
        self.assertEqual(len(groups),1)
        _,library,choices=groups[0]
        self.assertIn(lesson,{p["lesson"] for p in choices})
        self.assertFalse(library.resolve(lesson,"acknowledged"))
        self.assertTrue(library.presented(lesson))
        self.assertTrue(library.resolve(lesson,"acknowledged"))
        self.assertEqual(self.planner.completed(),before)
        self.assertEqual(self.session.practice.history(self.profile),[])
