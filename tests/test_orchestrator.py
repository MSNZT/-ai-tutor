"""Contracts for the separated dialogue path; no MLX model needed."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.extraction import Memory
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.engine import Tutor
from ai_tutor.tutor.orchestrator import card_schema, plan_turn
from ai_tutor.tutor.board import SCHEMAS
from test_lesson_session import FakeLLM
from test_exercise import task

ROOT=Path(__file__).resolve().parents[1]


class PlannedModel(FakeLLM):
    last_finish_reason='stop'
    def __init__(self):
        super().__init__();self.structured=[];self.outputs=[];self.reply='Давай поговорим о космосе.'
    def extract_structured(self, system, user, schema):
        self.structured.append((system,json.loads(user),schema))
        result=self.outputs.pop(0)
        return result if isinstance(result,str) else json.dumps(result,ensure_ascii=False)
    def stream(self,*args):
        self.calls.append(args)
        for char in self.reply: yield char


class OrchestratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.curr=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        cls.knowledge=KnowledgeBase(ROOT/'resources/knowledge')

    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.db=Storage(Path(tmp.name)/'tutor.db');self.addCleanup(self.db.close)
        self.model=PlannedModel()
        p=self.db.get_or_create_profile('English','en','A0')
        self.t=Tutor(self.db,p,self.model,None,self.knowledge,Memory(self.db,self.model),curriculum=self.curr,
                     play=False,board_enabled=True,adaptive=True,orchestrator=True)
        self.t.confirm_course_exercise=True; self.t.refresh_prompt()

    def turn(self,text,action,*extra):
        self.model.outputs.extend([{'action':action},*extra])
        with redirect_stdout(StringIO()):return self.t.respond(text,allow_pending=True)

    def test_chat_cannot_execute_model_command(self):
        self.model.reply='Космос интересен.\n<ui>exercise:auto</ui>'
        reply=self.turn('Расскажи о Марсе','chat')
        self.assertEqual(reply,'Космос интересен.')
        self.assertIsNone(self.t.course_offer);self.assertIsNone(self.t.exercises.pending())
        self.assertEqual(self.t.last_metrics['board_errors'],1)
        self.assertNotIn('Teaching board protocol',self.model.calls[-1][0])
        self.assertEqual(self.t.last_metrics['context_scope'],'chat')

    def test_visual_generated_separately_and_validated(self):
        self.model.reply='Present Simple — привычки. Present Continuous — действие сейчас.'
        reply=self.turn('Покажи таблицу с разницей двух времён','show_table',
                        {'title':'Два времени','headers':['Время','Пример'],'rows':[['Present Simple','I work.'],['Present Continuous','I am working.']]})
        self.assertEqual(reply,self.model.reply)
        self.assertEqual(self.t.last_board_events[-1]['type'],'show_table')
        self.assertEqual(self.model.structured[-1][1]['explanation'],reply)
        self.assertEqual(self.t.last_metrics['board_errors'],0)
        self.assertEqual(len(self.model.calls),1)
        self.assertEqual(len(self.model.structured),2)

    def test_bad_card_never_erases_explanation(self):
        self.model.reply='I work — привычка. I am working — действие сейчас.'
        reply=self.turn('Покажи таблицу','show_table',{'title':'Времена','headers':['a','b'],'rows':[['x']]})
        self.assertEqual(reply,self.model.reply)
        self.assertEqual(self.t.last_board_events,[])
        self.assertEqual(self.t.last_metrics['board_errors'],1)

    def test_vocab_followup_without_exact_phrase(self):
        self.model.reply='hello — привет, thanks — спасибо, bye — пока.'
        self.turn('Покажи три слова','show_vocabulary',{'title':'Слова','entries':[['hello','привет'],['thanks','спасибо'],['bye','пока']]})
        before=self.t.lesson.status();n=len(self.model.calls)
        self.turn('Давай потренируемся','vocabulary_practice')
        self.assertTrue(self.t.exercises.pending()['practice_only'])
        self.assertEqual(self.t.lesson.status(),before)
        self.assertEqual(len(self.model.calls),n)
        self.assertEqual(self.t.last_metrics['orchestrator_action'],'vocabulary_practice')
        self.assertEqual(self.model.structured[-1][1]['latest_vocabulary'][0],['hello','привет'])

    def test_course_offer_is_not_execution(self):
        before=self.t.lesson.status()
        self.turn('Дай задание по текущему уроку','course_exercise')
        self.assertEqual(self.t.course_offer['block_id'],'en.greetings')
        self.assertEqual(self.t.last_board_events[-1]['type'],'course_offer')
        self.assertIsNone(self.t.exercises.pending())
        self.assertEqual(self.t.lesson.status(),before)
        self.assertFalse(self.model.calls)
        self.turn('Расскажи про космос','chat')
        self.assertIsNone(self.t.course_offer)

    def test_pending_and_free_cannot_authorize_course_action(self):
        self.model.outputs=[task(prompt='Выбери перевод слова hello.')]
        with redirect_stdout(StringIO()):self.t.exercise_command('create','choice')
        pending=self.t.exercises.pending(); before=self.t.lesson.status()
        self.turn('Объясни слово space','course_exercise')
        self.assertEqual(self.t.exercises.pending(),pending)
        self.assertEqual(self.t.lesson.status(),before)
        self.assertNotIn('course_exercise',self.model.structured[-1][2]['properties']['action']['enum'])
        self.assertEqual(self.t.last_metrics['orchestrator_action'],'chat')
        self.t.switch_mode('free')
        self.turn('Давай поучимся','course_exercise')
        self.assertIsNone(self.t.course_offer)
        self.assertEqual(self.t.exercises.pending(),pending)
        self.assertEqual(self.t.lesson.status(),before)

    def test_active_exercise_help_uses_visible_task_and_preserves_identity(self):
        self.model.outputs=[task(prompt='Как переводится «See you later!»?',
                                 options=['Рад познакомиться!', 'До утра!', 'Увидимся позже!'],
                                 answers=['Увидимся позже!'])]
        with redirect_stdout(StringIO()):
            self.t.exercise_command('create','choice')
        pending=self.t.exercises.pending()
        before=self.t.lesson.status()
        self.model.reply='See you later говорят, когда прощаются и рассчитывают встретиться позже.'
        self.turn('Я не знаю как переводится','exercise_help')
        after=self.t.exercises.pending()
        self.assertEqual(after['id'],pending['id'])
        self.assertEqual(after['hint_used'],1)
        self.assertEqual(self.t.lesson.status(),before)
        self.assertEqual(self.t.exercises.history(),[])
        payload=self.model.structured[-1][1]['active_exercise']
        self.assertEqual(payload['prompt'],pending['prompt'])
        self.assertEqual(payload['options'],pending['options'])
        self.assertNotIn('answers',payload)
        self.assertNotIn('hint',payload)
        self.assertIn('See you later!',self.model.calls[-1][3])
        self.assertIn('Active exercise (visible data)',self.model.calls[-1][3])
        self.assertIsNone(self.t.course_offer)

    def test_chat_fallback_still_sees_active_exercise_without_grading(self):
        self.model.outputs=[task(prompt='Как переводится «Hello!»?')]
        with redirect_stdout(StringIO()):
            self.t.exercise_command('create','choice')
        pending=self.t.exercises.pending()
        self.turn('А что это значит?','chat')
        self.assertIn(pending['prompt'],self.model.calls[-1][3])
        self.assertEqual(self.t.exercises.pending(),pending)
        self.assertEqual(self.t.exercises.history(),[])

    def test_course_explanation_has_full_context(self):
        self.turn('Продолжим урок','course_explain')
        self.assertEqual(self.t.last_metrics['context_scope'],'course')
        self.assertIn('Could you say that again',self.model.calls[-1][3])

    def test_bad_plans_default_to_chat_without_mutating(self):
        for raw in ('not json','{"action":"chat","action":"course_exercise"}',{'action':'unknown'}, {'action':'chat','extra':1},{'action':[]}):
            self.model.outputs.append(raw)
            plan=plan_turn(self.t,'Привет',[])
            self.assertEqual(plan.action,'chat');self.assertTrue(plan.diagnostic)
        self.assertIsNone(self.t.exercises.pending())

    def test_all_visual_schemas_have_only_expected_fields(self):
        for kind, fields in SCHEMAS.items():
            schema=card_schema(kind)
            self.assertEqual(set(schema['required']),set(fields))
            self.assertFalse(schema['additionalProperties'])
        self.assertEqual(card_schema('show_vocabulary')['properties']['entries']['items']['minItems'],2)
