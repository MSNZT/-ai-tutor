"""Immediate lexical practice is optional, local, and not delayed evidence."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from a0_pack_practice import A0PackPractice,input_mode,feedback,has_phrase
from guided_lexical_packs import load_all_packs
from guided_lexical_desktop import run_pack,run_a0_pack_practice
from guided_composition_reviews import load_reviews
from learning import PracticeCourse
from lesson_planner import LessonPlan
from reader import CoursePackage


class A0PackPracticeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.practice=A0PackPractice(cls.course)
        cls.packs={p["id"]:p for route in load_all_packs(cls.course,level="A0").values()
                   for p in route.values()}
        cls.cards={p["id"]:cls.practice.cards(p) for p in cls.packs.values()}
        cls.by_sense={c.sense:c for cards in cls.cards.values() for c in cards}

    def test_all_taught_pack_senses_have_distinct_controlled_contexts(self):
        self.assertEqual(len(self.packs),88)
        self.assertEqual(sum(map(len,self.cards.values())),327)
        self.assertEqual(len(self.by_sense),327)
        for pid,pack in self.packs.items():
            cards=self.cards[pid]
            self.assertEqual({c.sense for c in cards},{i["target"] for i in pack["items"]})
            for card in cards:
                with self.subTest(sense=card.sense):
                    self.assertEqual(card.prompt.count("___"),1)
                    self.assertFalse(has_phrase(card.prompt,card.reference))
                    self.assertTrue(has_phrase(card.filled,card.reference))
                    for shown in [pack["context"],pack["question"],*(x["example"] for x in pack["items"])]:
                        self.assertFalse(has_phrase(shown,card.filled))
                    self.assertEqual(feedback(card,card.reference,source="written"),
                                     "Верно: "+(card.reference if card.reference.endswith((".","!","?")) else card.reference+"."))
        self.assertEqual(len(self.practice.overrides),25)
        self.assertTrue(set(self.practice.overrides)<=self.by_sense.keys())

    def test_written_form_and_help_are_not_pronunciation_evidence(self):
        cards=list(self.by_sense.values())
        self.assertEqual(sum(c.written_only for c in cards),12)
        for card in cards:
            self.assertEqual(input_mode(card,("written_response",)),"written")
            self.assertEqual(input_mode(card,("speech_recording","written_response")),
                             "written" if card.written_only else "speech")
            self.assertEqual(input_mode(card,("speech_recording",)),None if card.written_only else "speech")
            self.assertIsNone(input_mode(card,()))
            if card.written_only:
                self.assertIsNone(feedback(card,card.reference,source="speech",reviewed=True))
        card=self.by_sense["sense.en.a0.lexis.01.o03.008"]
        self.assertTrue(feedback(card,"I don't know",source="speech").startswith("Распознано"))
        welcome=self.by_sense["sense.en.a0.lexis.01.o01.013"]
        self.assertIsNone(feedback(welcome,"I don't know",source="speech"))
        self.assertIsNone(feedback(welcome,"Что это значит?",source="written"))
        self.assertIsNone(feedback(welcome,"What is the word?",source="speech"))
        self.assertIn("Не удалось уверенно",feedback(welcome,"hello",source="speech"))
        self.assertIn("может быть уместным",feedback(welcome,"hello",source="written"))
        self.assertTrue(feedback(welcome,welcome.filled,source="speech").startswith("Распознано"))

    def fixture(self,pack,*,replies=(),samples=(),capabilities=("speech_recording","written_response")):
        events=[]
        spoken=[]
        requests=[]
        decisions=[]
        replies=iter(replies)
        samples=iter(samples)
        def capture(step):
            requests.append(step)
            return next(samples)
        host=SimpleNamespace(level="A0",current_task="task.lexical."+pack["id"],
            emit=lambda kind,**payload:events.append((kind,payload)),status=lambda _:None,
            port=SimpleNamespace(ask=lambda *a,**kw:next(replies)))
        runtime=SimpleNamespace(host=host,say=spoken.append,capture=capture)
        manager=SimpleNamespace(store=SimpleNamespace(course=self.course,capabilities=capabilities),
            offer=lambda _:pack,presented=lambda _:True,
            resolve=lambda lesson,result:decisions.append((lesson,result)))
        return runtime,manager,events,spoken,requests,decisions

    def test_optional_round_returns_to_board_without_acknowledgement(self):
        pack=self.packs["a0.lex.meet"]
        cards=self.cards[pack["id"]]
        samples=[{"confirmed":True,"text":c.reference,"transcript_reviewed":False} for c in cards]
        runtime,manager,events,spoken,requests,decisions=self.fixture(pack,samples=samples,
            replies=[("answer","Послушать пример"),("answer","Проверить себя"),("answer","Пропустить")])
        run_pack(runtime,manager,{"id":"meet","title":"Знакомство","goal":"Познакомиться"},closing=True)
        self.assertEqual(decisions,[("meet","skipped")])
        self.assertEqual(requests,[{"kind":"conversation"}]*len(cards))
        tasks=[(i,p) for i,(k,p) in enumerate(events) if k=="task" and p["id"].startswith("task.lexical.practice.")]
        self.assertEqual(len(tasks),len(cards))
        for (i,p),card in zip(tasks,cards):
            self.assertEqual(p["id"],card.task)
            self.assertFalse(has_phrase(p["stimulus"],card.reference))
            self.assertEqual(p["options"],[])
            self.assertTrue(p["oral"])
            self.assertEqual(events[i-1][1]["lines"],[])
            self.assertEqual(events[i+1][0],"feedback")
        self.assertIsNone(runtime.host.current_task)

    def test_core_pack_integrates_the_existing_controlled_round(self):
        pack=self.packs["a0.extra.core_reply_agreement"]
        cards=self.cards[pack["id"]]
        samples=[{"confirmed":True,"text":card.reference,"transcript_reviewed":True}
                 for card in cards]
        runtime,manager,events,spoken,requests,decisions=self.fixture(pack,samples=samples,
            replies=[("answer","Изучить и потренироваться"),("answer","Понятно, продолжим")])
        run_pack(runtime,manager,{"id":"yesno","title":"Да и нет","goal":"Ответить"},closing=True)
        self.assertEqual(requests,[{"kind":"conversation"}]*len(cards))
        self.assertEqual(decisions,[("yesno","acknowledged")])
        tasks=[p for k,p in events if k=="task" and p["id"].startswith("task.lexical.practice.")]
        self.assertEqual([p["id"] for p in tasks],[card.task for card in cards])
        self.assertTrue(all(not has_phrase(p["stimulus"],card.reference)
                            for p,card in zip(tasks,cards)))
        self.assertIsNone(runtime.host.current_task)

    def test_interrupted_round_returns_without_revealing_reference_or_resolving(self):
        pack=self.packs["a0.lex.meet"]
        runtime,manager,events,spoken,requests,decisions=self.fixture(pack,samples=[None])
        run_a0_pack_practice(runtime,manager,pack)
        card=self.cards[pack["id"]][0]
        self.assertFalse(any(k=="feedback" for k,_ in events))
        self.assertFalse(any(has_phrase(line,card.reference) for line in spoken))
        self.assertEqual(decisions,[])
        self.assertEqual(runtime.host.current_task,"task.lexical."+pack["id"])

    def test_written_fallback_hides_key_until_response(self):
        pack=self.packs["a0.lex.meet"]
        cards=self.cards[pack["id"]]
        runtime,manager,events,spoken,requests,decisions=self.fixture(pack,
            capabilities=("written_response",),replies=[("answer",cards[0].reference),("skip","")])
        run_a0_pack_practice(runtime,manager,pack)
        self.assertEqual(requests,[])
        self.assertEqual(decisions,[])
        self.assertEqual(sum(k=="feedback" for k,_ in events),1)
        self.assertTrue(all(not p["oral"] for k,p in events if k=="task"))

    def test_guided_lexical_credit_does_not_follow_changed_grammar_context(self):
        plan=LessonPlan(self.course,"A0","a0.phase.03")
        contract=self.course.guided_skills
        source=contract.bindings[plan.route_id]["colours.06"]
        red="sense.en.a0.lexis.03.o01.005"
        book="sense.en.a0.lexis.03.o01.010"
        self.assertTrue({red,book}<=set(source.variants["a red book"]))
        variant=load_reviews(plan,contract,ROOT)[(plan.route_id,"colours.06")]["binding"]
        self.assertEqual(set().union(*variant.variants.values()),{"skill.a0.objects.colour_before_noun"})
        objects=contract.bindings[plan.route_id]
        self.assertTrue({red,"sense.en.a0.lexis.03.o01.011"}<=set(objects["read_familiar.04"].variants["красную ручку"]))
        self.assertEqual(objects["read_familiar.04"].mode,"written_reception")
        self.assertNotIn("sense.en.a0.lexis.03.o02.005",objects["follow_directions.07"].variants["открыть дверь"])
        exchange=contract.bindings["a0.exchange.v1"]
        repair=exchange["repair_repeat.04"]
        repeat="sense.en.a0.lexis.01.o03.002"
        self.assertIn(repeat,repair.variants["please repeat"])
        self.assertNotIn(repeat,repair.variants["say that again please"])
        self.assertEqual(set(exchange["short_forms.05"].variants["It is a pen."]),{"sense.en.a0.lexis.03.o01.011"})


if __name__=="__main__":
    unittest.main()
