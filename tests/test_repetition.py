"""Integration tests use a deterministic backend double; real FSRS smoke is separate."""
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.vocabulary import PersonalVocabulary
from ai_tutor.memory.repetition import Repetition
from ai_tutor.tutor.exercise import ExerciseEngine
from ai_tutor.tutor.lesson import LessonEngine
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.engine import Tutor
from ai_tutor.memory.extraction import Memory
from test_exercise import Model

ROOT=Path(__file__).resolve().parents[1]
class Rating(Enum):
    Again=1
    Good=3

class Card:
    def __init__(self,card_id,due):
        self.card_id,self.due=card_id,due
        self.state=SimpleNamespace(name='Learning')

class Scheduler:
    def review_card(self,card,rating,review_datetime):
        card.due=review_datetime+timedelta(days=1 if rating==Rating.Good else 0,minutes=1 if rating==Rating.Again else 0)
        card.state=SimpleNamespace(name='Review' if rating==Rating.Good else 'Learning')
        return card,None
    def get_card_retrievability(self,card,now):return .9

class RepetitionTests(TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'db';self.db=Storage(self.path);self.addCleanup(self.db.close)
        self.p=self.db.get_or_create_profile('en','en');self.other=self.db.get_or_create_profile('es','es')
        self.v=PersonalVocabulary(self.db,self.p['id']);self.vo=PersonalVocabulary(self.db,self.other['id'])
        self.c=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge');self.k=KnowledgeBase(ROOT/'resources/knowledge');self.model=Model()
        self.lesson=LessonEngine(self.db,self.p,self.c);self.e=ExerciseEngine(self.lesson,self.model,self.k,adaptive=True)
        mock=patch('ai_tutor.memory.repetition.load_fsrs',side_effect=lambda:(Scheduler(),Card,Rating));mock.start();self.addCleanup(mock.stop)
        self.r=Repetition(self.db.conn,self.p['id'])

    def test_new_cards_isolation_and_archive(self):
        a=self.v.add('hello',translation='привет');self.v.add('unknown');self.vo.add('hola',translation='привет')
        self.assertEqual(self.r.status()['total_cards'],2)
        self.assertEqual([x['skill'] for x in self.r.cards()],['recognition','production'])
        self.v.archive(a['id']);self.assertEqual(self.r.status()['due'],0)
        self.v.archive(a['id'],False);self.assertEqual(self.r.status()['due'],2)

    def test_old_observation_replay_and_separate_skills(self):
        a=self.v.add('hello',translation='привет');self.v.observe(a['id'],'recognition','correct','привет')
        cards={c['skill']:c for c in self.r.cards()}
        self.assertFalse(cards['recognition']['due']);self.assertEqual(cards['recognition']['reviews'],1)
        self.assertTrue(cards['production']['due']);self.assertEqual(cards['production']['reviews'],0)
        other=Storage(self.path)
        try:self.assertEqual(Repetition(other.conn,self.p['id']).cards(),self.r.cards())
        finally:other.close()

    def test_review_exact_answer_does_not_change_course(self):
        a=self.v.add('hello',translation='привет');before=self.lesson.status()
        item=self.e.create_review();self.assertEqual(item['review']['skill'],'recognition');self.assertNotIn('answers',item)
        grade=self.e.submit(item['id'],'Привет!');self.assertEqual(grade['result'],'correct')
        self.assertEqual(grade['vocabulary_observation']['skill'],'recognition');self.assertEqual(self.lesson.status(),before)
        self.assertEqual(self.model.extractions,[])
        item=self.e.create_review();self.assertEqual(item['review']['skill'],'production')
        self.assertEqual(self.e.submit(item['id'],'Hello!')['result'],'correct')
        self.assertEqual(self.r.status()['due'],0);self.assertEqual(len(self.v.history(a['id'])),2)
        with self.assertRaises(ValueError):self.e.submit(item['id'],'Hello!')

    def test_hint_is_not_recall_and_cancel_does_not_grade(self):
        a=self.v.add('hello',translation='привет');item=self.e.create_review();self.e.cancel(item['id']);self.assertEqual(self.v.history(a['id']),[])
        item=self.e.create_review();self.e.hint(item['id']);grade=self.e.submit(item['id'],'привет')
        self.assertEqual(grade['vocabulary_observation']['result'],'partial')
        rec=next(c for c in self.r.cards() if c['skill']=='recognition');self.assertEqual(rec['state'],'learning')
        self.assertTrue(self.r.cards(datetime.now(timezone.utc)+timedelta(minutes=2))[0]['due'])

    def test_synonym_does_not_establish_production(self):
        a=self.v.add('hello',translation='привет');self.v.observe(a['id'],'recognition','correct','привет');item=self.e.create_review()
        self.model.outputs=[{'result':'correct','feedback':'Correct synonym','evidence':'Hi'}]
        grade=self.e.submit(item['id'],'Hi');self.assertEqual(grade['result'],'ungraded');self.assertEqual(len(self.v.history(a['id'])),1)

    def test_archived_review_cannot_be_submitted(self):
        a=self.v.add('hello',translation='привет');item=self.e.create_review();self.v.archive(a['id'])
        with self.assertRaises(ValueError):self.e.submit(item['id'],'привет')
        self.e.cancel(item['id']);self.assertEqual(self.v.history(a['id']),[])

    def test_pending_and_free_mode(self):
        self.v.add('hello',translation='привет');events=[]
        t=Tutor(self.db,self.p,self.model,None,self.k,Memory(self.db,self.model),curriculum=self.c,play=False,board_enabled=True,board_sink=events.append,adaptive=True)
        item=t.exercise_command('review');self.assertEqual(events[-1]['type'],'exercise');self.assertEqual(t.exercise_command('reviews')['due'],2)
        with self.assertRaises(ValueError):t.exercise_command('review')
        t.switch_mode('free')
        with self.assertRaises(ValueError):t.exercise_command('review')
        with self.assertRaises(ValueError):t.exercise_command('answer','привет')
        t.switch_mode('study');t.exercise_command('answer','привет');self.assertEqual(events[-1]['type'],'exercise_result')

    def test_spanish_and_distinct_senses(self):
        self.vo.add('banco',translation='банк',sense='finance');self.vo.add('banco',translation='скамья',sense='seat')
        e=ExerciseEngine(LessonEngine(self.db,self.other,self.c),self.model,self.k,adaptive=True)
        self.assertEqual(e.reviews()['total_cards'],4);item=e.create_review();self.assertIn('banco',item['prompt'])
        e.submit(item['id'],'банк');item=e.create_review();self.assertIn('испанском',item['prompt'])

    def test_known_other_sense_is_ungraded_and_can_choose_another_due_card(self):
        a=self.v.add('bank',translation='банк',sense='finance');b=self.v.add('bank',translation='берег',sense='river')
        item=self.e.create_review(f'{a["id"]} recognition')
        self.assertEqual(self.e.submit(item['id'],'берег')['result'],'ungraded')
        self.assertEqual(self.v.history(a['id']),[]);self.assertEqual(self.model.extractions,[])
        item=self.e.create_review(f'{b["id"]} recognition')
        self.assertEqual(self.e.submit(item['id'],'берег')['result'],'correct')
        with self.assertRaises(ValueError):self.e.create_review(f'{b["id"]} recognition')

    def test_board_practice_feeds_schedule(self):
        item=self.e.create_vocabulary_choice([('hello','привет'),('thanks','спасибо')])
        grade=self.e.submit(item['id'],'привет')
        vid=grade['vocabulary_observation']['id']
        cards={c['skill']:c for c in self.r.cards() if c['vocabulary_id']==vid}
        self.assertEqual(cards['recognition']['reviews'],1)
        self.assertEqual(cards['production']['reviews'],0)
        self.assertFalse(cards['recognition']['due']);self.assertTrue(cards['production']['due'])
