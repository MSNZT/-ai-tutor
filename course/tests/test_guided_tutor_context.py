import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from guided_tutor import TutorContext,decide,route_turn,plain_help

class TutorContextTests(unittest.TestCase):
    def setUp(self):
        self.lesson={"title":"Знакомство","goal":"Поздороваться"}
        self.step={"id":"greetings.03","kind":"respond","instruction":"Поздоровайся","cue":"Hello!","accept":["hello","hi"]}
    def decision(self,text,action="accept",context=None):
        def evaluate(system,user,schema):
            self.payload=json.loads(user)
            return json.dumps({"action":action,"reply":"Хорошо.","evidence":text})
        return decide(evaluate,lesson=self.lesson,step=self.step,text=text,history=[],context=context)
    def test_context_retains_success_and_resets_counters(self):
        c=TutorContext()
        c.begin("greetings.01")
        c.add("learner","Hello")
        c.add("tutor","Верно!")
        c.attempts=2
        c.help_turns=1
        c.finish({"id":"greetings.01","kind":"model"})
        c.begin("greetings.03")
        self.assertIsNotNone(self.decision("Good morning",context=c))
        self.assertEqual(self.payload["attempts"],0)
        self.assertEqual(self.payload["help_turns"],0)
        self.assertEqual(self.payload["recent_dialogue"][0]["text"],"Hello")
        self.assertEqual(self.payload["recent_completed"][0]["id"],"greetings.01")
    def test_bounded_context(self):
        c=TutorContext()
        for i in range(100):c.add("learner",str(i)+"x"*1000)
        self.assertEqual(len(c.turns),64)
        self.assertEqual(len(c.turn_steps),64)
        self.assertLessEqual(sum(len(t["text"]) for t in c.snapshot()["earlier_dialogue"]),6000)
        self.assertEqual(len(c.snapshot()["recent_dialogue"]),8)
        self.assertEqual(len(c.turns[0]["text"]),500)
    def test_help_cannot_be_accepted_as_alternative(self):
        for text in ("I forgot","I don't remember","What should I say?","я не помню"):
            self.assertIsNone(self.decision(text))
            self.assertIsNotNone(self.decision(text,"help"))
    def test_explicit_self_repair_veto_is_narrow_and_bidirectional(self):
        from guided_self_repair import retracted_act_conflict
        bad=("Hello, no, I mean goodbye.","Hi. Sorry, bye.",
             "Good morning, actually, see you later.","Hi, no, goodbye.")
        for text in bad:
            with self.subTest(text=text):
                self.assertEqual(retracted_act_conflict(self.step,text),"greeting")
                verdict=self.decision(text)
                self.assertEqual(verdict["action"],"correct")
                self.assertEqual(verdict["evidence"],text)
        for text in ("Goodbye, no, I mean hello.","Hello, I mean hi.",
                     "Hello! Goodbye!","Is 'goodbye' formal?",
                     "Hello, sorry for the noise.","Hello, I mean goodbye?"):
            with self.subTest(text=text):
                self.assertIsNone(retracted_act_conflict(self.step,text))
        farewell=dict(self.step,accept=["bye","goodbye"])
        self.assertEqual(retracted_act_conflict(farewell,"Bye, no, I mean hi."),"farewell")
        self.assertIsNone(retracted_act_conflict(farewell,"Hi, no, I mean bye."))

    def test_duplicate_json_rejected(self):
        def evaluate(*_):
            return '{"action":"correct","action":"accept","reply":"OK","evidence":"Good morning"}'
        self.assertIsNone(decide(evaluate,lesson=self.lesson,step=self.step,text="Good morning",history=[]))



    def test_single_fenced_json_decision_preserves_all_guards(self):
        text="Good morning!"
        valid={"action":"accept","reply":"Верно!","evidence":text,"next_action":"complete"}
        fence=lambda value:"```json\n"+value+"\n```"
        raw=json.dumps(valid,ensure_ascii=False)
        call=lambda value:decide(lambda *_:value,lesson=self.lesson,step=self.step,text=text,history=[])
        for value in (raw,fence(raw)," \n```JSON\r\n"+raw+"\r\n```\n"):
            self.assertEqual(call(value)["action"],"accept")
            self.assertEqual(call(value)["practice_index"],-1)
        for value in (
            "Here is the answer:\n"+fence(raw),
            fence(raw)+"\nExplanation",
            fence(raw)+"\n"+fence(raw),
            fence('{"action":"correct","action":"accept","reply":"OK","evidence":"Good morning!"}'),
            fence(json.dumps(dict(valid,evidence="Good morning"))),
            fence(json.dumps(dict(valid,next_action="retry"))),
            fence(json.dumps(dict(valid,practice_index=0))),
            fence(json.dumps(dict(valid,unexpected=True))),
            fence(json.dumps(dict(valid,practice_index=float("nan")))),
        ):
            with self.subTest(value=value):
                self.assertIsNone(call(value))

    def test_fenced_support_uses_same_strict_parser(self):
        from guided_tutor import contextual_support
        c=TutorContext()
        step={"kind":"read_choice","instruction":"Выбери значение.","stimulus":"a pen"}
        call=lambda raw:contextual_support(lambda *_:raw,lesson=self.lesson,step=step,
                                          question="Почему a?",context=c)
        reply="Посмотри на существительное после a."
        raw=json.dumps({"reply":reply,"next_action":"resume"},ensure_ascii=False)
        self.assertEqual(call("```json\n"+raw+"\n```")["reply"],reply)
        for invalid in ("prefix "+raw,'{"reply":"Первый","reply":"Второй"}',
                        "```json\n"+raw+"\n```\n"+raw):
            self.assertTrue(call(invalid)["support_unavailable"])
            self.assertIn("не удалось",call(invalid)["reply"].casefold())

    def test_fixed_role_age_veto_handles_self_correction_without_extra_inference(self):
        from guided_tutor import fixed_age_conflict
        step={"id":"example","kind":"respond","cue":"How old are you?",
              "instruction":"Персонажу двадцать лет.","accept":["i'm twenty"]}
        for wrong in ("I'm twenty-one.","I'm 20. Sorry, 21.",
                      "I'm twenty. I mean twenty-one.","I am eighteen years old."):
            with self.subTest(wrong=wrong):
                self.assertEqual(fixed_age_conflict(step,wrong),20)
                calls=[]
                def evaluate(*_):
                    calls.append(True)
                    return json.dumps({"action":"accept","reply":"Верно!","evidence":wrong,
                                       "next_action":"complete","practice_index":-1})
                decision=decide(evaluate,lesson=self.lesson,step=step,text=wrong,history=[])
                self.assertEqual(decision["action"],"correct")
                self.assertEqual(decision["next_action"],"retry")
                self.assertEqual(decision["evidence"],wrong)
                self.assertIn("twenty",decision["reply"])
                self.assertEqual(len(calls),1)
        for valid in ("I'm twenty years old.","I'm 21. Sorry, 20.","Twenty."):
            self.assertIsNone(fixed_age_conflict(step,valid))
            decision=decide(lambda *_:json.dumps({"action":"accept","reply":"Верно!",
                              "evidence":valid}),lesson=self.lesson,step=step,text=valid,history=[])
            self.assertEqual(decision["action"],"accept")
        for uncertain in ("About twenty.","I'm twenty or twenty-one.","My friend is twenty-one."):
            self.assertIsNone(fixed_age_conflict(step,uncertain))
        self.assertIsNone(fixed_age_conflict(dict(step,kind="personal"),"I'm twenty-one."))
        self.assertIsNone(fixed_age_conflict(dict(step,accept=["i'm twenty","i'm eighteen"]),"I'm twenty-one."))
        self.assertIsNone(fixed_age_conflict(dict(step,cue="What is your name?"),"I'm twenty-one."))

    def test_routing_is_cheap_only_when_unambiguous(self):
        class Plan:
            def matches(self,step,text):
                return text.casefold() in step["accept"]
        plan=Plan()
        c=TutorContext()
        for text,expected in (("Hello","exact"),("не помню как","local_help"),("Что мне делать?","local_help"),
                              ("не помню почему здесь is","semantic"),("да","semantic"),("Okay","semantic"),
                              ("Good to see you","semantic"),("How","semantic"),("дальше","continue"),("повтори аудио","replay")):
            self.assertEqual(route_turn(plan,self.step,text,c),expected,text)
        c.help_turns=1
        self.assertEqual(route_turn(plan,self.step,"не помню как",c),"semantic")
        model={"id":"name.02","kind":"model","accept":["i am sam"]}
        self.assertEqual(route_turn(plan,model,"I'm Sam",c),"equivalent")
        model["id"]="name.03"
        self.assertEqual(route_turn(plan,model,"I'm Sam",c),"form_focus")

    def test_related_difficulty_only_changes_requested_help_route(self):
        class Plan:
            def matches(self,step,text):
                return text.casefold() in step["accept"]
        c=TutorContext()
        c.prior_learning={"prior_help_requests":1,"prior_verified_mismatches":1,
                          "latest_related_formative_review":None}
        self.assertEqual(route_turn(Plan(),self.step,"не помню как",c),"semantic")
        self.assertEqual(route_turn(Plan(),self.step,"Hello",c),"exact")
        self.assertIsNotNone(self.decision("Good morning",context=c))
        self.assertEqual(self.payload["prior_learning"]["prior_help_requests"],1)
        c.prior_learning["latest_related_formative_review"]="recalled"
        self.assertEqual(route_turn(Plan(),self.step,"не помню как",c),"local_help")
        c.begin("greetings.06")
        self.assertEqual(c.prior_learning,{})

    def test_ambiguous_acknowledgement_is_not_a_navigation_command(self):
        self.assertIsNotNone(self.decision("Okay"))
        self.assertIsNone(self.decision("next"))


    def test_clarification_reply_cannot_complete_original_task(self):
        class Plan:
            def matches(self,step,text):
                return text.casefold() in step["accept"]
        c=TutorContext()
        c.begin("greetings.03")
        self.assertEqual(c.follow_up({"next_action":"ask","reply":"Ты имеешь в виду приветствие?"}),"ask")
        self.assertEqual(route_turn(Plan(),self.step,"Hello",c),"semantic")
        self.assertIsNone(self.decision("Hello","accept",context=c))
        self.assertIsNone(self.decision("Hello","correct",context=c))
        self.assertIsNotNone(self.decision("Hello","help",context=c))
        self.assertEqual(c.follow_up({"next_action":"retry","reply":"Попробуй ещё раз."}),"retry")
        self.assertEqual(route_turn(Plan(),self.step,"Hello",c),"exact")

    def test_bounded_clarification_and_invalid_move(self):
        c=TutorContext()
        c.begin("greetings.03")
        decision={"next_action":"ask","reply":"Что ты имеешь в виду?"}
        self.assertEqual(c.follow_up(decision),"ask")
        self.assertEqual(c.follow_up(decision),"ask")
        self.assertEqual(c.follow_up(decision),"resume")
        self.assertEqual(c.clarifying_question,"")
        def invalid(*_):
            return json.dumps({"action":"help","reply":"Подскажу.","evidence":"не помню","next_action":"complete"})
        self.assertIsNone(decide(invalid,lesson=self.lesson,step=self.step,text="не помню",history=[]))


    def test_practice_only_uses_offered_reviewed_example_after_difficulty(self):
        c=TutorContext()
        c.begin("greetings.03")
        def evaluate(system,user,schema):
            payload=json.loads(user)
            self.payload=payload
            return json.dumps({"action":"help","reply":"Попробуем с образцом.","evidence":"не помню",
                               "next_action":"practice","practice_index":0})
        call=lambda:decide(evaluate,lesson=self.lesson,step=self.step,text="не помню",history=[],
                           context=c,examples=["Hello","Hi"])
        self.assertIsNone(call())
        c.help_turns=1
        decision=call()
        self.assertEqual(self.payload["practice_examples"],["Hello","Hi"])
        self.assertEqual(decision["practice_model"],"Hello")
        self.assertEqual(c.follow_up(decision),"practice")
        class Plan:
            def matches(self,step,text):return text.casefold() in step["accept"]
        self.assertEqual(route_turn(Plan(),self.step,"Hello",c),"practice_match")
        self.assertEqual(route_turn(Plan(),self.step,"Hi",c),"practice_semantic")
        self.assertIsNone(self.decision("Hello","accept",context=c))
        self.assertIsNone(call())
        c.practice_model=""
        self.assertIsNone(call())
        c.begin("greetings.06")
        self.assertEqual(c.practice_count,0)

    def test_practice_invalid_index_rejected(self):
        c=TutorContext();c.help_turns=1
        for index in (-1,1,True,"0"):
            def evaluate(*_):
                return json.dumps({"action":"help","reply":"Подскажу.","evidence":"не помню",
                                   "next_action":"practice","practice_index":index})
            self.assertIsNone(decide(evaluate,lesson=self.lesson,step=self.step,text="не помню",
                                     history=[],context=c,examples=["Hello"]))


    def test_support_uses_public_context_without_answer_key(self):
        from guided_tutor import contextual_support
        c=TutorContext()
        c.add("tutor","Предыдущее пояснение.")
        c.help_turns=2
        step={"kind":"read_choice","instruction":"Выбери значение.","stimulus":"a pen",
              "accept":["PRIVATE_KEY"],"hint":"PRIVATE_HINT","cue":"PRIVATE_CUE"}
        def evaluate(system,user,schema):
            self.payload=json.loads(user)
            self.assertNotIn("PRIVATE_",user)
            return json.dumps({"reply":"Посмотри на существительное после a.","next_action":"resume"})
        result=contextual_support(evaluate,lesson=self.lesson,step=step,question="Почему a?",context=c)
        self.assertEqual(result["next_action"],"resume")
        self.assertEqual(self.payload["help_turns"],2)
        self.assertEqual(self.payload["recent_dialogue"][0]["text"],"Предыдущее пояснение.")

    def test_hidden_audio_support_never_calls_provider(self):
        from guided_tutor import contextual_support
        c=TutorContext()
        c.add("tutor","Hidden phrase.")
        for kind in ("listen_choice","dictation"):
            def evaluate(*_):
                self.fail("Hidden audio must not go to model help")
            result=contextual_support(evaluate,lesson=self.lesson,
                 step={"kind":kind,"instruction":"Послушай.","cue":"Hidden phrase."},question="Что там сказано?",context=c)
            self.assertEqual(result["next_action"],"replay")
            self.assertNotIn("Hidden phrase",result["reply"])

    def test_repeated_feedback_keeps_correctness_without_duplicate_alternatives(self):
        c=TutorContext()
        text="Верно! Можно также сказать: Hello."
        self.assertEqual(c.compact_feedback(text),text)
        self.assertEqual(c.compact_feedback(text),text)  # Not yet delivered.
        c.remember_feedback(text)
        self.assertEqual(c.compact_feedback(text),"Верно!")
        self.assertEqual(c.compact_feedback("Верно! Можно также сказать: Bye."),"Верно! Можно также сказать: Bye.")
