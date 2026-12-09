import json
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import redirect_stdout
from io import StringIO
import unittest
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.vocabulary import PersonalVocabulary
from ai_tutor.memory.extraction import Memory
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.lesson import LessonEngine
from ai_tutor.tutor.exercise import ExerciseEngine
from ai_tutor.tutor.engine import Tutor
from test_exercise import Model, task

ROOT=Path(__file__).resolve().parents[1]

class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.db=Storage(Path(tmp.name)/'db');self.addCleanup(self.db.close)
        self.profile=self.db.get_or_create_profile('Alex','en')
        self.es=self.db.get_or_create_profile('Spanish','es')
        self.c=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        self.k=KnowledgeBase(ROOT/'resources/knowledge');self.llm=Model()
        self.lesson=LessonEngine(self.db,self.profile,self.c)
        self.e=ExerciseEngine(self.lesson,self.llm,self.k,adaptive=True)
        self.bid=self.lesson.current().id
        self.vocab=PersonalVocabulary(self.db,self.profile['id'])

    def phase(self):return self.lesson.status()['current']['phase']

    def answer(self,prompt,kind='choice',correct=True,hint=False):
        self.llm.outputs=[task(kind,prompt)]
        item=self.e.create(kind)
        if hint:self.e.hint(item['id'])
        if kind!='choice':
            self.llm.outputs=[dict(result='correct' if correct else 'incorrect',feedback='Feedback',evidence='Hello!')]
        return self.e.submit(item['id'],('1' if correct else '2') if kind=='choice' else 'Hello!')

    def test_auto_stages_and_completion(self):
        self.assertEqual(self.phase(),'intro')
        self.answer('Practice one');self.assertEqual(self.phase(),'practice')
        self.assertEqual(self.e.adaptive.status()['suggested_kind'],'free_response')
        grade=self.answer('Practice two','free_response');self.assertEqual(self.phase(),'check')
        self.assertEqual(grade['lesson_transition']['previous_phase'],'practice')
        self.answer('Check one');self.answer('Check two');self.assertEqual(self.phase(),'check')
        result=self.answer('Check three','translation')
        self.assertTrue(result['readiness']['ready']);self.assertEqual(self.lesson.status()['completed'],1)
        self.assertEqual(self.phase(),'intro');self.assertNotEqual(self.lesson.current().id,self.bid)

    def test_generation_failure_does_not_advance(self):
        self.llm.outputs=[{},{}]
        with self.assertRaises(ValueError):self.e.create('choice')
        self.assertEqual(self.phase(),'intro');self.assertIsNone(self.e.pending())

    def test_hints_errors_and_repeated_choices(self):
        self.answer('Practice one');self.answer('Practice two','free_response',hint=True)
        self.assertEqual(self.phase(),'practice');self.assertEqual(self.e.adaptive.status()['recommendation'],'scaffold')
        self.answer('Practice three',correct=False)
        self.assertEqual(self.e.adaptive.status()['suggested_kind'],'choice')
        self.answer('Practice four');self.answer('Practice five');self.assertEqual(self.phase(),'practice')
        self.answer('Practice six','free_response');self.assertEqual(self.phase(),'check')
        self.answer('Check one');self.answer('Check two','translation',hint=True);self.answer('Check three')
        self.assertEqual(self.phase(),'check');self.assertFalse(self.e.readiness()['ready'])

    def test_card_practice_records_only_recognition(self):
        item=self.e.create_vocabulary_choice([['hello','привет'],['bye','пока'],['thanks','спасибо']])
        result=self.e.submit(item['id'],'привет')
        self.assertTrue(result['practice_only']);self.assertNotIn('lesson_transition',result)
        self.assertEqual(self.phase(),'intro');self.assertEqual(self.lesson.status()['completed'],0)
        rows=self.vocab.list();self.assertEqual(len(rows),1);self.assertEqual(rows[0]['text'],'hello')
        self.assertEqual(rows[0]['skills']['recognition']['latest'],'correct')
        self.assertEqual(rows[0]['skills']['production']['latest'],'unassessed')
        self.assertIsNone(rows[0]['level']);self.assertEqual(self.e.adaptive.status()['independent_streak'],0)
        self.assertEqual(PersonalVocabulary(self.db,self.es['id']).list(),[])
        with self.assertRaises(ValueError):self.e.submit(item['id'],'привет')
        self.assertEqual(len(self.vocab.history(rows[0]['id'])),1)

    def test_card_assisted_and_archived(self):
        saved=self.vocab.add('hello',sense='greeting',translation='привет')
        item=self.e.create_vocabulary_choice([['hello','привет'],['bye','пока']]);self.e.hint(item['id'])
        self.e.submit(item['id'],'привет')
        self.assertEqual(self.vocab.get(saved['id'])['skills']['recognition']['latest'],'partial')
        self.assertEqual(len(self.vocab.list()),1)
        self.vocab.archive(saved['id'])
        item=self.e.create_vocabulary_choice([['hello','привет'],['thanks','спасибо']]);self.e.cancel(item['id'])
        # Force hello to be the candidate in a fresh profile's next test via existing entry.
        self.assertEqual(self.vocab.list(),[])
        self.assertEqual(len(self.vocab.history(saved['id'])),1)

    def test_adaptive_request_and_free_isolation(self):
        t=Tutor(self.db,self.profile,self.llm,None,self.k,Memory(self.db,self.llm),curriculum=self.c,play=False,board_enabled=True,adaptive=True)
        self.assertTrue(t._can_request_exercise())
        self.llm.outputs=[task()];t.exercise_command('create','choice')
        self.assertEqual(self.phase(),'practice');before=self.lesson.status()
        t.switch_mode('free')
        self.assertFalse(t._can_request_exercise())
        with self.assertRaises(ValueError):t.exercise_command('answer','1')
        with redirect_stdout(StringIO()):t.respond('Hello')
        self.assertNotIn('Adaptive evidence',self.llm.calls[-1][3]);self.assertEqual(self.lesson.status(),before)
        t.switch_mode('study');t.exercise_command('answer','1')
        with redirect_stdout(StringIO()):t.respond('Continue')
        self.assertNotIn('Adaptive evidence',self.llm.calls[-1][3])
        with redirect_stdout(StringIO()):t.respond('Continue',scope='course')
        self.assertIn('Adaptive evidence',self.llm.calls[-1][3])

    def test_auto_progress_excludes_audio_skills(self):
        # Select a real audio block by completing its predecessors explicitly in the fixture.
        block=next(b for b in self.c.blocks('en') if b.kind in ('listening','pronunciation'))
        with self.db.conn:
            for b in self.c.blocks('en'):
                if b.id==block.id:break
                self.db.conn.execute("insert into lesson_progress(profile_id,block_id,phase,evidence) values(?,?,'completed','fixture')",(self.profile['id'],b.id))
        self.assertEqual(self.lesson.current().id,block.id)
        self.answer('Audio practice one');self.answer('Audio practice two','free_response')
        self.assertEqual(self.phase(),'practice')
        self.lesson.advance(block.id,'practice')
        self.answer('Audio check one');self.answer('Audio check two');self.answer('Audio check three','translation')
        self.assertEqual(self.phase(),'check');self.assertFalse(self.e.readiness()['ready'])

    def test_auto_board_request(self):
        from test_board import StreamingModel
        model=StreamingModel(); events=[]
        t=Tutor(self.db,self.profile,model,None,self.k,Memory(self.db,model),curriculum=self.c,play=False,board_enabled=True,board_sink=events.append,adaptive=True)
        model.outputs=[task()];model.output='Давай потренируемся. <ui>exercise:auto</ui>'
        with redirect_stdout(StringIO()):t.respond('Начнем урок')
        self.assertIn('exercise:auto',model.calls[-1][0])
        self.assertEqual(self.phase(),'practice');self.assertEqual(events[-1]['type'],'exercise')
        self.assertEqual(t.exercises.pending()['kind'],'choice')
        t.exercise_command('answer','1')
        model.outputs=[task('free_response','Greet a person naturally')];model.output='Теперь самостоятельно. <ui>exercise:auto</ui>'
        with redirect_stdout(StringIO()):t.respond('Дальше')
        self.assertEqual(t.exercises.pending()['kind'],'free_response')

    def test_unframed_auto_board_request_from_real_log(self):
        from test_board import StreamingModel, FakeTTS, markup, note
        model=StreamingModel(); events=[]; tts=FakeTTS()
        t=Tutor(self.db,self.profile,model,tts,self.k,Memory(self.db,model),curriculum=self.c,play=False,board_enabled=True,board_sink=events.append,adaptive=True)
        model.outputs=[task()]
        model.output='Привет! Давай продолжим.\n\n'+markup(note())+'\n\nТеперь попробуй сам.\n\nexercise:auto'
        with redirect_stdout(StringIO()):reply=t.respond('Давай продолжим наш текущий урок. Предложи мне интерактивное упражнение.')
        self.assertEqual([e['type'] for e in events],['show_text','lesson_progress','exercise'])
        self.assertEqual(t.exercises.pending()['kind'],'choice')
        self.assertEqual(self.phase(),'practice')
        self.assertEqual(len(model.extractions),1)
        self.assertNotIn('exercise:auto',reply)
        self.assertTrue(all('exercise:auto' not in x for x in tts.calls))
        self.assertNotIn('exercise:auto',self.db.conn.execute('select assistant_text from turns').fetchone()[0])
        self.assertEqual(t.last_metrics['board_errors'],0)
        self.assertEqual(t.last_metrics['board_commands'],2)

    def test_unframed_request_respects_free_and_disabled_gate(self):
        from test_board import StreamingModel
        model=StreamingModel();events=[]
        t=Tutor(self.db,self.profile,model,None,self.k,Memory(self.db,model),curriculum=self.c,play=False,board_enabled=True,board_sink=events.append,adaptive=True,mode='free')
        model.output='Okay.\nexercise:auto'
        with redirect_stdout(StringIO()):reply=t.respond('Hello')
        self.assertNotIn('exercise:auto',reply)
        self.assertIsNone(t.exercises.pending())
        self.assertEqual(t.last_metrics['board_errors'],1)
        t.switch_mode('study'); t.board_exercises=False;t.refresh_prompt()
        with redirect_stdout(StringIO()):t.respond('Hello')
        self.assertIsNone(t.exercises.pending())
        self.assertEqual(model.extractions,[])
