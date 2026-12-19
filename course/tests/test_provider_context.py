"""Model-free provider context checks, including active clarification invariants."""
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from guided_tutor import SYSTEM,SCHEMA,SUPPORT_SYSTEM,SUPPORT_SCHEMA
from desktop_lesson import tutor_voice_style
from provider_context import ContextBudgetExceeded,estimate_structured,pack_structured

class ProviderContextTests(unittest.TestCase):
    def payload(self):
        return {"level":"A0","lesson":"Первые приветствия","goal":"Поздороваться",
                "kind":"respond","instruction":"Ответь на приветствие.","cue":"Hello!",
                "examples":["hello","hi"],"hint":"Приветствие.",
                "alternative_may_complete":False,"exact_form_required":False,
                "learner":"Секунду, я забыл, как поздороваться.",
                "recent_dialogue":[{"role":"learner" if i%2==0 else "tutor",
                                    "text":str(i)+" русская реплика "*30} for i in range(8)],
                "recent_completed":[{"id":"greetings.01","kind":"model"}],
                "prior_learning":{"prior_help_requests":2},"help_turns":2,
                "attempts":3,"failed_attempts":1,"clarifying_question":"В какой ситуации?",
                "clarification_turns":1,"practice_model":"","practice_count":0,"assisted":True,
                "practice_examples":["Hello","Hi"]}

    def test_long_multilingual_context_preserves_current_turn_and_active_state(self):
        payload=self.payload()
        original=json.dumps(payload,ensure_ascii=False)
        system=SYSTEM+"\n"+tutor_voice_style("male")
        self.assertGreater(estimate_structured(system,original,SCHEMA),4096)
        packed,meta=pack_structured(system,original,SCHEMA,4096)
        final=json.loads(packed)
        self.assertLessEqual(meta["after"],4096)
        self.assertGreater(meta["dropped_history"],0)
        self.assertEqual(meta["after"],estimate_structured(system,packed,SCHEMA))
        for key in set(payload)-{"recent_dialogue","recent_completed","prior_learning"}:
            self.assertEqual(final[key],payload[key],key)
        if final["recent_dialogue"]:
            self.assertEqual(final["recent_dialogue"],payload["recent_dialogue"][-len(final["recent_dialogue"]):])
        self.assertEqual(json.loads(original),payload)

    def test_support_uses_same_budget_but_never_cuts_question(self):
        p={"level":"A0","lesson":"Знакомство","goal":"Выбрать значение",
           "kind":"read_choice","instruction":"Выбери вариант","stimulus":"a pen",
           "question":"Как работает неопределённый артикль?",
           "recent_dialogue":self.payload()["recent_dialogue"],"replay_available":False,
           "dialogue_cue":"","help_turns":3,"prior_learning":{}}
        packed,meta=pack_structured(SUPPORT_SYSTEM,json.dumps(p,ensure_ascii=False),SUPPORT_SCHEMA,4096)
        final=json.loads(packed)
        self.assertLessEqual(meta["after"],4096)
        for key in set(p)-{"recent_dialogue","prior_learning"}:
            self.assertEqual(final[key],p[key],key)

    def test_impossible_mandatory_context_is_local_failure_not_partial_evidence(self):
        p=self.payload()
        p["learner"]="точный текущий ответ "*1000
        with self.assertRaises(ContextBudgetExceeded) as ctx:
            pack_structured(SYSTEM,json.dumps(p,ensure_ascii=False),SCHEMA,4096)
        self.assertFalse(ctx.exception.retryable)
        self.assertGreater(ctx.exception.estimate,4096)
        self.assertEqual(ctx.exception.limit,4096)

    def test_other_rubrics_are_never_trimmed(self):
        p={"learner_transcript":"This is a fixed dialogue answer. "*1000,
           "recent_dialogue":[{"role":"learner","text":"mandatory"}]}
        with self.assertRaises(ContextBudgetExceeded):
            pack_structured("Assess every turn",json.dumps(p),{"type":"object"},4096)
        user=json.dumps({"learner_transcript":"Hello","recent_dialogue":[1,2]})
        packed,meta=pack_structured("Assess",user,{"type":"object"},4096)
        self.assertEqual(packed,user)
        self.assertEqual(meta["dropped_history"],0)

    def test_small_request_unchanged(self):
        user='{"learner": "Hi", "recent_dialogue": []}'
        packed,meta=pack_structured("Test",user,SCHEMA,4096)
        self.assertEqual(packed,user)
        self.assertEqual(meta["before"],meta["after"])

if __name__=="__main__":
    unittest.main()
