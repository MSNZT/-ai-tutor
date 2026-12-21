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

from guided_form_errors import SCHEMA,classify,record_in,record_success_in,public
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
        bindings={sid:Binding("spoken_production","application",
                              {step["accept"][0]:("skill."+sid,)},"binding."+sid)
                  for sid,(_,step) in cls.steps.items() if step.get("composition")}
        cls.contract=SimpleNamespace(bindings={cls.route:bindings})
        cls.plan=SimpleNamespace(route_id=cls.route,steps=cls.steps,prior_models=[],previous=None)
        cls.bank=load_reviews(cls.plan,cls.contract,ROOT)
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

    def test_four_authored_variants_use_new_phrases_and_same_skill(self):
        self.assertEqual(len(self.bank),4)
        for (_,sid),entry in self.bank.items():
            step,binding=entry["step"],entry["binding"]
            source=self.contract.bindings[self.route][sid]
            self.assertNotEqual(step["accept"],self.steps[sid][1]["accept"])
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
