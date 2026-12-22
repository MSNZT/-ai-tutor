"""A2 lexical introduction, library and receptive-first review contracts."""
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from guided_lexical_packs import GuidedLexicalPacks,LibraryLexicalPacks,load_all_packs,load_packs,library_groups
from guided_vocabulary import load_vocabulary
from a1_extension_audit import inventory
from ui_catalog import public_dashboard
from guided_test_fixtures import complete_step_fixture,positive_judge,create_ui_profile
from test_a2_stories import A2_RESPONSES

class A2VocabularyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/"test.sqlite"
        self.session=CourseSession(self.db,ROOT,allow_draft=True)
        self.profile=create_ui_profile(self.session)
        self.course=self.session.practice.course
        self.planner=self.session.guided_planner(self.profile,"A2","a2.phase.01")

    def complete_step(self,step):
        if step["kind"]=="conversation":
            turns=[]
            for cue,text in zip(step["cues"],A2_RESPONSES[step["id"]]):
                turns.extend(({"role":"interlocutor","text":cue},
                              {"role":"learner","text":text,"confirmed":True}))
            self.assertTrue(self.planner.observe_conversation(step["id"],turns=turns,
                            evaluate=positive_judge,transcript_reviewed=True)["accepted"])
        else:
            complete_step_fixture(self,self.planner,step)

    def test_inventory_and_no_duplicate_paths(self):
        a=inventory(self.course,"A2")
        self.assertEqual(a["lexical_bank_senses"],624)
        self.assertEqual(a["authored_introduction_senses"],624)
        self.assertEqual(a["missing_introduction_sense_ids"],[])
        self.assertEqual(a["explicit_explanation_senses"],84)
        self.assertEqual(a["contextual_opening_senses"],142)
        self.assertEqual(a["supplemental_library_senses"],398)
        self.assertEqual(len(load_all_packs(self.course)),4)
        self.assertEqual(inventory(self.course)["authored_introduction_senses"],1024)
        self.assertEqual(sum(len(x) for x in load_all_packs(self.course,level="A2").values()),137)

    def test_context_acknowledgement_explicit_explanation_and_library(self):
        packs=load_all_packs(self.course,level="A2")
        manager=GuidedLexicalPacks(self.planner)
        self.assertEqual(library_groups(self.planner,packs),[])
        self.assertIsNone(manager.offer("a2_future"))
        self.assertEqual(public_dashboard(self.db,ROOT)["vocabulary"],[])
        spoken_targets=set()
        explicit_targets=set()
        while True:
            action=self.planner.next()
            if action["action"]=="guided_route_complete":
                break
            step=action["step"]
            if step["id"]=="a2_future.01":
                pack=manager.offer("a2_future")
                self.assertIsNotNone(pack)
                self.assertFalse(manager.resolve("a2_future","acknowledged"))
                self.assertTrue(manager.presented("a2_future"))
                self.assertEqual(manager.exposures(),[])
                self.assertTrue(manager.resolve("a2_future","acknowledged"))
                self.assertFalse(manager.resolve("a2_future","acknowledged"))
                spoken_targets={i["target"] for i in pack["items"]}
                self.assertEqual({w["id"] for w in public_dashboard(self.db,ROOT)["vocabulary"]},spoken_targets)
                other=GuidedLexicalPacks(self.session.guided_planner("other","A2","a2.phase.01"))
                self.assertEqual(other.exposures(),[])
            if step["id"]=="a2_money.01":
                self.assertTrue(manager.resolve("a2_money","skipped"))
                self.assertIsNone(manager.offer("a2_money"))
            self.complete_step(step)
            if step["id"]=="a2_money.01":
                links=load_vocabulary(self.course,level="A2")[self.planner.plan.route_id][step["id"]]
                explicit_targets={i["target"] for i in links}
                self.assertEqual({w["id"] for w in public_dashboard(self.db,ROOT)["vocabulary"]},
                                 spoken_targets|explicit_targets)
        self.assertTrue(spoken_targets)
        self.assertTrue(explicit_targets)
        self.assertEqual(len(self.planner.completed()),62)
        before=self.planner.completed()
        groups=library_groups(self.session.guided_planner(self.profile,"A2","a2.phase.02"),packs)
        self.assertEqual(len(groups),1)
        _,library,choices=groups[0]
        self.assertIn("a2_money",{p["lesson"] for p in choices})
        self.assertNotIn("a2_future",{p["lesson"] for p in choices})
        bank=next(p for p in choices if p["lesson"]=="extra.bank")
        self.assertFalse(library.resolve(bank["lesson"],"acknowledged"))
        self.assertTrue(library.presented(bank["lesson"]))
        self.assertTrue(library.resolve(bank["lesson"],"acknowledged"))
        after={w["id"] for w in public_dashboard(self.db,ROOT,level="A0")["vocabulary"]}
        self.assertTrue({i["target"] for i in bank["items"]}<=after)
        self.assertEqual(self.planner.completed(),before)
        self.assertEqual(self.session.practice.history(self.profile),[])
        reopened=CourseSession(self.db,ROOT,allow_draft=True)
        reopened.delete_profile(self.profile)
        self.assertEqual(manager.exposures(),[])

    def test_receptive_first_cards_have_no_production_direction(self):
        from ui_vocabulary import schedule
        # The scheduling rule itself does not depend on a real model or FSRS installation.
        class Card:
            def __init__(self,card_id,due):
                self.due=due
        now=datetime(2026,1,1,tzinfo=timezone.utc)
        common={"introduced_at":now.isoformat(),"translation":"значение"}
        words=[dict(common,id="slang",expression="gonna",learning_target="receptive_first"),
               dict(common,id="normal",expression="appointment",learning_target="productive_target"),
               dict(common,id="legacy",expression="hello")]
        result=schedule(words,[],now,(object(),Card,object()))
        self.assertEqual({(r["sense"],r["direction"]) for r in result},
                         {("slang","recognition"),("normal","recognition"),("normal","production"),
                          ("legacy","recognition"),("legacy","production")})
