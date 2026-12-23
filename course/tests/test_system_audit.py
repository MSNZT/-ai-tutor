import json
import sys
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from system_audit import audit

class SystemAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report=audit(ROOT)

    def test_all_outcomes_and_independent_pairs_are_in_inventory(self):
        r=self.report
        summary=r["summary"]
        self.assertEqual(summary["outcomes"],371)
        self.assertEqual(summary["materials"],406)
        self.assertEqual(summary["phases"],24)
        self.assertEqual(summary["diagnostic_pairs"],371)
        self.assertEqual(len({o["outcome_id"] for o in r["outcomes"]}),371)
        self.assertEqual(len({d["task_id"] for o in r["outcomes"] for d in o["diagnostics"].values()}),742)
        self.assertEqual(summary["practice_tasks"],7559)
        self.assertEqual(summary["lexical_review_tasks"],3159)
        lexical=summary["lexical_completion"]
        self.assertEqual(lexical["levels"]["B2"]["target"],4000)
        self.assertEqual(lexical["levels"]["C1"]["target"],5000)
        for level,row in lexical["levels"].items():
            self.assertEqual(summary["blockers"][level.lower()+"_lexical_headword_gap"],row["gap"])
        self.assertEqual(summary["blockers"]["b2_productive_headword_gap"],lexical["b2_productive_gap"])
        self.assertEqual(summary["audio_jobs"],206)
        self.assertEqual(summary["a0_reserve_tasks"],106)
        self.assertEqual(summary["a0_reserve_recordings"],18)
        self.assertEqual(summary["reviewed_audio_available"],0)
        self.assertEqual(sum(l["routable_pairs"] for l in summary["levels"].values()),263)

    def test_missing_routes_and_observation_alignment_are_not_release_ready(self):
        s=self.report["summary"]
        self.assertFalse(s["release_ready"])
        self.assertEqual(s["guided_steps"],1751)
        self.assertEqual(s["blockers"]["missing_guided_phases"],0)
        self.assertEqual(s["blockers"]["unmapped_guided_outcomes"],0)
        self.assertEqual(s["blockers"]["unbound_guided_steps"],0)
        self.assertEqual(sum(row["step_alignment"]=="lexical_exposure" for row in self.report["guided_steps"]),50)
        self.assertEqual(s["guided_skills"],599)
        self.assertEqual(s["guided_bank_review_tasks"],34)
        self.assertEqual(sum(row["skill_alignment"] is not None for row in self.report["guided_steps"]),1449)
        components=[row["conversation_components"] for row in self.report["guided_steps"] if row["explicit_case"]]
        self.assertEqual(sorted(len(group) for group in components),sorted([1,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,2,3,3,3,3,3,3,4,4,4,4,5,5,5,5]+[2,2,2,2,3,3,2,3,3,2,2,2,2,4]+[3,3,3,2,2,2,2,2,3,3,5,3,3,3,2]+[3]*26+[4]*12+[3]*2+[6,2]+[4]*10+[3]*7+[6]+[4,3,3,3,3,3,3,3,3,3,3,3,3,3,2,2,3,3,3,2,4,3,6]+[4,3,3,3,3,3,3,3,3,3,4,3,3,6]+[4]*16+[4,3,3,3,3,3,3,3,3,3,3,3,3,3,4,4,4]+[3]*21+[3]*11+[4]+[4]*15+[3]*2+[4]*17+[3]*2+[3]*21+[3]*5+[4]*3+[3,3,2,2]))
        self.assertEqual(s["blockers"]["unbound_conversation_components"],0)
        self.assertEqual(s["blockers"]["unpassed_gates"],66)
        self.assertEqual(s["blockers"]["blocked_diagnostic_pairs"],108)
        self.assertTrue(all(not s["acoustic_evidence"] for s in self.report["guided_steps"]))
        print("INTEGRATED_AUDIT_SUMMARY="+json.dumps(s,ensure_ascii=False,sort_keys=True))

    def test_no_private_answer_or_audio_script_in_report(self):
        def visit(value):
            if isinstance(value,dict):
                self.assertFalse(set(value)&{"reference_answers","correct_index","segments","criterion",
                                             "response_text","wav","variants","prompt","proper_name",
                                             "fact","retry_ru","cue_parts"})
                for child in value.values():
                    visit(child)
            elif isinstance(value,list):
                for child in value:
                    visit(child)
        visit(self.report)

    def test_direct_alignment_is_not_lesson_scope_or_mastery(self):
        rows={o["outcome_id"]:o for o in self.report["outcomes"]}
        missing=rows["en.a0.phonology.03.o02"]
        self.assertTrue(missing["guided_lessons"])
        self.assertFalse(missing["guided_direct_application"])
        self.assertTrue(missing["guided_direct_exposure"])
        self.assertEqual(self.report["summary"]["levels"]["A0"]["direct_guided"],57)
        self.assertEqual(self.report["summary"]["blockers"]["mapped_without_direct_step"],0)
        self.assertTrue(all(not step["acoustic_evidence"] for step in self.report["guided_steps"]))
        greet=rows["en.a0.lexis.01.o01"]
        self.assertTrue(greet["guided_direct_exposure"])
        self.assertTrue(greet["guided_direct_application"])
        self.assertEqual(self.report["summary"]["blockers"]["mapped_without_direct_application"],23)
        self.assertEqual(self.report["summary"]["levels"]["A0"]["direct_application"],53)
        coverage=self.report["summary"]["direct_application_gaps"]
        rehearsal={
            "en.a0.phonology.03.o02",
            "en.a0.phonology.01.o01",
            "en.a0.phonology.02.o02",
            "en.a0.phonology.03.o01",
            "en.a1.phonology.01.o01",
            "en.a1.phonology.02.o02",
            "en.a2.phonology.01.o02",
            "en.a2.phonology.02.o02",
            "en.b1.phonology.02.o01",
            "en.b1.phonology.02.o02",
            "en.b2.phonology.01.o02",
            "en.c1.phonology.01.o01",
        }
        preparation={
            "en.b2.listening.01.o01",
            "en.b2.phonology.01.o01",
            "en.b2.phonology.02.o01",
            "en.b2.phonology.02.o02",
            "en.c1.listening.01.o02",
            "en.c1.listening.01.o03",
            "en.c1.listening.02.o02",
            "en.c1.phonology.01.o02",
            "en.c1.listening.01.o01",
            "en.c1.phonology.02.o01",
            "en.c1.phonology.02.o02",
        }
        self.assertEqual(set(coverage["phonetic_rehearsal_only"]),rehearsal)
        self.assertEqual(set(coverage["other_without_application"]),preparation)
        self.assertEqual(len(rehearsal|preparation),23)
        self.assertTrue(all(rows[oid]["guided_direct_exposure"] and
                            not rows[oid]["guided_direct_application"] for oid in rehearsal))

    def test_synthesis_preflight_only_opens_formative_recipes(self):
        r=audit(ROOT,plan_synthesis=True)
        s=r["summary"]
        self.assertEqual(s["synthesis_recipes_available"],6)
        self.assertEqual(s["reviewed_audio_available"],0)
        self.assertEqual(s["blockers"]["blocked_diagnostic_pairs"],108)
        self.assertLess(s["blockers"]["blocked_practice_tasks"],self.report["summary"]["blockers"]["blocked_practice_tasks"])
        self.assertFalse(s["release_ready"])


    def test_a1_additional_paths_are_not_independent_mastery(self):
        s=self.report["summary"]
        a=s["a1_formative_extensions"]
        self.assertEqual(a["lexical_bank_senses"],1024)
        self.assertEqual(a["authored_introduction_senses"],1024)
        self.assertEqual(a["explicit_explanation_senses"],30)
        self.assertEqual(a["contextual_opening_senses"],206)
        self.assertEqual(a["supplemental_library_senses"],788)
        self.assertEqual(a["opening_packs"],48)
        self.assertEqual(a["library_extra_packs"],200)
        self.assertEqual(a["transfer_phases"],4)
        self.assertEqual(a["unseen_listening_tasks"],8)
        self.assertEqual(a["extended_listening_tasks"],3)
        self.assertEqual(a["independent_oral_practice_tasks"],7)
        self.assertEqual(a["adaptive_oral_practice_tasks"],7)
        self.assertEqual(a["supplemental_listening_tasks"],8)
        self.assertEqual(a["supplemental_listening_words"],363)
        self.assertEqual(a["supplemental_listening_criteria"],22)
        self.assertEqual(a["adaptive_oral_practice_criteria"],28)
        self.assertEqual(a["independent_oral_practice_turns"],20)
        self.assertEqual(a["independent_writing_practice_tasks"],7)
        self.assertEqual(a["extended_reading_tasks"],8)
        self.assertEqual(a["open_conversation_topics"],8)
        self.assertEqual(s["blockers"]["a1_missing_lexical_introductions"],0)
        self.assertFalse(a["independent_mastery_established"])
        self.assertFalse(a["audio_quality_established"])


    def test_a2_transfer_inventory_separate_from_release(self):
        a=self.report["summary"]["a2_formative_extensions"]
        self.assertEqual(a["lexical_bank_senses"],624)
        self.assertEqual(a["authored_introduction_senses"],624)
        self.assertEqual(a["explicit_explanation_senses"],84)
        self.assertEqual(a["contextual_opening_senses"],142)
        self.assertEqual(a["supplemental_library_senses"],398)
        self.assertEqual(a["opening_packs"],36)
        self.assertEqual(a["library_extra_packs"],101)
        self.assertEqual(self.report["summary"]["blockers"]["a2_missing_lexical_introductions"],0)
        self.assertEqual(a["transfer_phases"],4)
        self.assertEqual(a["unseen_listening_tasks"],10)
        self.assertEqual(a["extended_listening_tasks"],3)
        self.assertEqual(a["independent_oral_practice_tasks"],6)
        self.assertEqual(a["adaptive_oral_practice_tasks"],6)
        self.assertEqual(a["supplemental_listening_tasks"],8)
        self.assertEqual(a["supplemental_listening_words"],719)
        self.assertEqual(a["supplemental_listening_criteria"],28)
        self.assertEqual(a["adaptive_oral_practice_criteria"],24)
        self.assertEqual(a["independent_oral_practice_turns"],18)
        self.assertEqual(a["independent_writing_practice_tasks"],8)
        self.assertEqual(a["extended_reading_tasks"],6)
        self.assertEqual(a["open_conversation_topics"],8)
        self.assertFalse(a["independent_mastery_established"])
        self.assertFalse(a["audio_quality_established"])

    def test_b1_complete_guided_inventory(self):
        s=self.report["summary"]
        self.assertEqual(s["levels"]["B1"]["mapped_guided"],61)
        self.assertEqual(s["levels"]["B1"]["direct_application"],59)
        b=s["b1_formative_extensions"]
        self.assertEqual(b["transfer_phases"],4)
        self.assertEqual(b["unseen_listening_tasks"],8)
        self.assertEqual(b["extended_listening_tasks"],4)
        self.assertEqual(b["independent_oral_practice_tasks"],5)
        self.assertEqual(b["adaptive_oral_practice_tasks"],5)
        self.assertEqual(b["supplemental_listening_tasks"],8)
        self.assertEqual(b["supplemental_listening_words"],1173)
        self.assertEqual(b["supplemental_listening_criteria"],27)
        self.assertEqual(b["adaptive_oral_practice_criteria"],20)
        self.assertEqual(b["independent_oral_practice_turns"],16)
        self.assertEqual(b["independent_writing_practice_tasks"],11)
        self.assertEqual(b["extended_reading_tasks"],6)
        self.assertEqual(b["open_conversation_topics"],16)
        self.assertEqual(b["dual_source_listening_tasks"],2)
        self.assertEqual(b["lexical_bank_senses"],441)
        self.assertEqual(b["authored_introduction_senses"],441)
        self.assertEqual(b["explicit_explanation_senses"],142)
        self.assertEqual(b["contextual_opening_senses"],138)
        self.assertEqual(b["supplemental_library_senses"],161)
        self.assertEqual(b["opening_packs"],36)
        self.assertEqual(b["library_extra_packs"],41)
        self.assertEqual(b["missing_introduction_sense_ids"],[])
        self.assertEqual(s["blockers"]["b1_missing_lexical_introductions"],0)
        self.assertFalse(b["independent_mastery_established"])
        self.assertFalse(b["audio_quality_established"])

    def test_b2_complete_authored_routes_and_open_audio_gates(self):
        s=self.report["summary"]
        b=s["b2_formative_extensions"]
        self.assertEqual(s["levels"]["B2"]["mapped_guided"],62)
        self.assertEqual(s["levels"]["B2"]["direct_application"],57)
        self.assertEqual(b["open_conversation_topics"],16)
        self.assertEqual(b["transfer_phases"],4)
        self.assertEqual(b["transfer_listening_tasks"],5)
        self.assertEqual(b["extended_listening_tasks"],4)
        self.assertEqual(b["independent_oral_practice_tasks"],6)
        self.assertEqual(b["adaptive_oral_practice_tasks"],6)
        self.assertEqual(b["supplemental_listening_tasks"],8)
        self.assertEqual(b["supplemental_listening_words"],1641)
        self.assertEqual(b["supplemental_listening_criteria"],32)
        self.assertEqual(b["adaptive_oral_practice_criteria"],30)
        self.assertEqual(b["independent_oral_practice_turns"],24)
        self.assertEqual(b["extended_reading_tasks"],8)
        self.assertEqual(b["transfer_writing_tasks"],15)
        self.assertEqual(b["lexical_bank_senses"],364)
        self.assertEqual(b["authored_introduction_senses"],364)
        self.assertEqual(b["contextual_opening_senses"],183)
        self.assertEqual(b["supplemental_library_senses"],181)
        self.assertEqual(b["opening_packs"],43)
        self.assertEqual(b["library_extra_packs"],46)
        self.assertEqual(b["dual_source_listening_tasks"],1)
        self.assertEqual(s["blockers"]["b2_missing_lexical_introductions"],0)
        self.assertEqual(b["mapped_listening_without_direct_audio_application"],1)
        self.assertFalse(s["release_ready"])

    def test_c1_authored_inventory_does_not_award_mastery(self):
        s=self.report["summary"]
        self.assertEqual(s["levels"]["C1"]["mapped_guided"],63)
        self.assertEqual(s["levels"]["C1"]["direct_application"],55)
        c=s["c1_formative_extensions"]
        self.assertEqual(c["lexical_bank_senses"],228)
        self.assertEqual(c["authored_introduction_senses"],228)
        self.assertEqual(c["contextual_opening_senses"],154)
        self.assertEqual(c["supplemental_library_senses"],74)
        self.assertEqual(c["opening_packs"],37)
        self.assertEqual(c["library_extra_packs"],19)
        self.assertEqual(c["missing_introduction_sense_ids"],[])
        self.assertEqual(s["blockers"]["c1_missing_lexical_introductions"],0)
        self.assertFalse(c["independent_mastery_established"])
        self.assertEqual(c["open_conversation_topics"],16)
        self.assertEqual(c["transfer_phases"],4)
        self.assertEqual(c["transfer_listening_tasks"],2)
        self.assertEqual(c["transfer_writing_tasks"],15)
        self.assertEqual(c["mapped_listening_without_direct_audio_application"],4)
        self.assertFalse(s["release_ready"])
