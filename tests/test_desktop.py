import json
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import redirect_stdout
from io import StringIO
import unittest
from ai_tutor.desktop import DesktopSession
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.extraction import Memory
from ai_tutor.tutor.engine import Tutor
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.board import decode, StreamParser
from test_board import StreamingModel, markup
from test_exercise import task

ROOT=Path(__file__).resolve().parents[1]

def review(index=0, verdict="clear", reason="Однозначный ответ."):
    return {"verdict":verdict,"answer_index":index,"reason":reason}

class DesktopTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.storage=Storage(Path(temp.name)/'db');self.addCleanup(self.storage.close)
        self.profile=self.storage.get_or_create_profile('English','en')
        self.llm=StreamingModel();self.k=KnowledgeBase(ROOT/'resources/knowledge');self.c=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        self.events=[]
        def factory(args,storage,profile,config):
            return Tutor(storage,profile,self.llm,None,self.k,Memory(storage,self.llm),curriculum=self.c,play=False,board_enabled=True,adaptive=True)
        self.session=DesktopSession(self.storage,self.events.append,factory)
        self.session.handle({'action':'open','name':'English'})
        self.t=self.session.tutor
    def send(self,**request):
        with redirect_stdout(StringIO()):return self.session.handle(request)
    def vocabulary(self):
        self.llm.output=markup({'type':'show_vocabulary','id':'words1','payload':{'title':'Words','entries':[['Hello','Привет'],['Bye','Пока'],['Please','Пожалуйста']]}})
        return self.send(action='chat',text='Show vocabulary')
    def test_explicit_course_scope_over_transport(self):
        self.llm.output='Готово.'
        before=self.t.lesson.status()
        self.send(action='chat',text='Продолжим')
        self.assertNotIn('Course background',self.llm.calls[-1][3])
        self.send(action='chat',text='Продолжим',scope='course')
        self.assertIn('Course background',self.llm.calls[-1][3])
        self.assertEqual(self.t.lesson.status(),before)
        with self.assertRaises(ValueError):
            self.send(action='chat',text='Продолжим',scope='invalid')

    def test_chat_during_exercise_is_not_answer(self):
        self.llm.outputs=[task(prompt="Выбери приветствие"), review()];self.send(action='exercise')
        pending=self.t.exercises.pending();before=self.t.lesson.status();history=self.t.exercises.history()
        self.llm.output='Explanation. <ui>exercise:choice</ui>'
        state=self.send(action='chat',text='Покажи пять слов')
        self.assertEqual(self.t.exercises.pending(),pending)
        self.assertEqual(self.t.exercises.history(),history)
        self.assertEqual(self.t.lesson.status(),before)
        self.assertEqual(state['history'][-2]['content'],'Покажи пять слов')
        self.assertIn('not an exercise answer',self.llm.calls[-1][3])
        self.assertEqual(''.join(e['text'] for e in self.events if e['event']=='text'),'Explanation. ')
    def test_card_button_no_phrase_required_and_answer_explicit(self):
        self.vocabulary();before=self.t.lesson.status();calls=len(self.llm.extractions)
        state=self.send(action='practice_words',card_id='words1');pending=state['board']['exercise']
        self.assertTrue(pending['practice_only']);self.assertEqual(len(self.llm.extractions),calls)
        with self.assertRaises(ValueError):self.send(action='answer',exercise_id=pending['id']+1,conversation_id=self.t.conversation_id,value='Привет')
        self.send(action='answer',exercise_id=pending['id'],conversation_id=self.t.conversation_id,value='Привет')
        self.assertIsNotNone(self.t.exercises.pending());self.assertEqual(self.t.lesson.status(),before)
        result=next(e['data'] for e in reversed(self.events) if e['event']=='result')
        self.assertEqual(result['vocabulary_observation']['text'],'Hello')
    def test_pending_restored_in_snapshot_and_free_mode(self):
        self.llm.outputs=[task(prompt="Выбери приветствие"), review()];state=self.send(action='exercise');pending=state['board']['exercise']
        state=self.send(action='new');self.assertEqual(state['board']['exercise'],pending)
        state=self.send(action='mode',mode='free');self.assertIsNone(state['board']['exercise'])
        state=self.send(action='mode',mode='study');self.assertEqual(state['board']['exercise'],pending)
    def test_model_can_choose_vocabulary_practice(self):
        self.vocabulary();before=self.t.lesson.status();calls=len(self.llm.extractions)
        self.llm.output='Потренируемся.\n<ui>exercise:words</ui>'
        state=self.send(action='chat',text='Ну а теперь проверим, что запомнил')
        self.assertTrue(state['board']['exercise']['practice_only'])
        self.assertEqual(self.t.lesson.status(),before);self.assertEqual(len(self.llm.extractions),calls)
        expected={'type':'request_exercise','payload':{'kind':'words'}}
        self.assertEqual(decode('exercise:words'),expected)
        p=StreamParser();out=[]
        for char in 'exercise:words':out+=p.feed(char)
        out+=p.finish();self.assertEqual(out,[('command',expected)])
    def test_no_vocab_card_no_fabricated_exercise(self):
        self.llm.output='<ui>exercise:words</ui>'
        state=self.send(action='chat',text='Давай слова')
        self.assertIsNone(state['board']['exercise'])
        with self.assertRaises(ValueError):self.send(action='practice_words',card_id='absent')

    def test_course_offer_does_not_start_unrelated_task(self):
        before=self.t.lesson.status();calls=len(self.llm.extractions)
        self.llm.output='Поговорим о космосе. <ui>exercise:auto</ui>'
        state=self.send(action='chat',text='Давай поговорим о космосе')
        offer=state['board']['course_offer']
        self.assertEqual(offer['block_id'],before['current']['id'])
        self.assertEqual(offer['kind'],'auto')
        self.assertEqual(offer['title'],before['current']['title'])
        self.assertIsNone(self.t.exercises.pending())
        self.assertEqual(self.t.lesson.status(),before)
        self.assertEqual(len(self.llm.extractions),calls)
        state=self.send(action='dismiss_course_offer',conversation_id=offer['conversation_id'],turn_index=offer['turn_index'])
        self.assertIsNone(state['board']['course_offer'])
        with self.assertRaises(ValueError):
            self.send(action='accept_course_offer',conversation_id=offer['conversation_id'],turn_index=offer['turn_index'])

    def test_course_offer_accepts_exact_kind(self):
        self.llm.output='<ui>exercise:choice</ui>'
        state=self.send(action='chat',text='Давай упражнение по уроку')
        offer=state['board']['course_offer']
        self.assertIsNone(state['board']['exercise'])
        self.llm.outputs=[task(prompt='Выбери приветствие'), review()]
        state=self.send(action='accept_course_offer',conversation_id=offer['conversation_id'],turn_index=offer['turn_index'])
        self.assertEqual(state['board']['exercise']['kind'],'choice')
        self.assertIsNone(state['board']['course_offer'])
        self.assertEqual(self.t.lesson.status()['current']['phase'],'practice')
        self.assertEqual(self.llm.extractions[-2]['allowed_kinds'],['choice'])

    def test_course_offer_expires_on_next_turn(self):
        self.llm.output='<ui>exercise:auto</ui>'
        state=self.send(action='chat',text='Потренируемся')
        offer=state['board']['course_offer']
        self.llm.output='Расскажу о планетах.'
        state=self.send(action='chat',text='Поговорим о планетах')
        self.assertIsNone(state['board']['course_offer'])
        with self.assertRaises(ValueError):
            self.send(action='accept_course_offer',conversation_id=offer['conversation_id'],turn_index=offer['turn_index'])
        self.assertIsNone(self.t.exercises.pending())

    def test_localized_generation_uses_russian_prompt_and_retry(self):
        from unittest.mock import patch
        bad=dict(prompt="Someone says: 'Good morning!' What is the best reply?", options=['Good night!','Good morning!','Thanks!'],correct_index=1,hint='Вспомни утреннее приветствие.',criterion='Reply to greeting.')
        good=bad | {'prompt':'Выбери ответ на приветствие «Good morning!».'}
        self.llm.outputs=[bad,good,review(1)]
        with patch.object(self.t.exercises,'_extract',wraps=self.t.exercises._extract) as extract:
            with redirect_stdout(StringIO()): self.t.exercise_command('create','choice')
            prompts=[c.args[0] for c in extract.call_args_list]
        self.assertIn('ОБЯЗАТЕЛЬНО на простом русском языке',prompts[0])
        self.assertNotIn('Use Russian or the target language as appropriate',prompts[0])
        self.assertIn('Предыдущий ответ отклонён',prompts[1])
        self.assertEqual(self.t.exercises.pending()['prompt'],good['prompt'])

    def test_entire_vocabulary_session(self):
        self.vocabulary();before=self.t.lesson.status();calls=len(self.llm.extractions)
        state=self.send(action='practice_words',card_id='words1')
        seen=[]
        for word,translation in [('Hello','Привет'),('Bye','Пока'),('Please','Пожалуйста')]:
            pending=state['board']['exercise'];seen.append(pending['id'])
            self.assertIn(word,pending['prompt'])
            state=self.send(action='answer',exercise_id=pending['id'],conversation_id=self.t.conversation_id,value=translation)
        self.assertEqual(len(set(seen)),3)
        self.assertIsNone(state['board']['exercise'])
        self.assertEqual(state['practice']['status'],'finished')
        self.assertEqual(state['practice']['correct'],3)
        self.assertEqual(self.t.lesson.status(),before)
        self.assertEqual(len(self.llm.extractions),calls)

    def test_practice_skip_and_stop(self):
        self.vocabulary();state=self.send(action='practice_words',card_id='words1')
        pending=state['board']['exercise']
        state=self.send(action='cancel',exercise_id=pending['id'],conversation_id=self.t.conversation_id)
        self.assertEqual(state['practice']['skipped'],1)
        state=self.send(action='stop_practice',exercise_id=state['board']['exercise']['id'],conversation_id=self.t.conversation_id)
        self.assertEqual(state['practice']['status'],'stopped');self.assertIsNone(state['board']['exercise'])

    def test_beginner_instructions_retry(self):
        self.llm.outputs=[task(prompt='Select a greeting'), task(prompt='Выбери приветствие'), review()]
        state=self.send(action='exercise')
        self.assertEqual(state['board']['exercise']['prompt'],'Выбери приветствие')
        self.assertEqual(self.llm.extractions[-1]['level'],'A0')

    def test_beginner_instructions_fail_safely(self):
        self.llm.outputs=[task(prompt='Select a greeting'),task(prompt='Choose a greeting')]
        before=self.t.lesson.status()
        with self.assertRaisesRegex(ValueError,'Russian'):self.send(action='exercise')
        self.assertEqual(self.t.lesson.status(),before);self.assertIsNone(self.t.exercises.pending())

    def test_missing_greeting_rejected_before_review(self):
        bad=task(prompt='Привет! Как ты ответишь на это приветствие?', options=['Good morning!', 'Thanks.', "I'm good, thanks.", 'Could you say that again, please?'], answers=['Good morning!'])
        good=task(prompt='Как ответить на приветствие «Hello!»?',options=['Hi!','Thanks.','Goodbye.'],answers=['Hi!'])
        self.llm.outputs=[bad,good,review()]
        state=self.send(action='exercise')
        self.assertEqual(state['board']['exercise']['prompt'],good['prompt'])
        self.assertIn('Missing original',self.t.exercises.last_generation_errors[0])
        self.assertEqual(set(self.llm.extractions[-1]),{'language','level','prompt','options'})

    def test_ambiguous_choice_rejected(self):
        bad=task(prompt='Как поздороваться с продавцом?',options=['Hi!','Hello!','Bye!'],answers=['Hello!'])
        good=task(prompt='Выбери перевод слова «Hello».',options=['Привет','Спасибо','Пока'],answers=['Привет'])
        self.llm.outputs=[bad,review(-1,'ambiguous','Hi и Hello подходят.'),good,review()]
        state=self.send(action='exercise')
        self.assertEqual(state['board']['exercise']['prompt'],good['prompt'])
        self.assertIn('Choice review rejected',self.t.exercises.last_generation_errors[0])

    def test_disagreeing_reference_rejected_without_progress(self):
        a=task(prompt='Как переводится «Hello»?',options=['Привет','Пока'],answers=['Пока'])
        b=task(prompt='Выбери перевод «Bye».',options=['Пока','Спасибо'],answers=['Спасибо'])
        self.llm.outputs=[a,review(),b,review()]
        before=self.t.lesson.status()
        with self.assertRaisesRegex(ValueError,'Independent answer'):
            self.send(action='exercise')
        self.assertIsNone(self.t.exercises.pending())
        self.assertEqual(self.t.lesson.status(),before)
