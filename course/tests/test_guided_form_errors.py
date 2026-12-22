"""Быстрые проверки учебной памяти без моделей, API и полной БД курса."""
import json
import sqlite3
import sys
import unittest
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from guided_form_errors import SCHEMA,classify,record_in,record_success_in,public,categories,feedback
from guided_composition import validate_composition
from guided_composition_reviews import load_reviews


class FormMemoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base=json.loads((ROOT/"authoring/lessons/a0_foundation.json").read_bytes())
        cls.steps={step["id"]:(lesson,step) for lesson in base["lessons"] for step in lesson["steps"]}
        cls.route=base["route_id"]
        # Real authoring steps, lightweight bindings: test the same composition
        # validator as runtime without constructing the full A0–C1 package.
        Binding=namedtuple("Binding","mode evidence variants fingerprint")
        def bind(steps):
            return {sid:Binding("spoken_production","application",
                                {step["accept"][0]:("skill."+sid,)},"binding."+sid)
                    for sid,(_,step) in steps.items() if step.get("composition")}
        bindings=bind(cls.steps)
        personal=json.loads((ROOT/"authoring/lessons/a0_personal.json").read_bytes())
        cls.personal_steps={step["id"]:(lesson,step) for lesson in personal["lessons"] for step in lesson["steps"]}
        cls.personal_route=personal["route_id"]
        objects=json.loads((ROOT/"authoring/lessons/a0_objects.json").read_bytes())
        cls.object_steps={step["id"]:(lesson,step) for lesson in objects["lessons"] for step in lesson["steps"]}
        cls.object_route=objects["route_id"]
        cls.contract=SimpleNamespace(bindings={cls.route:bindings,cls.personal_route:bind(cls.personal_steps),
                                               cls.object_route:bind(cls.object_steps)})
        cls.contract.skills={skill:SimpleNamespace(kind="construction")
            for route in cls.contract.bindings.values() for binding in route.values()
            for variants in binding.variants.values() for skill in variants}
        cls.plan=SimpleNamespace(route_id=cls.route,steps=cls.steps,prior_models=[],previous=None)
        foundation_models=[step for _,step in cls.steps.values() if step["kind"]=="model"]
        cls.personal_plan=SimpleNamespace(route_id=cls.personal_route,steps=cls.personal_steps,
                                          prior_models=foundation_models,previous=cls.plan)
        cls.object_plan=SimpleNamespace(route_id=cls.object_route,steps=cls.object_steps,
                                        prior_models=foundation_models+[step for _,step in cls.personal_steps.values()
                                                                      if step["kind"]=="model"],
                                        previous=cls.personal_plan)
        cls.bank=load_reviews(cls.object_plan,cls.contract,ROOT)
        cls.owner=cls.steps["people.08"][1]
        cls.binding=bindings["people.08"]
        cls.variant=cls.bank[(cls.route,"people.08")]["step"]

    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory=sqlite3.Row
        self.db.executescript(SCHEMA)

    @staticmethod
    def at(hour):
        return "2026-01-01T%02d:00:00+00:00"%hour

    def error(self,step,text,*,profile="p",channel="speech_reviewed",hour=1):
        return record_in(self.db,profile,self.route,self.owner,self.binding,step,text,channel,self.at(hour))

    def success(self,step,*,profile="p",channel="speech_reviewed",hour=2,assisted=False,reviewed=True):
        record_success_in(self.db,profile,self.route,self.owner,self.binding,step,channel,self.at(hour),
                          assisted=assisted,reviewed=reviewed)

    def state(self,profile="p",channel="speech_reviewed"):
        row=self.db.execute("SELECT * FROM guided_form_errors WHERE profile=? AND channel=?",
                            (profile,channel)).fetchone()
        return public(row) if row else None

    def test_sixteen_authored_variants_use_new_phrases_and_same_skill(self):
        self.assertEqual(len(self.bank),16)
        plans={p.route_id:p for p in (self.plan,self.personal_plan,self.object_plan)}
        for (route,sid),entry in self.bank.items():
            step,binding=entry["step"],entry["binding"]
            source=self.contract.bindings[route][sid]
            owner=plans[route].steps[sid][1]
            self.assertEqual(bool(step.get("strict_form")),bool(owner.get("strict_form")))
            self.assertNotEqual(step["accept"],owner["accept"])
            self.assertEqual(categories(step),categories(owner))
            self.assertEqual(step["cue"],"")
            self.assertEqual(set(binding.variants.values()),set(source.variants.values()))
            self.assertNotEqual(binding.fingerprint,source.fingerprint)
        self.assertEqual(self.variant["accept"],["she likes tea"])

    def test_form_errors_are_narrow_not_guessing_questions_or_unrelated_words(self):
        for sid,text,wanted in (
            ("people.08","She read","third_person_s"),
            ("people.07","We reads","base_verb"),
            ("be.09","They is tired","be_agreement"),
            ("be.09","They tired","missing_be"),
            ("actions.07","I water like","word_order"),
            ("people.08","She read?",None),
            ("people.08","She read или reads",None),
            ("people.08","She read books",None),
            ("people.08","She reads",None),
            ("people.06","She work",None),
        ):
            with self.subTest(step=sid,text=text):
                self.assertEqual(classify(self.steps[sid][1],text),wanted)

    def test_personal_form_errors_preserve_meaning_and_grammatical_alternatives(self):
        for sid,text,wanted in (
            ("be_negative.06","He is tired","missing_not"),
            ("be_negative.06","He not tired","missing_be"),
            ("be_negative.06","He are not tired","be_agreement"),
            ("be_negative.06","He not is tired","word_order"),
            ("be_negative.06","He's not tired",None),
            ("be_negative.06","He isn't here",None),
            ("be_negative.06","Is he tired?",None),
            ("be_negative.07","She is not tired",None),
            ("be_negative.07","She's not tired",None),
            ("be_negative.07","She is tired","missing_not"),
            ("short_answers.06","Are you tired?",None),
            ("short_answers.06","You are tired?","question_order"),
            ("short_answers.06","Is you tired?","be_agreement"),
            ("short_answers.06","You tired?","missing_be"),
            ("short_answers.06","Are you here?",None),
            ("short_answers.06","Как сказать Are you tired?",None),
            ("identity.07","He is doctor","article"),
            ("identity.07","He are a doctor","be_agreement"),
            ("identity.07","He a doctor","missing_be"),
            ("identity.07","He's a doctor",None),
            ("identity.07","He is a teacher",None),
            ("identity.08","I'm a teacher",None),
        ):
            with self.subTest(step=sid,text=text):
                step=self.personal_steps[sid][1]
                self.assertEqual(classify(step,text),wanted)
                if wanted:
                    reply=feedback(wanted,step)
                    self.assertTrue(reply)
                    self.assertNotIn(step["accept"][0],reply.casefold())
        question=self.personal_steps["short_answers.06"][1]
        self.assertIn("вопрос",feedback("question_order",question))
        self.assertIn("форма are",feedback("be_agreement",question))

    def test_negative_review_keeps_requested_short_form_and_transfers_only_after_help(self):
        sid="be_negative.07"
        owner=self.personal_steps[sid][1]
        binding=self.contract.bindings[self.personal_route][sid]
        variant=self.bank[(self.personal_route,sid)]["step"]
        self.assertTrue(variant["strict_form"])
        self.assertFalse(record_in(self.db,"p",self.personal_route,owner,binding,owner,
                                   "She is not tired","speech_reviewed",self.at(1)))
        self.assertTrue(record_in(self.db,"p",self.personal_route,owner,binding,owner,
                                  "She is tired","speech_reviewed",self.at(1)))
        record_success_in(self.db,"p",self.personal_route,owner,binding,owner,
                          "speech_reviewed",self.at(2),assisted=True,reviewed=True)
        self.assertEqual(self.state()["status"],"corrected_with_help")
        record_success_in(self.db,"p",self.personal_route,owner,binding,variant,
                          "speech_reviewed",self.at(3),assisted=False,reviewed=True)
        self.assertEqual(self.state()["status"],"transfer_verified")

    def test_object_forms_detect_only_exact_contrasts(self):
        examples=(
            ("one_object.07","It is a apple","article"),
            ("one_object.07","It's apple","article"),
            ("one_object.07","It an apple","missing_be"),
            ("one_object.07","It are an apple","be_agreement"),
            ("one_object.07","It's an apple",None),
            ("one_object.07","Is it an apple?",None),
            ("one_object.07","It is a pear",None),
            ("colours.06","Red book","article"),
            ("colours.06","A book red","word_order"),
            ("colours.06","A blue book",None),
            ("several_objects.04","Two cup","plural_s"),
            ("pointing.06","This books","demonstrative"),
            ("pointing.06","These book","plural_s"),
            ("pointing.06","This book",None),
            ("whose_objects.09","My pen","possessive"),
            ("whose_objects.09","Your pencil",None),
            ("have_like.05","I have book","article"),
            ("needs_requests.08","I like a book",None),
            ("needs_requests.08","I need book или notebook",None),
        )
        for sid,text,wanted in examples:
            with self.subTest(step=sid,text=text):
                step=self.object_steps[sid][1]
                self.assertEqual(classify(step,text),wanted)
                if wanted:
                    explanation=feedback(wanted,step)
                    self.assertTrue(explanation)
                    self.assertNotIn(step["accept"][0],explanation.casefold())

    def test_plural_requires_multiple_examples_and_prior_noun(self):
        owner=self.object_steps["several_objects.04"][1]
        prior=[]
        for sid,(_,step) in self.object_steps.items():
            if sid==owner["id"]:
                break
            if step["kind"]=="model":
                prior.append(step)
        self.assertEqual(validate_composition(owner,prior),"two cups")
        for missing in ("nearby_objects.03","several_objects.02"):
            with self.assertRaises(ValueError):
                validate_composition(owner,[step for step in prior if step["id"]!=missing])

    def test_article_transfer_does_not_promote_assisted_answer(self):
        sid="one_object.07"
        owner=self.object_steps[sid][1]
        binding=self.contract.bindings[self.object_route][sid]
        variant=self.bank[(self.object_route,sid)]["step"]
        self.assertTrue(record_in(self.db,"p",self.object_route,owner,binding,owner,
                                  "It is a apple","speech_reviewed",self.at(1)))
        for assisted,reviewed,status in (
            (True,True,"needs_review"),
            (False,False,"transfer_provisional"),
            (False,True,"transfer_verified"),
        ):
            record_success_in(self.db,"p",self.object_route,owner,binding,variant,
                              "speech_reviewed",self.at(2),assisted=assisted,reviewed=reviewed)
            self.assertEqual(self.state()["status"],status)
        self.assertFalse(self.state()["independent_mastery"])

    def test_repair_transfer_and_recurrence_have_separate_evidence(self):
        self.assertTrue(self.error(self.owner,"She read"))
        self.success(self.owner,reviewed=False)
        self.assertEqual(self.state()["status"],"needs_review")
        self.success(self.owner,assisted=True)
        self.assertEqual(self.state()["status"],"corrected_with_help")
        self.success(self.variant,assisted=True)
        self.assertEqual(self.state()["status"],"corrected_with_help")
        self.success(self.variant,reviewed=False)
        self.assertEqual(self.state()["status"],"transfer_provisional")
        self.success(self.variant,reviewed=True)
        self.assertEqual(self.state()["status"],"transfer_verified")
        self.assertFalse(self.state()["independent_mastery"])
        self.assertTrue(self.error(self.variant,"She like tea",hour=3))
        self.assertEqual(self.state()["status"],"needs_review")
        self.assertEqual(self.state()["occurrences"],2)
        self.success(self.variant,hour=4)
        self.assertEqual(self.state()["status"],"corrected_same_task")
        self.success(self.owner,hour=5)
        self.assertEqual(self.state()["status"],"transfer_verified")

    def test_profile_channel_and_contract_isolation(self):
        self.assertFalse(self.error(self.owner,"She reads"))
        self.assertTrue(self.error(self.owner,"She read"))
        self.assertTrue(self.error(self.owner,"She read",channel="written_rehearsal"))
        self.assertTrue(self.error(self.owner,"She read",profile="other"))
        self.success(self.variant)
        self.assertEqual(self.state()["status"],"transfer_verified")
        self.assertEqual(self.state(channel="written_rehearsal")["status"],"needs_review")
        self.assertEqual(self.state(profile="other")["status"],"needs_review")
        rows=[dict(r) for r in self.db.execute("SELECT * FROM guided_form_errors")]
        self.assertNotIn("She read",str(rows))
        changed=self.binding._replace(fingerprint="wrong")
        with self.assertRaises(ValueError):
            record_in(self.db,"p",self.route,self.owner,changed,self.owner,"She read","speech_reviewed",self.at(3))
