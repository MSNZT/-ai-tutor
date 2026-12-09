"""Voice controller integration with real course/storage and fake audio/LLM."""
import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from ai_tutor.desktop import DesktopSession
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.extraction import Memory
from ai_tutor.tutor.engine import Tutor
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.voice_learning import spoken_choice
from test_conversation_practice import Model
from test_repetition import Scheduler, Card, Rating

ROOT=Path(__file__).resolve().parents[1]

class FakeAudio:
    def __init__(self):self.log=[];self.next=None;self.fail=False
    def speak(self,text):
        self.log.append(('speak',text))
        if self.fail:raise RuntimeError('audio failed')
    def listen(self):
        self.log.append(('listen',None));return self.next

class VoiceTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.curr=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
        cls.knowledge=KnowledgeBase(ROOT/'resources/knowledge')
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.path=Path(tmp.name)/'db'
        self.db=Storage(self.path);self.addCleanup(self.db.close);self.events=[];self.model=Model();self.audio=FakeAudio()
        p=patch('ai_tutor.memory.repetition.load_fsrs',side_effect=lambda:(Scheduler(),Card,Rating));p.start();self.addCleanup(p.stop)
    def factory(self,args,storage,profile,config):
        return Tutor(storage,profile,self.model,None,self.knowledge,Memory(storage,self.model),curriculum=self.curr,
                     play=False,board_enabled=True,adaptive=True,orchestrator=True,pedagogy=True)
    def session(self,*,voice=True,confirm=True,db=None):
        s=DesktopSession(db or self.db,self.events.append,self.factory,initiative=True,daily=True,voice_factory=lambda t,c:self.audio)
        self.send(s,action='open',name='English',voice=voice,confirm=confirm);return s
    def send(self,s,**request):
        with redirect_stdout(StringIO()):return s.handle(request)
    def listen(self,s,text):
        self.audio.next=text
        return self.send(s,action='voice_listen')
    def answer(self,s,*,automatic=False):
        st=s.state();v=st['voice'];task=st['board']['exercise']
        if v['stage']=='echo':text=v['sample']
        else:
            raw=json.loads(s.tutor.exercises._row(task['id'])['payload'])
            text=str(task['options'].index(raw['answers'][0])+1) if task['kind']=='choice' else raw['answers'][0]
        self.listen(s,text)
        return self.send(s,action='voice_submit',automatic=automatic)
    def test_first_turn_is_spoken_sample_and_not_full_lesson(self):
        s=self.session();st=s.state();self.assertEqual(st['voice']['stage'],'echo');self.assertEqual(st['voice']['sample'],'Hello!')
        self.assertEqual(st['voice']['phase'],'ready');self.assertEqual(self.audio.log[-1],('speak','Hello!'))
        self.assertIn('На следующем уроке нас ждёт тема «Знакомство»',st['history'][0]['content']);self.assertIn('Hello!',st['history'][1]['content']);self.assertNotIn('Bye!',st['history'][1]['content'])
        self.assertNotIn('запланированных повторений',str(st['history']));self.assertTrue(all(m['role']=='assistant' for m in st['history']))
        self.assertEqual(len(self.model.structured),0)
        old=s.tutor.exercises.pending()['id'];st=self.answer(s)
        self.assertEqual(st['voice']['stage'],'exercise');self.assertEqual(st['board']['exercise']['id'],old)
        self.assertIn('Назови номер',self.audio.log[-1][1]);self.assertEqual(s.tutor.exercises.history(),[])
        self.assertEqual(self.db.conn.execute('select count(*) from vocabulary_observations').fetchone()[0],0)
        self.assertEqual(self.db.conn.execute("select count(*) from turns where user_text!='' and initiative_key is null").fetchone()[0],0)
        self.assertIn({'role':'user','content':'Hello!'},st['history'])
        self.assertNotIn('[Input mode: speech]\nHello!',[x['content'] for x in self.db.load_history(s.tutor.conversation_id,for_model=True)])
    def test_full_greeting_and_introduction_voice_blocks(self):
        s=self.session(confirm=False);attempts=0;echoes=0
        for bid,count in [('en.greetings',12),('en.introductions',6)]:
            if bid!='en.greetings':self.send(s,action='voice_start',confirm=False)
            n=0
            while s.voice.active:
                self.assertEqual(s.voice.block,bid)
                if s.voice.stage=='echo':echoes+=1
                else:n+=1
                st=self.answer(s,automatic=True)
                self.assertLessEqual(n,count)
            self.assertEqual(n,count);attempts+=n
            self.assertEqual(st['voice']['phase'],'finished')
            self.assertIn(bid,s.tutor.lesson.completed())
        self.assertEqual((attempts,echoes),(18,6));self.assertEqual(s.tutor.lesson.current().id,'en.numbers')
        self.assertEqual(self.model.structured,[]);self.assertEqual(self.model.calls,[])
        self.assertEqual(len(s.tutor.exercises.history()),18)
    def test_silence_discard_confirmation_and_stop_preserve_pending(self):
        s=self.session(confirm=False);eid=s.tutor.exercises.pending()['id']
        self.assertEqual(self.listen(s,None)['voice']['phase'],'silence')
        self.model.next={'action':'uncertain'}
        st=self.listen(s,'Эм…');self.assertFalse(st['voice']['auto_send'])
        with self.assertRaises(ValueError):self.send(s,action='voice_submit',automatic=True)
        self.send(s,action='voice_discard');self.listen(s,'Hello!');self.send(s,action='voice_stop')
        self.assertIsNone(s.voice.draft);self.assertEqual(s.tutor.exercises.pending()['id'],eid)
        self.assertEqual(s.tutor.exercises.history(),[])
        db=Storage(self.path)
        try:
            s2=self.session(db=db);self.assertEqual(s2.tutor.exercises.pending()['id'],eid)
            self.assertEqual(s2.voice.stage,'echo');self.answer(s2)
            self.assertEqual(s2.voice.stage,'exercise')
        finally:db.close()
    def test_hint_marks_assisted_but_echo_is_ungraded(self):
        s=self.session();self.send(s,action='voice_hint');self.assertEqual(s.tutor.exercises.pending()['hint_used'],0)
        self.send(s,action='voice_skip_echo');self.send(s,action='voice_hint');self.assertEqual(s.tutor.exercises.pending()['hint_used'],1)
        st=self.answer(s);self.assertEqual(s.tutor.exercises.history()[0]['hint_used'],1)
        self.assertEqual(st['board']['exercise']['phase'],'practice')
        self.assertEqual(s.tutor.exercises.pedagogy.status('en.greetings','practice')['objectives'][0]['passed_tasks'],[])
    def test_bad_audio_and_text_mode_isolation(self):
        s=self.session(voice=False);self.assertFalse(s.voice.active);self.assertEqual(self.audio.log,[])
        self.audio.fail=True
        with self.assertRaisesRegex(RuntimeError,'audio failed'):self.send(s,action='voice_start')
        self.assertFalse(s.voice.active);self.assertIsNotNone(s.tutor.exercises.pending());self.assertEqual(s.tutor.exercises.history(),[])
        self.audio.fail=False;self.send(s,action='voice_start')
        with self.assertRaises(ValueError):self.send(s,action='new')
        self.send(s,action='voice_stop');self.send(s,action='new')
    def test_spoken_question_never_grades_the_pending_exercise(self):
        s=self.session();self.send(s,action='voice_skip_echo');eid=s.tutor.exercises.pending()['id']
        self.listen(s,'Что означает Hi?');st=self.send(s,action='voice_ask')
        self.assertEqual(st['voice']['phase'],'ready')
        self.assertEqual(st['board']['exercise']['id'],eid)
        self.assertEqual(st['board']['exercise']['hint_used'],1)
        self.assertEqual(s.tutor.exercises.history(),[])
        self.assertIn('OK',self.audio.log[-1][1])
        self.assertIn('Что означает Hi?',str(st['history']))
        self.assertIn('Приветствия',self.model.calls[-1][3])
        self.assertEqual(self.model.structured,[])
        self.assertNotIn('Что означает Hi?',str(self.db.load_history(s.tutor.conversation_id,for_model=True)))

    def test_questions_during_imitation_keep_same_sample_and_no_grade(self):
        s=self.session();eid=s.tutor.exercises.pending()['id'];sample=s.voice.sample
        self.listen(s,'Почему Hello, а не Hi?');self.send(s,action='voice_ask')
        self.listen(s,'А если я говорю с другом?');st=self.send(s,action='voice_ask')
        self.assertEqual(st['voice']['stage'],'echo');self.assertEqual(st['voice']['sample'],sample)
        self.assertEqual(st['board']['exercise']['id'],eid);self.assertEqual(st['board']['exercise']['hint_used'],0)
        self.assertEqual(s.tutor.exercises.history(),[])
        self.assertIn('Почему Hello, а не Hi?',str(self.model.calls[-1][1]))
        self.assertIn('Hello!',self.model.calls[-1][3]);self.assertEqual(self.model.structured,[])
        self.assertTrue(s.tutor.sync());self.assertEqual(self.model.extractions,[])
        self.answer(s);self.assertIn('Назови номер',self.audio.log[-1][1])

    def test_phase_announcements_and_actual_next_lesson(self):
        s=self.session(confirm=False)
        while s.voice.active:self.answer(s,automatic=True)
        utterances=[text for kind,text in self.audio.log if kind=='speak']
        self.assertEqual(sum('Сегодня научимся' in text for text in utterances),1)
        self.assertEqual(sum('Теперь небольшая самостоятельная проверка' in text for text in utterances),1)
        self.assertEqual(sum('Теперь закрепим это небольшим заданием' in text for text in utterances),4)
        self.assertIn('Знакомство',utterances[-1])
        self.assertEqual(s.tutor.lesson.current().id,'en.introductions')

    def test_edited_transcript_is_text_content_not_pronunciation(self):
        s=self.session();self.listen(s,'Helo');self.send(s,action='voice_submit',text='Hello!')
        r=self.db.conn.execute("select source,user_text from turns where initiative_key like 'voice:echo-done:%'").fetchone()
        self.assertEqual(tuple(r),('text','Hello!'))
        self.assertEqual(s.tutor.exercises.history(),[])

    def test_choice_normalization_is_conservative(self):
        self.assertEqual(spoken_choice('Вариант два.', ['A','B','C']),'2')
        self.assertEqual(spoken_choice('привет', ['Спасибо!','Привет!','Пока!']),'2')
        self.assertIsNone(spoken_choice('one',['two','one','three']))
        self.assertIsNone(spoken_choice('Что значит это слово?',['A','B','C']))
        self.assertIsNone(spoken_choice('семь',['A','B','C']))

    def auto(self,s,text):
        st=self.listen(s,text)
        self.assertTrue(st['voice']['auto_send'],st['voice'])
        return self.send(s,action='voice_submit',automatic=True)

    def test_auto_question_followups_resume_without_grading(self):
        s=self.session(confirm=False);eid=s.voice.exercise_id
        self.auto(s,'Почему Hello, а не Hi?')
        self.auto(s,'А если я говорю с другом?')
        self.assertIn('Почему Hello, а не Hi?',str(self.model.calls[-1][1]))
        self.assertEqual(len(self.model.calls),2)
        self.assertEqual(self.model.structured,[])
        self.auto(s,'Теперь понятно')
        self.assertEqual(self.audio.log[-1],('speak','Hello!'))
        self.assertEqual(s.voice.exercise_id,eid)
        self.assertEqual(s.tutor.exercises.history(),[])
        self.assertEqual(s.tutor.exercises.pending()['hint_used'],0)
        self.auto(s,'Hello!')
        self.auto(s,'Что означает Hi?')
        self.assertEqual(s.voice.exercise_id,eid)
        self.assertEqual(s.tutor.exercises.pending()['hint_used'],1)
        self.assertEqual(s.tutor.exercises.history(),[])
        self.assertEqual(len(self.model.calls),3)
        self.assertEqual(self.model.structured,[])

    def test_auto_repeat_hint_and_stop(self):
        s=self.session(confirm=False);eid=s.voice.exercise_id
        self.auto(s,'Можешь повторить?')
        self.assertEqual(self.audio.log[-1],('speak','Hello!'))
        self.auto(s,'Пропустим повторение')
        self.assertEqual(s.voice.stage,'exercise')
        task=self.audio.log[-1][1]
        self.auto(s,'Повтори вопрос')
        self.assertEqual(self.audio.log[-1],('speak',task))
        self.assertEqual(s.tutor.exercises.pending()['hint_used'],0)
        self.auto(s,'Дай, пожалуйста, подсказку')
        self.assertEqual(s.tutor.exercises.pending()['hint_used'],1)
        self.auto(s,'Давай продолжим')
        self.assertEqual(self.audio.log[-1],('speak',task))
        self.auto(s,'Давай сделаем паузу')
        self.assertFalse(s.voice.active);self.assertEqual(s.tutor.exercises.pending()['id'],eid)
        self.assertEqual(s.tutor.exercises.history(),[])
        self.assertEqual(self.model.calls,[]);self.assertEqual(self.model.structured,[])

    def test_ambiguous_intent_one_bounded_call_and_safe_draft(self):
        s=self.session(confirm=False);eid=s.voice.exercise_id
        self.model.next={'action':'uncertain'}
        st=self.listen(s,'Hi, или как это было?')
        self.assertEqual(st['voice']['intent'],'uncertain');self.assertFalse(st['voice']['auto_send'])
        for _ in range(10):s.state()
        self.assertEqual(len(self.model.structured),1)
        p=self.model.structured[0]
        self.assertEqual(set(p),{'transcript','stage','task','kind','options','sample','last_tutor_utterance'})
        self.assertNotIn('answers',p);self.assertNotIn('history',p)
        with self.assertRaises(ValueError):self.send(s,action='voice_submit',automatic=True)
        self.assertEqual(s.voice.exercise_id,eid);self.assertEqual(s.tutor.exercises.history(),[])
        self.send(s,action='voice_ask');self.assertEqual(s.voice.phase,'ready')
        self.assertEqual(len(self.model.structured),1);self.assertEqual(len(self.model.calls),1)

    def test_unknown_question_routed_to_clarification_once(self):
        s=self.session(confirm=False);eid=s.voice.exercise_id
        self.model.next={'action':'question'}
        self.auto(s,'А с учителем тоже?')
        self.assertEqual(len(self.model.structured),1);self.assertEqual(len(self.model.calls),1)
        self.assertEqual(s.voice.exercise_id,eid);self.assertEqual(s.voice.stage,'echo')
        self.assertEqual(s.tutor.exercises.history(),[])
        self.assertEqual(s.voice.metrics['route_model_calls'],1)

    def test_manual_confirmation_does_not_run_intent_model(self):
        s=self.session(confirm=True)
        st=self.listen(s,'А с учителем тоже?')
        self.assertFalse(st['voice']['auto_send']);self.assertIsNone(st['voice']['intent'])
        self.assertEqual(self.model.structured,[])
        self.send(s,action='voice_ask');self.assertEqual(len(self.model.calls),1)

    def test_novel_production_answer_routed_then_separately_graded(self):
        s=self.session(confirm=False)
        while s.tutor.exercises.pending()['phase']!='check':self.answer(s,automatic=True)
        eid=s.voice.exercise_id;self.assertEqual(s.tutor.exercises.pending()['kind'],'free_response')
        self.model.next={'action':'answer'}
        st=self.listen(s,'Hi there!')
        self.assertTrue(st['voice']['auto_send']);self.assertEqual(st['voice']['intent'],'answer')
        self.assertEqual(len(self.model.structured),1)
        self.model.next={'result':'correct','feedback':'Естественное приветствие.','evidence':'Hi there!'}
        self.send(s,action='voice_submit',automatic=True)
        grade=s.tutor.exercises.history()[0]
        self.assertEqual(grade['id'],eid);self.assertEqual(grade['grade']['result'],'correct')
        self.assertEqual(grade['grade']['method'],'llm');self.assertEqual(len(self.model.structured),2)

    def test_bad_route_output_never_authorizes_command_or_grade(self):
        s=self.session(confirm=False);eid=s.voice.exercise_id
        for reply in ['broken','{"action":"answer","action":"question"}',{'action':'stop'},{'action':'answer','grade':'correct'},{'action':'answer'}]:
            self.model.next=reply
            st=self.listen(s,'Hullo, maybe?')
            self.assertFalse(st['voice']['auto_send']);self.assertEqual(st['voice']['intent'],'uncertain')
            self.assertEqual(s.voice.exercise_id,eid);self.assertEqual(s.tutor.exercises.history(),[])
            self.send(s,action='voice_discard')
        self.assertEqual(len(self.model.structured),5)

    def test_provider_failure_preserves_draft_without_retry(self):
        from ai_tutor.inference.provider import ProviderUnavailable
        s=self.session(confirm=False);eid=s.voice.exercise_id
        with patch.object(self.model,'extract_structured',side_effect=ProviderUnavailable('offline')) as call:
            st=self.listen(s,'Хм, возможно')
            self.assertEqual(call.call_count,1)
        self.assertFalse(st['voice']['auto_send']);self.assertEqual(st['voice']['phase'],'draft')
        self.assertEqual(st['voice']['draft'],'Хм, возможно')
        self.assertEqual(s.voice.metrics['route_diagnostic'],'provider_unavailable')
        self.assertEqual(s.voice.exercise_id,eid);self.assertEqual(s.tutor.exercises.history(),[])
        self.send(s,action='voice_discard');self.auto(s,'Hello!')

    def test_stale_route_and_edited_draft_never_auto_submitted(self):
        s=self.session(confirm=False);eid=s.voice.exercise_id
        self.listen(s,'Hello!')
        with self.assertRaises(ValueError):self.send(s,action='voice_submit',automatic=True,text='Something else')
        s.voice.draft='Why?'
        self.assertFalse(s.state()['voice']['auto_send'])
        with self.assertRaises(ValueError):self.send(s,action='voice_submit',automatic=True)
        self.assertEqual(s.voice.exercise_id,eid);self.assertEqual(s.tutor.exercises.history(),[])
        self.send(s,action='voice_discard')
        self.assertIsNone(s.state()['voice']['intent'])


