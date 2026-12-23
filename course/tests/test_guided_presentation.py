import sys
import unittest
from pathlib import Path
from copy import deepcopy
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from reader import CoursePackage
from learning import PracticeCourse
from lesson_planner import LessonPlan,route_registry
from guided_presentation import load_presentation,check_coverage,introduction,success_feedback

class PresentationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.course=PracticeCourse(CoursePackage(ROOT,allow_draft=True))
        cls.plans=[LessonPlan(cls.course,*key) for key in route_registry(cls.course)]
        cls.copy=load_presentation(ROOT)

    def test_foundation_transfer_is_not_echo_or_semantic_guess(self):
        from guided_composition import validate_composition
        from guided_tutor import form_focused, flexible_response
        from guided_presentation import load_step_presentation, presented_step
        from guided_reduction_policy import load_policy
        plan = self.plans[0]
        patches = load_step_presentation(ROOT)
        examples = {
            "actions.07": ("I like water", "I like tea"),
            "people.07": ("We read", "We work"),
            "people.08": ("She reads", "She read"),
            "be.09": ("They are tired", "They is tired"),
        }
        for sid, (correct, wrong) in examples.items():
            with self.subTest(step=sid):
                step = plan.steps[sid][1]
                prior = []
                for key, (_, other) in plan.steps.items():
                    if key == sid:
                        break
                    if other["kind"] == "model":
                        prior.append(other)
                self.assertEqual(step["cue"], "")
                self.assertEqual(validate_composition(step, prior), step["accept"][0])
                self.assertTrue(plan.matches(step, correct))
                self.assertFalse(plan.matches(step, wrong))
                self.assertTrue(form_focused(step))
                self.assertFalse(flexible_response(step))
                self.assertNotIn((plan.route_id, sid), load_policy(ROOT))
                self.assertNotIn(correct.casefold(), presented_step(patches, step)["instruction"].casefold())
                for invalid in (
                    dict(step, accept=["i am an astronaut"]),
                    dict(step, cue=correct),
                    dict(step, composition=dict(step["composition"], source="be.10")),
                    dict(step, composition=dict(step["composition"], source=sid)),
                    dict(step, composition=dict(step["composition"], rule="free")),
                ):
                    with self.assertRaises(ValueError):
                        validate_composition(invalid, prior)
        self.assertTrue(plan.matches(plan.steps["be.09"][1], "They're tired"))
        for sid in ("greetings.05", "name.07", "meet.08", "polite.08"):
            step = plan.steps[sid][1]
            self.assertEqual(step["kind"], "recall")
            self.assertEqual(step["cue"], "")
        self.assertTrue(plan.matches(plan.steps["actions.05"][1], "I drink water"))
        self.assertTrue(plan.matches(plan.steps["polite.06"][1], "Good afternoon"))
        self.assertNotIn((plan.route_id, "polite.06"), load_policy(ROOT))
        self.assertNotEqual(plan.steps["yesno.05"][1]["cue"], plan.steps["yesno.06"][1]["cue"])
        self.assertEqual(plan.steps["yesno.06"][1]["accept"], ["no"])

    def test_personal_transfer_questions_negatives_professions(self):
        from guided_composition import validate_composition
        from guided_composition_reviews import load_reviews
        from guided_tutor import form_focused, flexible_response
        from guided_presentation import load_step_presentation, presented_step, retry_feedback
        plan=next(p for p in self.plans if p.route_id=="a0.personal.v1")
        patches=load_step_presentation(ROOT)
        bank=load_reviews(plan,self.course.guided_skills,ROOT)
        examples={
            "be_negative.06":("He is not tired","He is tired","He is not Sam"),
            "be_negative.07":("She isn't tired","She is not tired","She isn't Sam"),
            "short_answers.06":("Are you tired?","You are tired","Are you here?"),
            "identity.07":("He is a doctor","He is doctor","He is a student"),
            "identity.08":("I am a teacher","I is a teacher","I am a doctor"),
        }
        for sid,(correct,wrong,alternative) in examples.items():
            with self.subTest(step=sid):
                step=plan.steps[sid][1]
                prior=list(plan.prior_models)
                for key,(_,other) in plan.steps.items():
                    if key==sid:
                        break
                    if other["kind"]=="model":
                        prior.append(other)
                variant=bank[(plan.route_id,sid)]["step"]
                for exercise,response in ((step,correct),(variant,alternative)):
                    self.assertEqual(exercise["cue"],"")
                    self.assertEqual(validate_composition(exercise,prior),response.casefold().rstrip("?"))
                    self.assertTrue(plan.matches(exercise,response))
                    self.assertTrue(form_focused(exercise))
                    self.assertFalse(flexible_response(exercise))
                    self.assertNotIn(response.casefold().rstrip("?"),
                                     presented_step(patches,exercise)["instruction"].casefold())
                self.assertFalse(plan.matches(step,wrong))
                self.assertFalse(plan.matches(step,alternative))
                self.assertFalse(plan.matches(variant,correct))
                with self.assertRaises(ValueError):
                    validate_composition(dict(step,composition=dict(step["composition"],source=sid)),prior)
        self.assertTrue(plan.matches(plan.steps["be_negative.06"][1],"He's not tired"))
        self.assertTrue(plan.matches(plan.steps["be_negative.06"][1],"He isn't tired"))
        self.assertTrue(plan.matches(plan.steps["identity.07"][1],"He's a doctor"))
        self.assertTrue(plan.matches(plan.steps["identity.08"][1],"I'm a teacher"))
        contracted=plan.steps["be_negative.07"][1]
        variant=bank[(plan.route_id,"be_negative.07")]["step"]
        self.assertTrue(variant["strict_form"])
        self.assertFalse(plan.matches(variant,"She is not Sam"))
        self.assertFalse(plan.matches(contracted,"She's not tired"))
        self.assertIn("грамматически верна",retry_feedback(plan,contracted,"She is not tired"))
        self.assertNotIn("грамматически верна",retry_feedback(plan,contracted,"She is tired"))
        self.assertEqual(plan.steps["short_answers.06"][1]["reply"],"Yes, I am.")

    def test_object_transfer_uses_known_words_but_not_echoes(self):
        from guided_composition import validate_composition
        from guided_composition_reviews import load_reviews
        from guided_tutor import form_focused, flexible_response
        from guided_presentation import load_step_presentation, presented_step
        plan=next(p for p in self.plans if p.route_id=="a0.objects.v1")
        patches=load_step_presentation(ROOT)
        bank=load_reviews(plan,self.course.guided_skills,ROOT)
        examples={
            "one_object.07":("It is an apple","It is a apple","It is a book"),
            "colours.06":("A red book","A book red","A blue book"),
            "several_objects.04":("Two cups","Two cup","Two doors"),
            "pointing.06":("These books","This books","These cups"),
            "whose_objects.09":("Your pen","My pen","Your cup"),
            "have_like.05":("I have a book","I have book","I have an apple"),
            "needs_requests.08":("I need a book","I need book","I need an apple"),
        }
        for sid,(correct,wrong,alternative) in examples.items():
            with self.subTest(step=sid):
                step=plan.steps[sid][1]
                prior=list(plan.prior_models)
                for key,(_,other) in plan.steps.items():
                    if key==sid:
                        break
                    if other["kind"]=="model":
                        prior.append(other)
                variant=bank[(plan.route_id,sid)]["step"]
                for exercise,response in ((step,correct),(variant,alternative)):
                    self.assertEqual(exercise["cue"],"")
                    self.assertEqual(validate_composition(exercise,prior),response.casefold())
                    self.assertTrue(plan.matches(exercise,response))
                    self.assertTrue(form_focused(exercise))
                    self.assertFalse(flexible_response(exercise))
                    self.assertNotIn(response.casefold(),presented_step(patches,exercise)["instruction"].casefold())
                self.assertFalse(plan.matches(step,wrong))
                self.assertFalse(plan.matches(step,alternative))
                self.assertFalse(plan.matches(variant,correct))
                with self.assertRaises(ValueError):
                    validate_composition(dict(step,composition=dict(step["composition"],source=sid)),prior)
        referent=plan.steps["one_object.07"][1]
        self.assertTrue(plan.matches(referent,"It's an apple"))
        self.assertTrue(plan.matches(bank[(plan.route_id,"one_object.07")]["step"],"It's a book"))
        self.assertFalse(plan.matches(referent,"It's a apple"))

    def test_greeting_listening_non_alternating_and_neutral_retry(self):
        from guided_presentation import load_step_presentation, presented_step
        plan = self.plans[0]
        patches = load_step_presentation(ROOT)
        steps = [presented_step(patches, plan.steps[f"hear_greetings.{n:02d}"][1])
                 for n in range(2, 6)]
        self.assertEqual([s["accept"][0] for s in steps],
                         ["Встречается", "Встречается", "Прощается", "Прощается"])
        self.assertEqual(len({s["cue"] for s in steps}), 4)
        self.assertEqual(len({s["hint"] for s in steps}), 1)
        self.assertTrue(all(not s["stimulus"] for s in steps))

    def test_typed_boards_link_only_visible_authored_material(self):
        from guided_boards import load_boards,check_boards,board_for_step,public_visual,public_assembly
        from guided_presentation import load_step_presentation,presented_step
        boards=load_boards(ROOT)
        patches=load_step_presentation(ROOT)
        self.assertEqual(check_boards(boards,self.plans,patches),18)
        plan=self.plans[0]
        before=(plan.digest,plan.content_digest,plan.step_digest("be.08"))
        board=board_for_step(boards,plan,presented_step(patches,plan.steps["be.08"][1]))
        self.assertEqual(public_visual(board)["rows"][0],["I","am","I am tired."])
        self.assertEqual(before,(plan.digest,plan.content_digest,plan.step_digest("be.08")))
        self.assertIsNone(board_for_step(boards,plan,plan.steps["be.09"][1]))
        self.assertIsNone(board_for_step(boards,plan,plan.steps["hear_greetings.02"][1]))
        private=boards["ask_name_what.01"]
        self.assertEqual(set(public_assembly(private)),{"type","prompt","tiles"})
        self.assertNotIn("answer",public_visual(private))
        bad=deepcopy(boards)
        bad["be.08"]["references"].append("be.10")
        with self.assertRaisesRegex(ValueError,"prior|current model"):
            check_boards(bad,self.plans,patches)
        bad=deepcopy(boards)
        bad["bridge_cafe.02"]["visual"]["rows"][0][1]="£5"
        with self.assertRaisesRegex(ValueError,"preserve the authored stimulus"):
            check_boards(bad,self.plans,patches)
        bad=deepcopy(boards)
        bad["hear_greetings.02"]=deepcopy(bad["hear_greetings.01"])
        with self.assertRaisesRegex(ValueError,"visible authored activity"):
            check_boards(bad,self.plans,patches)

    def test_assembly_validates_actual_selection_and_is_not_observation(self):
        from unittest.mock import Mock
        from guided_boards import load_boards,assembly_result
        from guided_presentation import load_step_presentation,presented_step
        from guided_desktop import GuidedDesktopLesson
        from guided_tutor import TutorContext
        boards=load_boards(ROOT)
        board=boards["ask_name_what.01"]
        for invalid in ("[]","[2,3,1,1]","[2,3,1,4]","[2,3,1,false]",'"What is your name?"'):
            self.assertEqual(assembly_result(board,invalid),("invalid",""))
        self.assertEqual(assembly_result(board,"[2,3,1,0]"),("correct","What is your name?"))
        self.assertEqual(assembly_result(board,"[0,1,2,3]"),("retry","name? your What is"))
        plan=next(p for p in self.plans if p.route_id==board["route"])
        lesson,raw=plan.steps["ask_name_what.01"]
        step=presented_step(load_step_presentation(ROOT),raw)
        runtime=GuidedDesktopLesson.__new__(GuidedDesktopLesson)
        runtime.host=Mock()
        runtime.planner=Mock()
        runtime.planner.plan=plan
        runtime.planner.observe.return_value=True
        runtime.boards=boards
        runtime.tutor_context=TutorContext()
        runtime.begin_step=Mock(side_effect=runtime.tutor_context.begin)
        runtime.say=Mock()
        runtime.complete_step=Mock(return_value=True)
        runtime.mark_assisted=Mock()
        answers=iter([("board_try","[2,3,1,1]"),("board_try","[0,1,2,3]"),
                      ("board_try","[2,3,1,0]"),("continue","")])
        requests=[]
        def ask(kind,actions,**payload):
            runtime.planner.observe.assert_not_called()
            runtime.planner.adaptation.note.assert_not_called()
            requests.append((actions,payload))
            return next(answers)
        runtime.host.ask.side_effect=ask
        self.assertTrue(runtime.board_step(lesson,step))
        self.assertIn("board_try",requests[0][0])
        self.assertNotIn("answer",requests[0][1]["assembly"])
        self.assertNotIn("board_try",requests[-1][0])
        runtime.planner.observe.assert_called_once_with(step["id"],transcript="continue",
                                                        confirmed=True,source="acknowledgement",assisted=False)
        runtime.mark_assisted.assert_not_called()
        runtime.planner.adaptation.note.assert_not_called()
        self.assertTrue(any("Тренировка из карточек: What is your name?"==t["text"]
                            for t in runtime.tutor_context.turns))
        import json
        from guided_tutor import contextual_support
        provider=Mock(return_value=json.dumps({"reply":"Is ставится перед подлежащим your name.",
                                               "next_action":"resume","review_target":-1}))
        contextual_support(provider,lesson=lesson,step=step,question="Почему в таблице is?",
                           context=runtime.tutor_context)
        payload=json.loads(provider.call_args.args[1])
        self.assertEqual(payload["visible_board"],board["visual"])
        self.assertNotIn("practice",payload["visible_board"])
        runtime.tutor_context.begin("ask_name_what.02")
        self.assertIsNone(runtime.tutor_context.visible_board)

    def test_all_authored_introductions_are_distinct_and_override_legacy_text(self):
        self.assertEqual(check_coverage(self.copy,self.plans),436)
        for plan in self.plans:
            for lesson in plan.lessons:
                self.assertNotEqual(introduction(self.copy,plan,lesson),lesson["intro"])
                self.assertIn("Продолжим",introduction(self.copy,plan,lesson,resuming=True))
        copy=deepcopy(self.copy)
        del copy[self.plans[0].route_id]["greetings"]
        with self.assertRaisesRegex(ValueError,"cover every authored lesson"):
            check_coverage(copy,self.plans)

    def test_presentation_does_not_mutate_route_or_step_fingerprints(self):
        plan=self.plans[0]
        before=(plan.digest,plan.content_digest,{sid:plan.step_digest(sid) for sid in plan.steps})
        copy=deepcopy(self.copy)
        copy[plan.route_id]["greetings"]="Привет! Сегодня начнём с короткого знакомства."
        self.assertIn("короткого знакомства",introduction(copy,plan,plan.lessons[0]))
        self.assertEqual(before,(plan.digest,plan.content_digest,{sid:plan.step_digest(sid) for sid in plan.steps}))

    def test_regular_plural_rules_are_taught_before_written_retrieval(self):
        plan=next(p for p in self.plans if p.route_id=="a0.objects.v1")
        lesson=next(l for l in plan.lessons if l["id"]=="regular_plural_spelling")
        bindings=self.course.guided_skills.bindings[plan.route_id]
        introduced=set()
        writes=0
        for step in lesson["steps"]:
            binding=bindings[step["id"]]
            self.assertEqual(binding.mode,"written_production")
            targets=set().union(*binding.variants.values())
            if step["kind"]=="study":
                self.assertEqual(binding.evidence,"exposure")
                introduced.update(targets)
                self.assertTrue(step["stimulus"])
            else:
                self.assertEqual(step["kind"],"write")
                self.assertEqual(binding.evidence,"application")
                self.assertTrue(targets<=introduced)
                self.assertNotIn(step["accept"][0],step["stimulus"].casefold())
                self.assertFalse(step["cue"])
                writes+=1
        self.assertEqual(len(introduced),3)
        self.assertEqual(writes,8)
        self.assertIn("regular_plural_spelling.10",plan.steps)

    def test_all_a0_study_stimuli_remain_public_after_instruction(self):
        from unittest.mock import Mock
        from guided_boards import load_boards
        from guided_presentation import load_step_presentation,presented_step
        from guided_desktop import GuidedDesktopLesson
        from guided_tutor import TutorContext
        patches=load_step_presentation(ROOT)
        boards=load_boards(ROOT)
        checked=0
        for plan in self.plans:
            if plan.level!="A0":
                continue
            for lesson,raw in plan.steps.values():
                if raw["kind"]!="study":
                    continue
                with self.subTest(step=raw["id"]):
                    step=presented_step(patches,raw)
                    runtime=GuidedDesktopLesson.__new__(GuidedDesktopLesson)
                    runtime.host=Mock()
                    runtime.host.ask.return_value=("continue","")
                    runtime.planner=Mock()
                    runtime.planner.plan=plan
                    runtime.planner.observe.return_value=True
                    runtime.boards=boards
                    runtime.tutor_context=TutorContext()
                    runtime.begin_step=Mock(side_effect=runtime.tutor_context.begin)
                    runtime.say=Mock()
                    runtime.play_hidden=Mock()
                    runtime.complete_step=Mock(return_value=True)
                    self.assertTrue(runtime.board_step(lesson,step))
                    tasks=[c.kwargs for c in runtime.host.emit.call_args_list if c.args[0]=="task"]
                    self.assertEqual(len(tasks),1)
                    self.assertEqual(tasks[0]["prompt"],step["instruction"])
                    self.assertEqual(tasks[0]["stimulus"],step["stimulus"])
                    self.assertEqual(tasks[0]["stimulus_format"],"study")
                    self.assertTrue(tasks[0]["stimulus"].strip())
                    self.assertEqual("board" in tasks[0],step["id"] in boards)
                    runtime.say.assert_any_call(step["instruction"])
                checked+=1
        self.assertEqual(checked,38)

    def test_a0_rehearsals_use_authored_examples_without_capture_or_skill_result(self):
        from unittest.mock import Mock
        from guided_desktop import GuidedDesktopLesson
        from guided_tutor import TutorContext
        from guided_presentation import load_step_presentation,phonetic_example
        from guided_boards import load_boards
        bindings=self.course.guided_skills.bindings
        patches=load_step_presentation(ROOT)
        boards=load_boards(ROOT)
        checked=0
        for plan in self.plans:
            if plan.level!="A0":
                continue
            for sid,binding in bindings[plan.route_id].items():
                if binding.mode!="phonetic_rehearsal":
                    continue
                with self.subTest(step=sid):
                    self.assertEqual(binding.evidence,"exposure")
                    lesson,raw=plan.steps[sid]
                    example=phonetic_example(lesson,raw)
                    runtime=GuidedDesktopLesson.__new__(GuidedDesktopLesson)
                    runtime.host=Mock()
                    runtime.host.ask.return_value=("continue","")
                    runtime.planner=Mock()
                    runtime.planner.plan=plan
                    runtime.planner.skill_bindings=bindings[plan.route_id]
                    runtime.boards=boards
                    runtime.step_presentation=patches
                    runtime.tutor_context=TutorContext()
                    runtime.begin_step=Mock(side_effect=runtime.tutor_context.begin)
                    runtime.say=Mock()
                    runtime.capture=Mock()
                    runtime.complete_step=Mock(return_value=True)
                    self.assertTrue(runtime.step(lesson,raw))
                    task=next(c.kwargs for c in runtime.host.emit.call_args_list if c.args[0]=="task")
                    self.assertEqual(task["prompt"],patches[sid]["instruction"])
                    self.assertEqual(task["stimulus"],example)
                    self.assertFalse(task["oral"])
                    self.assertEqual(runtime.host.ask.call_args.args[0],"pronunciation_repeat")
                    runtime.say.assert_any_call(patches[sid]["instruction"])
                    runtime.say.assert_any_call(example)
                    runtime.capture.assert_not_called()
                    runtime.planner.observe.assert_not_called()
                    runtime.planner.acknowledge_phonetic.assert_called_once_with(sid)
                checked+=1
        self.assertEqual(checked,26)

    def test_feedback_examples_keep_proper_names_and_punctuation(self):
        from guided_presentation import retry_feedback
        expected={
            "be_negative.05":("I am not Sam","I'm not Sam"),
            "identity.06":("She is Anna",),
            "personal_details.02":("My name is Sam","I am Sam"),
            "needs_requests.06":("A pen, please.","Can I have a pen, please?"),
            "repair_meaning.04":("I don't understand.","Sorry, I don't understand."),
            "bridge_cafe.10":("Water, please.","Tea, please."),
            "request_again.02":("Please repeat.","Say that again, please."),
            "social_transfer.03":("I'm fine.","I'm fine, thanks."),
        }
        for sid,examples in expected.items():
            with self.subTest(step=sid):
                plan=next(p for p in self.plans if sid in p.steps)
                step=plan.steps[sid][1]
                feedback=retry_feedback(plan,step)
                for example in examples:
                    self.assertIn(example,feedback)
        for sid,answer,example in (("be_negative.05","I'm not Sam","I am not Sam"),
                                  ("personal_details.02","My name is Sam","I am Sam")):
            plan=next(p for p in self.plans if sid in p.steps)
            self.assertIn(example,success_feedback(plan,plan.steps[sid][1],answer))

    def test_feedback_distinguishes_study_and_model_and_exact_form(self):
        plan=self.plans[0]
        step=plan.steps["greetings.01"][1]
        self.assertEqual(success_feedback(plan,step,"Hello"),"Да, это нужная фраза.")
        step=plan.steps["greetings.03"][1]
        self.assertEqual(success_feedback(plan,step,"Hi"),"Верно! Можно также сказать: Hello.")
        self.assertEqual(success_feedback(plan,dict(step,strict_form=True),"Hi"),"Верно!")
        self.assertEqual(success_feedback(plan,step,"Hi",written=True),"Верно, письменный ответ подходит.")
        self.assertEqual(success_feedback(plan,{"kind":"study"},"continue"),"Хорошо, попробуем дальше.")

    def test_next_prompt_owns_transition_and_feedback_remains(self):
        from guided_presentation import transition_feedback
        plan=self.plans[0]
        lesson,step=plan.steps["greetings.02"]
        next_step=plan.steps["greetings.03"][1]
        action={"action":"guided_step","lesson":lesson,"step":next_step}
        generic="Да, это нужная фраза."
        self.assertEqual(transition_feedback(plan,step,generic,action),generic)
        self.assertEqual(transition_feedback(plan,step,"Верно! Особая подсказка.",action),"Верно! Особая подсказка.")
        self.assertEqual(transition_feedback(plan,dict(step,reply="Hi!"),generic,action),generic)
        self.assertEqual(transition_feedback(plan,step,generic,dict(action,revisiting_deferred=True)),generic)
        self.assertEqual(transition_feedback(plan,step,generic,{"action":"guided_route_complete"}),generic)
        other,other_step=plan.steps["name.01"]
        self.assertEqual(transition_feedback(plan,step,generic,dict(action,lesson=other,step=other_step)),generic)
        lesson,study=plan.steps["hear_greetings.01"]
        listening=plan.steps["hear_greetings.02"][1]
        message=transition_feedback(plan,study,"Хорошо, попробуем дальше.",
                                    {"action":"guided_step","lesson":lesson,"step":listening})
        self.assertEqual(message,"Хорошо, попробуем дальше.")
        self.assertNotIn(listening["cue"],message)

    def test_no_unbounded_or_fabricated_alternatives(self):
        plan=self.plans[0]
        step=plan.steps["greetings.03"][1]
        self.assertEqual(success_feedback(plan,step,"unmatched"),"Верно!")
        self.assertEqual(success_feedback(plan,dict(step,reply="Hi"),"Hi"),"Верно!")
        self.assertNotIn("Можно",success_feedback(plan,{"kind":"personal"},"I'm Alex"))
        self.assertNotIn("Можно",success_feedback(plan,{"kind":"listen_choice"},"answer"))


    def test_editorial_patches_are_presentation_only_and_complete(self):
        from guided_presentation import load_step_presentation,check_step_presentation,presented_step
        patches=load_step_presentation(ROOT)
        self.assertEqual(check_step_presentation(patches,self.plans),1751)
        for plan in self.plans:
            for sid,(_,step) in plan.steps.items():
                edited=presented_step(patches,step)
                self.assertEqual({k:v for k,v in edited.items() if k not in ("instruction","hint","stimulus","cue_order","retry_explanation")},
                                 {k:v for k,v in step.items() if k not in ("instruction","hint","stimulus","cue_order","retry_explanation")})
                self.assertEqual(step["id"],edited["id"])
        plan=self.plans[0]
        self.assertIn("глагол",presented_step(patches,plan.steps["be.01"][1])["instruction"].casefold())
        with self.assertRaisesRegex(ValueError,"Unknown"):
            check_step_presentation({"nonexistent.01":{"instruction":"Test"}},self.plans)
        with self.assertRaisesRegex(ValueError,"Only study"):
            check_step_presentation({"hear_greetings.02":{"stimulus":"Good morning"}},self.plans)


    def test_every_instruction_has_explicit_action_and_keeps_answer_contract(self):
        from guided_presentation import load_step_presentation,presented_step
        patches=load_step_presentation(ROOT)
        checked=0
        for plan in self.plans:
            for _,step in plan.steps.values():
                edited=presented_step(patches,step)
                kind=step["kind"]
                with self.subTest(step=step["id"],kind=kind):
                    self.assertTrue(edited["instruction"].strip(),step["id"])
                    if kind=="model":
                        self.assertRegex(edited["instruction"].casefold(),r"повтор|произнеси|скажи",step["id"])
                    if kind in ("recall","respond","personal","conversation","number"):
                        self.assertIn("английск",edited["instruction"].casefold(),step["id"])
                    if kind in ("listen_choice","read_choice"):
                        self.assertIn("выбер",edited["instruction"].casefold(),step["id"])
                    self.assertEqual(step.get("accept"),edited.get("accept"),step["id"])
                    self.assertEqual(step.get("cue"),edited.get("cue"),step["id"])
                checked+=1
        self.assertEqual(checked,1751)

    def test_retry_uses_expected_answer_only_for_formative_speech(self):
        from guided_presentation import retry_feedback,board_retry_feedback
        plan=self.plans[0]
        self.assertIn("How",retry_feedback(plan,plan.steps["greetings.03"][1],"How"))
        self.assertIn("Hello",retry_feedback(plan,plan.steps["greetings.03"][1],"How"))
        self.assertIn("My name is Sam",retry_feedback(plan,plan.steps["name.06"][1],"How"))
        listen=plan.steps["hear_greetings.02"][1]
        self.assertNotIn(listen["cue"],board_retry_feedback(listen))


    def test_greeting_is_response_not_imitation_and_no_teacher_masculine_intro(self):
        from guided_presentation import load_step_presentation,presented_step
        patches=load_step_presentation(ROOT)
        plan=self.plans[0]
        for sid in ("greetings.03","name.01","meet.01"):
            instruction=presented_step(patches,plan.steps[sid][1])["instruction"]
            self.assertNotIn("повтор",instruction.casefold())
            self.assertNotIn("Hi",instruction)
        self.assertIn("повтори за мной",patches["greetings.01"]["instruction"].casefold())
        self.assertEqual(len(patches),1751)
        for lessons in self.copy.values():
            for value in lessons.values():
                self.assertNotRegex(value,r"\bРад\b")

    def test_voice_gender_prompt_preserves_learner_and_example_gender(self):
        from desktop_lesson import tutor_voice_style
        self.assertIn("я сделала",tutor_voice_style("female"))
        self.assertIn("я сделал",tutor_voice_style("male"))
        self.assertIn("цитируемых примеров",tutor_voice_style("female"))


    def test_intent_distinguishes_help_from_english_answers(self):
        from desktop_lesson import speech_intent,help_kind
        for text in ("я не помню как","не могу вспомнить","забыла","напомни","I forgot","I don't remember"):
            self.assertEqual(speech_intent(text),"help",text)
            self.assertEqual(help_kind(text),"memory",text)
        for text in ("что мне делать","не понимаю","что сказать","What should I say?"):
            self.assertEqual(help_kind(text),"instruction",text)
        for text in ("How","Hello","What's your name?","I read"):
            self.assertEqual(speech_intent(text),"answer",text)


    def test_fresh_openings_keep_one_greeting_and_resume_stays_separate(self):
        for plan in self.plans:
            for lesson in plan.lessons:
                fresh=introduction(self.copy,plan,lesson)
                self.assertTrue(fresh.startswith("Привет!"),lesson["id"])
                self.assertEqual(fresh.count("Привет!"),1,lesson["id"])
                resumed=introduction(self.copy,plan,lesson,resuming=True)
                self.assertTrue(resumed.startswith("Привет!"),lesson["id"])
                self.assertEqual(resumed.count("Привет!"),1,lesson["id"])

    def test_location_role_is_explicit_without_requiring_previous_answer(self):
        from guided_presentation import load_step_presentation,presented_step
        patches=load_step_presentation(ROOT)
        plan=next(p for p in self.plans if "location.05" in p.steps)
        expected={"location.04":"Where are you?","location.05":"Where are you from?"}
        for sid,cue in expected.items():
            step=plan.steps[sid][1]
            edited=presented_step(patches,step)
            self.assertIn("персонаж",edited["instruction"].casefold())
            self.assertIn("Германии",edited["instruction"])
            self.assertIn("Варшаве",edited["instruction"])
            self.assertNotIn(cue,edited["instruction"])
            self.assertEqual(edited["cue"],cue)
            self.assertEqual(edited["accept"],step["accept"])


    def test_every_lesson_has_a_specific_recap_and_grammar_is_named(self):
        from guided_presentation import load_lesson_summaries,lesson_closing
        summaries=load_lesson_summaries(ROOT)
        self.assertEqual(check_coverage(summaries,self.plans),436)
        terms={"be":"to be","actions":"Present Simple","people":"Present Simple",
               "be_negative":"to be","one_object":"артикл","whose_objects":"притяжательн",
               "several_objects":"множествен","follow_directions":"повелительн"}
        for plan in self.plans:
            for lesson in plan.lessons:
                sid=lesson["id"]
                recap=summaries[plan.route_id][sid]
                message=lesson_closing(summaries,plan,lesson)
                self.assertIn(recap,message)
                self.assertNotIn("освоил",message.casefold())
                if sid in terms:
                    self.assertIn(terms[sid].casefold(),recap.casefold(),sid)
                    self.assertIn(terms[sid].casefold(),introduction(self.copy,plan,lesson).casefold(),sid)
        first=self.plans[0]
        lesson,next_lesson=first.lessons[:2]
        message=lesson_closing(summaries,first,lesson,next_lesson=next_lesson)
        self.assertIn(next_lesson["title"],message)
        self.assertIn(lesson["title"],lesson_closing({},first,lesson))

    def test_summary_schema_rejects_missing_lesson_and_accepts_legacy(self):
        import json
        from tempfile import TemporaryDirectory
        from guided_presentation import PATH,load_lesson_summaries
        source=json.loads((ROOT/PATH).read_text(encoding="utf-8"))
        with TemporaryDirectory() as folder:
            root=Path(folder)
            path=root/PATH
            path.parent.mkdir(parents=True)
            data=deepcopy(source)
            del data["summaries"]["a0.foundation.v1"]["greetings"]
            path.write_text(json.dumps(data),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"cover every presented lesson"):
                load_presentation(root)
            path.write_text(json.dumps({"schema_version":1,"routes":source["routes"]}),encoding="utf-8")
            self.assertEqual(load_presentation(root),source["routes"])
            self.assertEqual(load_lesson_summaries(root),{})

    def test_code_reading_instructions_do_not_request_nonexistent_audio(self):
        from guided_presentation import load_step_presentation,presented_step
        patches=load_step_presentation(ROOT)
        plan=next(p for p in self.plans if "codes.02" in p.steps)
        for sid,kind in (("codes.02","read_choice"),("codes.03","write")):
            step=plan.steps[sid][1]
            self.assertEqual(step["kind"],kind)
            self.assertFalse(step["cue"])
            instruction=presented_step(patches,step)["instruction"].casefold()
            self.assertNotIn("послушай",instruction)
            self.assertIn("экран",instruction)

    def test_followup_drill_plays_question_before_context_and_preserves_contract(self):
        from guided_presentation import (load_step_presentation,check_step_presentation,
                                         presented_step,spoken_prompt_parts)
        patches=load_step_presentation(ROOT)
        plan=next(p for p in self.plans if "name_questions.06" in p.steps)
        original=plan.steps["name_questions.06"][1]
        edited=presented_step(patches,original)
        self.assertEqual(spoken_prompt_parts(edited),(original["cue"],edited["instruction"]))
        self.assertIn("Собеседник спросил твоё имя",edited["instruction"])
        self.assertIn("коротким встречным вопросом",edited["instruction"])
        self.assertIn("по-английски",edited["instruction"])
        self.assertEqual(edited["accept"],original["accept"])
        self.assertEqual(edited["cue"],original["cue"])
        model=plan.steps["name_questions.03"][1]
        self.assertEqual(spoken_prompt_parts(model),(model["instruction"],model["cue"]))
        bad=deepcopy(patches)
        bad["name_questions.03"]["cue_order"]="before_instruction"
        with self.assertRaisesRegex(ValueError,"only available"):
            check_step_presentation(bad,self.plans)
        bad=deepcopy(patches)
        bad["hear_greetings.02"]["cue_order"]="before_instruction"
        with self.assertRaisesRegex(ValueError,"only available"):
            check_step_presentation(bad,self.plans)

    def test_foundation_response_variants_do_not_relax_grammar_or_imitation(self):
        plan=self.plans[0]
        valid={
            "meet.06":("Nice to meet you.","You too.","Nice to meet you as well."),
            "meet.08":("See you!",),
            "polite.08":("See you!",),
            "speech_pauses.04":("Hello, I'm Sam.","Hello, I am Sam.","Hi, my name is Sam."),
        }
        invalid={
            "meet.06":("Nice to meeting you.","Goodbye.","I meet you."),
            "meet.08":("See me!","Good morning!"),
            "polite.08":("See me!","Good morning!"),
            "speech_pauses.04":("Hello, I is Sam.","Hi, my name are Sam.","Hi, I'm Alex.","Hi!"),
            "speech_pauses.02":("Hello, I'm Sam.",),
            "speech_pauses.03":("Hi, my name is Sam.",),
            "meet.05":("You too.",),
            "name.02":("I'm Sam.",),
        }
        for sid,answers in valid.items():
            step=plan.steps[sid][1]
            for answer in answers:
                self.assertIn(plan.matched_answer(step,answer),step["accept"],(sid,answer))
        for sid,answers in invalid.items():
            step=plan.steps[sid][1]
            for answer in answers:
                self.assertFalse(plan.matches(step,answer),(sid,answer))

    def test_foundation_recaps_and_explanations_match_current_task(self):
        from guided_presentation import load_step_presentation,load_lesson_summaries
        patches=load_step_presentation(ROOT)
        recaps=load_lesson_summaries(ROOT)["a0.foundation.v1"]
        self.assertNotIn("Please repeat",recaps["greetings"])
        self.assertIn("Present Simple",patches["people.05"]["instruction"])
        self.assertIn("не измеряет паузы",patches["speech_pauses.01"]["instruction"])
        self.assertNotIn("перед именем",recaps["speech_pauses"])
        self.assertNotIn("Hello",patches["greetings.06"]["instruction"])
        self.assertNotIn("Hi",patches["greetings.06"]["instruction"])
        self.assertIn("Good afternoon",recaps["polite"])
