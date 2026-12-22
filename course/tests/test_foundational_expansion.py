"""EC-51: foundational lexical packs and grammar focus, not mastery."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from lexical_completion import report, placement
from guided_lexical_packs import load_all_packs
from guided_lexical_desktop import run_pack, repeat_a0
from learning import PracticeCourse
from reader import CoursePackage


class FoundationalExpansionTests(unittest.TestCase):
    def test_inventory_and_grammar_focus_are_separate(self):
        r=report(ROOT)
        self.assertEqual(r["levels"]["A0"]["cumulative_headwords"],300)
        self.assertEqual(r["levels"]["A1"]["cumulative_headwords"],1200)
        self.assertEqual(r["levels"]["B2"]["cumulative_headwords"],2027)
        self.assertEqual(r["levels"]["B2"]["cumulative_productive_headwords"],2015)
        self.assertEqual(r["levels"]["C1"]["cumulative_headwords"],2122)
        self.assertFalse(r["b2_numeric_gate_met"])
        self.assertFalse(r["release_ready"])
        links=r["grammar_focus"]["links"]
        self.assertEqual(links["be"]["level"],"A0")
        self.assertEqual(links["the"]["level"],"A1")
        for word,level,outcome in (
            ("very","A1","en.a1.grammar.05.o04"),
            ("will","A2","en.a2.grammar.02.o01"),
            ("for","A2","en.a2.grammar.01.o04"),
            ("must","A2","en.a2.grammar.03.o01"),
            ("should","A2","en.a2.grammar.03.o02"),
        ):
            self.assertEqual(links[word]["level"],level)
            self.assertEqual(links[word]["outcome_id"],outcome)
        self.assertIn("длительность",links["for"]["scope_ru"])
        for word in ("of","with","or","when"):
            self.assertNotIn(word,links)
        self.assertEqual(placement({"headword":"the"},{}, "A0",links),
                         "missing_exact_headword")
        self.assertEqual(placement({"headword":"the"},{}, "A1",links),
                         "explicit_grammar_focus_review_sense")

    def test_a0_replays_meanings_without_provider_or_mastery(self):
        items=[{"expression":"writer","meaning_ru":"писатель","example":"I am a writer."},
               {"expression":"actor","meaning_ru":"актёр","example":"He is an actor."}]
        pack={"id":"test","title":"Профессии","scene":"Послушай.",
              "context":"I am a writer. He is an actor.",
              "question":"I am a writer.","items":items}
        manager=Mock()
        manager.store=SimpleNamespace(course=SimpleNamespace(package=SimpleNamespace(root=ROOT)),capabilities=())
        manager.offer.return_value=pack
        manager.presented.return_value=True
        events=[]
        spoken=[]
        replies=iter([("answer","Послушать пример"),("replay",""),
                      ("answer","Повторить за репетитором"),("answer","Пропустить")])
        host=SimpleNamespace(level="A0",current_task=None,status=lambda _:None,
            emit=lambda event,**payload:events.append((event,payload)),
            port=SimpleNamespace(ask=lambda *a,**kw:next(replies)))
        runtime=SimpleNamespace(host=host,say=spoken.append)
        with patch("guided_lexical_desktop.repeat_a0") as repeat, \
                patch("guided_lexical_desktop.try_speech") as speech:
            run_pack(runtime,manager,{"id":"test","title":"Урок","goal":"Цель"})
            repeat.assert_called_once_with(runtime,items[0])
            speech.assert_not_called()
        self.assertEqual(spoken.count("writer — писатель."),2)
        self.assertEqual(spoken.count(pack["context"]),2)
        manager.presented.assert_called_once_with("test")
        manager.resolve.assert_called_once_with("test","skipped")
        self.assertIsNone(host.current_task)

    def test_discarded_echo_does_not_confirm_or_score(self):
        host=SimpleNamespace(current_task="task.test",status=Mock(),emit=Mock(),
            port=SimpleNamespace(ask=Mock(return_value=("discard",""))))
        runtime=SimpleNamespace(host=host,say=Mock(),capture=Mock(return_value={
            "confirmed":True,"text":"I am a writer.","transcript_reviewed":False}))
        repeat_a0(runtime,{"example":"I am a writer."})
        host.port.ask.assert_called_once()
        self.assertFalse(any(call.args[0]=="notice" for call in host.emit.call_args_list))
        runtime.say.assert_any_call("I am a writer.")

    def test_a0_manual_batch_links_introduction_practice_and_delayed_contexts(self):
        course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        packs=[pack for route in load_all_packs(course,level="A0").values() for pack in route.values()
               if pack["id"].startswith("a0.extra.batch_a_zero_foundation_")]
        self.assertEqual(len(packs),21)
        self.assertTrue(all(pack.get("speaking_prompt_ru") for pack in packs))
        targets={item["target"]:item for pack in packs for item in pack["items"]}
        self.assertEqual(len(targets),84)
        self.assertEqual(len({item["expression"] for item in targets.values()}),84)
        for sid in targets:
            tasks=course.targets[sid]["tasks"]
            self.assertEqual({task["phase"] for task in tasks},{"recognition","production"})
            review=course.review_tasks[sid]
            self.assertEqual(review["phase"],"production")
            self.assertNotIn(review["prompt"],[task["prompt"] for task in tasks])

    def test_a0_speaking_prompt_hides_models_and_uses_no_provider(self):
        pack={"id":"test","title":"Профессии","scene":"Послушай.",
              "context":"I'm a writer.","question":"I'm a writer.",
              "speaking_prompt_ru":"Представь, что пишешь книги. Назови свою профессию.",
              "items":[{"expression":"writer","meaning_ru":"писатель","example":"I'm a writer."}]}
        manager=Mock()
        manager.store=SimpleNamespace(course=SimpleNamespace(package=SimpleNamespace(root=ROOT)),capabilities=())
        manager.offer.return_value=pack
        manager.presented.return_value=True
        replies=iter([("answer","Послушать пример"),("answer","Ответить самому"),
                      ("confirm","I'm a writer."),("answer","Понятно, продолжим")])
        host=SimpleNamespace(level="A0",current_task=None,status=Mock(),emit=Mock(),
                             port=SimpleNamespace(ask=lambda *a,**kw:next(replies)))
        runtime=SimpleNamespace(host=host,say=Mock(),capture=Mock(return_value={
            "confirmed":True,"text":"I'm a writer.","transcript_reviewed":False}))
        with patch("guided_lexical_desktop.try_speech") as paid:
            run_pack(runtime,manager,{"id":"test","title":"Урок","goal":"Цель"})
            paid.assert_not_called()
        runtime.capture.assert_called_once()
        oral=next(call.kwargs for call in host.emit.call_args_list if call.kwargs.get("oral"))
        self.assertEqual(oral["stimulus"],pack["speaking_prompt_ru"])
        self.assertEqual(oral["options"],[])
        manager.resolve.assert_called_once_with("test","acknowledged")

    def test_a1_daily_words_are_available_across_all_four_phases(self):
        course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        packs=[pack for route in load_all_packs(course,level="A1").values() for pack in route.values()
               if pack["id"].startswith("a1.extra.batch_a_one_daily_")]
        self.assertEqual(len(packs),52)
        self.assertEqual({pack["phase"] for pack in packs},
                         {f"a1.phase.{i:02}" for i in range(1,5)})
        items={item["target"]:item for pack in packs for item in pack["items"]}
        self.assertEqual(len(items),208)
        self.assertEqual(len({item["expression"] for item in items.values()}),208)
        receptive=[]
        for sid,item in items.items():
            phases={task["phase"] for task in course.targets[sid]["tasks"]}
            self.assertIn("recognition",phases)
            review=course.review_tasks[sid]
            if "production" in phases:
                self.assertEqual(review["phase"],"production")
            else:
                self.assertEqual(review["phase"],"recognition")
                receptive.append(item["expression"])
        self.assertEqual(receptive,["um"])

    def test_a1_core_batch_covers_215_more_productive_targets(self):
        course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        packs=[pack for route in load_all_packs(course,level="A1").values() for pack in route.values()
               if pack["id"].startswith("a1.extra.batch_a_one_core_")]
        self.assertEqual(len(packs),55)
        self.assertEqual({pack["phase"] for pack in packs},
                         {f"a1.phase.{i:02}" for i in range(1,5)})
        self.assertEqual(len({item["expression"] for pack in packs for item in pack["items"]}),215)
        for pack in packs:
            for item in pack["items"]:
                sid=item["target"]
                self.assertEqual({task["phase"] for task in course.targets[sid]["tasks"]},
                                 {"recognition","production"})
                self.assertEqual(course.review_tasks[sid]["phase"],"production")

    def test_a2_experience_batch_includes_a_receptive_conversation_pack(self):
        course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        packs=[pack for route in load_all_packs(course,level="A2").values() for pack in route.values()
               if pack["id"].startswith("a2.extra.batch_a_two_experience_")]
        self.assertEqual(len(packs),30)
        self.assertEqual({pack["phase"] for pack in packs},
                         {f"a2.phase.{i:02}" for i in range(1,5)})
        items={item["target"]:item for pack in packs for item in pack["items"]}
        self.assertEqual(len(items),120)
        self.assertEqual(len({item["expression"] for item in items.values()}),120)
        receptive=set()
        for sid,item in items.items():
            phases={task["phase"] for task in course.targets[sid]["tasks"]}
            self.assertIn("recognition",phases)
            if "production" not in phases:
                receptive.add(item["expression"])
            self.assertEqual(course.review_tasks[sid]["phase"],
                             "production" if "production" in phases else "recognition")
        self.assertEqual(receptive,{"huh","nope","uh","yep"})