class VoiceIntentTests(TestCase):
    def test_reference_question_beats_control_or_meta_question(self):
        from ai_tutor.tutor.voice_intent import route_voice
        from unittest.mock import Mock
        model=Mock();pending={'prompt':'Попроси повторить сказанное.','kind':'free_response','options':[]}
        route=route_voice(model,'Could you say that again, please?',pending,stage='exercise',sample=None,exact=True)
        self.assertEqual(route.action,'answer');model.extract_structured.assert_not_called()
        route=route_voice(model,'What does this mean?',pending,stage='exercise',sample=None,exact=True)
        self.assertEqual(route.action,'answer');model.extract_structured.assert_not_called()

    def test_negated_and_quoted_controls_do_not_trigger(self):
        from ai_tutor.tutor.voice_intent import route_voice
        from unittest.mock import Mock
        model=Mock();model.extract_structured.return_value='{"action":"uncertain"}'
        pending={'prompt':'Выбери вариант.','kind':'choice','options':['A','B']}
        for text in ['Не останавливай урок','Что означает stop?','Давай дальше, но я не понял']:
            route=route_voice(model,text,pending,stage='exercise',sample=None,exact=False)
            self.assertIn(route.action,('uncertain','question'))
        self.assertEqual(model.extract_structured.call_count,2)
