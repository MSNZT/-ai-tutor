"""B1 sense introduction paths are formative, profile-scoped, and register-aware."""
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from guided_lexical_packs import GuidedLexicalPacks,load_all_packs,load_packs,library_groups
from guided_vocabulary import load_vocabulary
from a1_extension_audit import inventory
from ui_catalog import public_dashboard
from guided_test_fixtures import complete_step_fixture,positive_judge,create_ui_profile
from test_b1_experience import RESPONSES

class B1VocabularyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/"test.sqlite"
        self.session=CourseSession(self.db,ROOT,allow_draft=True)
        self.profile=create_ui_profile(self.session)
        self.course=self.session.practice.course
        self.planner=self.session.guided_planner(self.profile,"B1","b1.phase.01")

    def complete_step(self,step):
        if step["kind"]=="conversation":
            turns=[]
            for cue,text in zip(step["cues"],RESPONSES[step["id"]]):
                turns.extend(({"role":"interlocutor","text":cue},
                              {"role":"learner","text":text,"confirmed":True}))
            self.assertTrue(self.planner.observe_conversation(step["id"],turns=turns,
                            evaluate=positive_judge,transcript_reviewed=True)["accepted"])
        else:
            complete_step_fixture(self,self.planner,step)

    def test_inventory_and_receptive_first_senses(self):
        a=inventory(self.course,"B1")
        self.assertEqual(a["lexical_bank_senses"],441)
        self.assertEqual(a["authored_introduction_senses"],441)
        self.assertEqual(a["missing_introduction_sense_ids"],[])
        self.assertEqual(a["explicit_explanation_senses"],142)
        self.assertEqual(a["contextual_opening_senses"],138)
        self.assertEqual(a["supplemental_library_senses"],161)
        self.assertEqual(sum(len(x) for x in load_all_packs(self.course,level="B1").values()),77)
        self.assertEqual(inventory(self.course)["authored_introduction_senses"],1024)
        self.assertEqual(inventory(self.course,"A2")["authored_introduction_senses"],624)
        explicit={l["target"] for route in load_vocabulary(self.course,level="B1").values()
                  for links in route.values() for l in links}
        receptive=set()
        for target in self.course.targets.values():
            if target["level"]!="B1" or target["kind"]!="lexical_unit":
                continue
            unit=self.course.package.material(target["material_id"])
            receptive.update(s["id"] for s in unit["senses"]
                             if s.get("learning_target")=="receptive_first")
        self.assertEqual(len(receptive),18)
        self.assertLessEqual(receptive,explicit)

    def test_opening_and_library_do_not_award_mastery(self):
        packs=load_all_packs(self.course,level="B1")
        manager=GuidedLexicalPacks(self.planner)
        self.assertEqual(library_groups(self.planner,packs),[])
        self.assertIsNone(manager.offer("b1_study_relationships"))
        self.assertEqual(public_dashboard(self.db,ROOT)["vocabulary"],[])
        pack=manager.offer("b1_perfect_process")
        self.assertIsNotNone(pack)
        self.assertFalse(manager.resolve(pack["lesson"],"acknowledged"))
        self.assertTrue(manager.presented(pack["lesson"]))
        self.assertEqual(manager.exposures(),[])
        self.assertTrue(manager.resolve(pack["lesson"],"acknowledged"))
        self.assertFalse(manager.resolve(pack["lesson"],"acknowledged"))
        introduced={i["target"] for i in pack["items"]}
        self.assertEqual({w["id"] for w in public_dashboard(self.db,ROOT)["vocabulary"]},introduced)
        self.assertEqual(self.planner.completed(),set())
        explained=set()
        while True:
            action=self.planner.next()
            if action["action"]=="guided_route_complete":
                break
            step=action["step"]
            if step["id"]=="b1_perfect_result.01":
                self.assertTrue(manager.resolve("b1_perfect_result","skipped"))
                self.assertIsNone(manager.offer("b1_perfect_result"))
            self.complete_step(step)
            if step["id"] in ("b1_work_words.01","b1_study_relationships.01"):
                links=load_vocabulary(self.course,level="B1")[self.planner.plan.route_id][step["id"]]
                explained.update(i["target"] for i in links)
        self.assertEqual(len(explained),16)
        self.assertEqual(len(self.planner.completed()),56)
        before=self.planner.completed()
        groups=library_groups(self.session.guided_planner(self.profile,"B1","b1.phase.02"),packs)
        self.assertEqual(len(groups),1)
        _,library,choices=groups[0]
        self.assertIn("b1_perfect_result",{p["lesson"] for p in choices})
        self.assertNotIn("b1_perfect_process",{p["lesson"] for p in choices})
        friendship=next(p for p in choices if p["lesson"]=="extra.friendship_repair")
        self.assertFalse(library.resolve(friendship["lesson"],"acknowledged"))
        self.assertTrue(library.presented(friendship["lesson"]))
        self.assertTrue(library.resolve(friendship["lesson"],"acknowledged"))
        dashboard=public_dashboard(self.db,ROOT,level="A0")
        expected=introduced|explained|{i["target"] for i in friendship["items"]}
        self.assertEqual({w["id"] for w in dashboard["vocabulary"]},expected)
        self.assertEqual(dashboard["mastery_status"],"not_validated")
        self.assertEqual(self.planner.completed(),before)
        self.assertEqual(self.session.practice.history(self.profile),[])
        reopened=CourseSession(self.db,ROOT,allow_draft=True)
        reopened.delete_profile(self.profile)
        self.assertEqual(manager.exposures(),[])

    def test_receptive_first_review_is_recognition_only(self):
        from ui_vocabulary import schedule
        class Card:
            def __init__(self,card_id,due):
                self.due=due
        now=datetime(2026,1,1,tzinfo=timezone.utc)
        common={"introduced_at":now.isoformat(),"translation":"значение"}
        words=[dict(common,id="slang",expression="coulda",learning_target="receptive_first"),
               dict(common,id="normal",expression="qualification",learning_target="productive_target")]
        result=schedule(words,[],now,(object(),Card,object()))
        self.assertEqual({(r["sense"],r["direction"]) for r in result},
                         {("slang","recognition"),("normal","recognition"),("normal","production")})
