"""Contextual lexical packs: actual acknowledgement, not course credit."""
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_session import CourseSession
from guided_lexical_packs import GuidedLexicalPacks,LibraryLexicalPacks,load_packs,load_all_packs,library_groups
from guided_vocabulary import load_vocabulary
from ui_catalog import public_dashboard
from guided_test_fixtures import create_ui_profile

class LexicalPackTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/"test.sqlite"
        self.session=CourseSession(self.db,ROOT,allow_draft=True)
        self.profile=create_ui_profile(self.session)
        self.planner=self.session.guided_planner(self.profile,"A1","a1.phase.01")
        self.packs=load_packs(self.session.practice.course)
        self.manager=GuidedLexicalPacks(self.planner,self.packs)

    def test_inventory_and_no_duplicate_senses(self):
        all_packs=[p for route in self.packs.values() for p in route.values()]
        targets=[i["target"] for p in all_packs for i in p["items"]]
        self.assertEqual(len(all_packs),48)
        self.assertEqual(len(targets),206)
        self.assertEqual(len(set(targets)),206)
        known=load_vocabulary(self.session.practice.course)
        old={i["target"] for route in known.values() for links in route.values() for i in links}
        self.assertFalse(old & set(targets))
        self.assertEqual(len(old | set(targets)),236)
        from lesson_planner import normalize
        for pack in all_packs:
            context=" "+normalize(pack["context"])+" "
            for item in pack["items"]:
                expression=normalize(item.get("past",item["expression"]))
                variants=[expression,expression+"s",expression+"es"]
                if expression.endswith("y"):
                    variants.append(expression[:-1]+"ies")
                self.assertTrue(any(" "+v+" " in context for v in variants),
                                (pack["id"],item["target"]))

    def test_acknowledgement_and_profile_isolation(self):
        lesson="a1_routine"
        pack=self.manager.offer(lesson)
        self.assertIsNotNone(pack)
        self.assertIsNone(self.manager.offer("a1_third_person"))
        self.assertFalse(self.manager.resolve(lesson,"acknowledged"))
        self.assertTrue(self.manager.presented(lesson))
        self.assertEqual(self.manager.exposures(),[])
        self.assertTrue(self.manager.resolve(lesson,"acknowledged"))
        self.assertFalse(self.manager.resolve(lesson,"acknowledged"))
        self.assertIsNone(self.manager.offer(lesson))
        self.assertEqual(self.planner.completed(),set())
        self.assertEqual(self.session.practice.history(self.profile),[])
        exposed={x["target"] for x in self.manager.exposures()}
        self.assertEqual(exposed,{i["target"] for i in pack["items"]})
        dashboard=public_dashboard(self.db,ROOT,level="A1")
        self.assertEqual({w["id"] for w in dashboard["vocabulary"]},exposed)
        self.assertEqual(public_dashboard(self.db,ROOT,level="A0")["vocabulary"],dashboard["vocabulary"])
        reopened=CourseSession(self.db,ROOT,allow_draft=True)
        self.assertEqual(GuidedLexicalPacks(reopened.guided_planner(self.profile,"A1","a1.phase.01")).exposures(),self.manager.exposures())
        other=GuidedLexicalPacks(reopened.guided_planner("other","A1","a1.phase.01"))
        self.assertEqual(other.exposures(),[])
        reopened.delete_profile(self.profile)
        self.assertEqual(self.manager.exposures(),[])

    def test_skip_and_interrupted_presentation(self):
        lesson="a1_routine"
        self.assertTrue(self.manager.presented(lesson))
        self.assertIsNotNone(self.manager.offer(lesson))
        self.assertEqual(self.manager.exposures(),[])
        self.assertTrue(self.manager.resolve(lesson,"skipped"))
        self.assertIsNone(self.manager.offer(lesson))
        self.assertEqual(self.manager.exposures(),[])
        self.assertEqual(self.manager.snapshot()[0]["result"],"skipped")


    def test_optional_spoken_turn_is_not_a_lexical_acknowledgement(self):
        from guided_lexical_desktop import run_pack
        from types import SimpleNamespace
        from unittest.mock import patch
        lesson=self.planner.plan.lessons[0]
        events=[]
        spoken=[]
        requests=[]
        replies=iter([("answer","Послушать пример"),("answer","Ответить вслух"),("answer","Пропустить")])
        def ask(kind,actions,**kw):
            requests.append((kind,actions,kw))
            return next(replies)
        host=SimpleNamespace(emit=lambda event,**payload:events.append((event,payload)),
                             current_task=None,status=lambda _:None,port=SimpleNamespace(ask=ask))
        runtime=SimpleNamespace(host=host,say=spoken.append)
        with patch("guided_lexical_desktop.try_speech") as speak:
            run_pack(runtime,self.manager,lesson)
            speak.assert_called_once()
        self.assertEqual(self.manager.snapshot()[0]["result"],"skipped")
        self.assertEqual(self.manager.exposures(),[])
        self.assertEqual(self.planner.completed(),set())
        self.assertIsNone(host.current_task)
        self.assertTrue(all(not kw for _,_,kw in requests))


    def test_speech_requires_confirmed_reviewed_transcript(self):
        from guided_lexical_desktop import try_speech
        from types import SimpleNamespace
        from unittest.mock import patch
        pack=self.manager.offer("a1_routine")
        calls=[]
        requests=[]
        def ask(kind,actions,**kw):
            requests.append(kind)
            return "confirm","I wake up at eight."
        host=SimpleNamespace(current_task="task.lexical",emit=lambda *a,**kw:None,
            status=lambda _:None,port=SimpleNamespace(ask=ask),measure=lambda _,f:f(),
            provider=SimpleNamespace(evaluate=lambda system,user,schema:calls.append(user) or "That sounds good."))
        def runtime(sample):
            return SimpleNamespace(host=host,say=lambda _:None,capture=lambda _:sample)
        with patch("free_talk_a1.DialogueA1") as dialogue:
            dialogue.return_value.respond.side_effect=lambda text,evaluate:SimpleNamespace(
                notice="",spoken=(evaluate("system",text,{}),))
            try_speech(runtime({"confirmed":False,"text":"At eight."}),pack)
            self.assertEqual(calls,[])
            try_speech(runtime({"confirmed":True,"text":"At eight."}),pack)
            self.assertEqual(requests,["confirm"])
            self.assertEqual(calls,["I wake up at eight."])
            try_speech(runtime({"confirmed":True,"transcript_reviewed":True,"text":"At seven."}),pack)
            self.assertEqual(requests,["confirm"])
            self.assertEqual(calls,["I wake up at eight.","At seven."])
        self.assertEqual(self.manager.exposures(),[])
        self.assertEqual(self.planner.completed(),set())


    def test_supplement_covers_exact_remaining_compiled_senses(self):
        course=self.session.practice.course
        extra=load_packs(course,supplement=True)
        all_packs=load_all_packs(course)
        explained={i["target"] for route in load_vocabulary(course).values()
                   for links in route.values() for i in links}
        core={i["target"] for route in self.packs.values()
              for pack in route.values() for i in pack["items"]}
        supplemental={i["target"] for route in extra.values()
                      for pack in route.values() for i in pack["items"]}
        expected={tid for tid,t in course.targets.items()
                  if t["level"]=="A1" and t["kind"]=="lexical_unit" and t["sense_id"]==tid}
        self.assertEqual(len(expected),1024)
        self.assertEqual(len(supplemental),788)
        self.assertFalse(supplemental & (explained | core))
        self.assertEqual(explained | core | supplemental,expected)
        self.assertEqual(sum(len(route) for route in all_packs.values()),248)

    def test_library_locked_until_phase_is_complete(self):
        packs=load_all_packs(self.session.practice.course)
        library=LibraryLexicalPacks(self.planner,packs)
        self.assertEqual(library.choices(),[])
        self.assertEqual(library_groups(self.planner,packs),[])
        self.assertFalse(library.presented("extra.house"))
        self.assertFalse(library.resolve("extra.house","acknowledged"))
        self.assertEqual(library.exposures(),[])
