"""Persisted daily plan through actual desktop bridge, with fake voice I/O."""
import json
from datetime import timedelta
from unittest import TestCase
import test_voice_learning as base
from ai_tutor.desktop import DesktopSession
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.vocabulary import PersonalVocabulary


class DailyVoiceTests(TestCase):
    setUpClass=classmethod(base.VoiceTests.setUpClass.__func__)
    setUp=base.VoiceTests.setUp
    factory=base.VoiceTests.factory
    send=base.VoiceTests.send
    listen=base.VoiceTests.listen
    answer=base.VoiceTests.answer
    auto=base.VoiceTests.auto

    def session(self,*,voice=True,confirm=False,db=None):
        s=DesktopSession(db or self.db,self.events.append,self.factory,initiative=True,daily=True,voice_factory=lambda t,c:self.audio)
        self.send(s,action='open',name='English',voice=voice,daily_voice=True,confirm=confirm)
        return s

    def due(self,count):
        p=self.db.get_or_create_profile('English','en','A0');v=PersonalVocabulary(self.db,p['id'])
        for i in range(count):
            word=v.add(f'word {i}',translation=f'слово {i}')
            v.observe(word['id'],'recognition','incorrect','ошибка')
        with self.db.conn:
            self.db.conn.execute("update vocabulary_observations set created_at='2020-01-02 00:00:00'")
            self.db.conn.execute("update personal_vocabulary set created_at='2020-01-01 00:00:00'")

    def finish_lesson(self,s):
        for _ in range(40):
            if s.voice.activity!='lesson':return
            self.answer(s,automatic=True)
        self.fail('Lesson did not end')

    def test_full_day_with_reviews_course_dialogue_summary(self):
        self.due(7);s=self.session()
        self.assertEqual(s.voice.activity,'review')
        self.assertIn('Сегодня начнём с повторения: 5 карточек.',self.audio.log[0][1])
        self.assertIn('Скажи перевод',self.audio.log[-1][1])
        for _ in range(5):self.answer(s,automatic=True)
        self.assertEqual(s.voice.activity,'lesson');self.assertEqual(s.voice.stage,'echo')
        self.assertEqual(s.daily.state()['reviews']['independent_correct'],5)
        self.finish_lesson(s)
        self.assertEqual(s.voice.activity,'dialogue');self.assertEqual(s.voice.phase,'ready')
        self.assertEqual(s.tutor.conversation_practice.state()['scenario'],'meet_friend')
        self.assertIsNone(s.tutor.exercises.pending())
        for a in ('Hi!','Thanks!','Bye!'):st=self.auto(s,a)
        self.assertFalse(s.voice.active);self.assertEqual(st['daily']['phase'],'finished')
        self.assertIn('План занятия завершён',self.audio.log[-1][1])
        self.assertEqual(st['daily']['dialogue'],'completed');self.assertEqual(st['reviews']['review_due'],2)
        self.assertEqual(self.model.structured,[]);self.assertEqual(self.model.calls,[])
        self.assertEqual(self.db.conn.execute("select count(*) from turns where practice_session_id is not null and source='speech'").fetchone()[0],3)
        self.assertEqual(self.db.conn.execute('select count(*) from daily_sessions').fetchone()[0],1)

    def test_no_reviews_and_separate_lesson_after_completion(self):
        s=self.session();self.assertEqual(s.voice.activity,'lesson');self.assertEqual(s.daily.state()['reviews']['planned'],0)
        self.assertNotIn('повторения: 0',str(self.audio.log));self.finish_lesson(s)
        for a in ('Hi!','Thanks!','Bye!'):self.auto(s,a)
        with self.assertRaises(ValueError):self.send(s,action='voice_start',daily_voice=True,confirm=False)
        self.send(s,action='voice_start',confirm=False)
        self.assertFalse(s.voice.day_mode);self.assertEqual(s.voice.block,'en.introductions')

    def test_review_question_and_skip_do_not_grade(self):
        self.due(3);s=self.session();eid=s.voice.exercise_id
        self.auto(s,'Почему здесь такое выражение?')
        self.assertEqual(s.voice.exercise_id,eid);self.assertEqual(s.tutor.exercises.pending()['hint_used'],1)
        self.assertEqual(s.daily.state()['reviews']['answered'],0)
        self.auto(s,'Пропустим повторение')
        self.assertEqual(s.voice.activity,'lesson');self.assertEqual(s.daily.state()['reviews']['deferred'],3)
        self.assertEqual(s.daily.state()['reviews']['independent_correct'],0)

    def test_review_and_dialogue_resume_without_duplicate_attempts(self):
        self.due(2);s=self.session();self.answer(s,automatic=True);eid=s.voice.exercise_id
        self.send(s,action='voice_stop')
        other=Storage(self.path);self.addCleanup(other.close)
        s=self.session(db=other);self.assertEqual(s.voice.exercise_id,eid);self.answer(s,automatic=True)
        self.finish_lesson(s);self.auto(s,'Hi!');row=s.tutor.conversation_practice.active()
        self.send(s,action='voice_stop');s=self.session(db=other)
        self.assertEqual(s.voice.activity,'dialogue');self.assertEqual(s.tutor.conversation_practice.active()['id'],row['id'])
        self.assertEqual(s.tutor.conversation_practice.active()['step'],1)
        self.auto(s,'Thanks!');self.auto(s,'Bye!')
        self.assertEqual(s.daily.state()['phase'],'finished')
        self.assertEqual(other.conn.execute('select count(*) from conversation_practice').fetchone()[0],1)

    def test_dialogue_question_and_repeat_preserve_step(self):
        s=self.session();self.finish_lesson(s);eid=s.voice.exercise_id
        self.auto(s,'Можешь повторить?');self.assertEqual(s.voice.exercise_id,eid)
        self.model.next={'outcome':'help','feedback':'Это дружеское приветствие.'}
        self.auto(s,'Что означает Hey?');self.assertEqual(s.voice.exercise_id,eid)
        self.assertTrue(s.tutor.conversation_practice.state()['assisted']);self.assertEqual(len(self.model.structured),1)
        self.auto(s,'Hi!');self.assertEqual(s.tutor.conversation_practice.state()['step'],2)
        row=s.tutor.conversation_practice.active();self.assertEqual(json.loads(row['results'])[0]['result'],'assisted')
        self.assertEqual(len(self.model.structured),1)

    def test_dialogue_manual_question_cannot_advance_even_with_exact_answer(self):
        s=self.session(confirm=False);self.finish_lesson(s);eid=s.voice.exercise_id
        self.model.next={'outcome':'correct','feedback':'OK'}
        self.listen(s,'Hi!');self.send(s,action='voice_ask')
        self.assertEqual(s.voice.exercise_id,eid);self.assertTrue(s.tutor.conversation_practice.state()['assisted'])
        self.assertEqual(len(self.model.structured),1)

    def test_midnight_preserves_unfinished_lesson_and_no_new_day_plan(self):
        s=self.session();old=s.daily.today();self.assertEqual(s.voice.stage,'echo')
        self.answer(s,automatic=True);s.daily.today=lambda:old+timedelta(days=1)
        self.answer(s,automatic=True)
        self.assertFalse(s.voice.active);self.assertEqual(self.db.conn.execute('select count(*) from daily_sessions').fetchone()[0],1)
        self.assertEqual(len(s.tutor.exercises.history()),1)

    def test_text_to_voice_preserves_daily_pending(self):
        self.due(2);s=self.session(voice=False);eid=s.tutor.exercises.pending()['id']
        self.send(s,action='voice_start',daily_voice=True,confirm=False)
        self.assertEqual(s.voice.exercise_id,eid);self.answer(s,automatic=True)
        self.send(s,action='voice_stop');self.assertEqual(s.daily.state()['reviews']['answered'],1)
        task=s.tutor.exercises.pending();raw=json.loads(s.tutor.exercises._row(task['id'])['payload'])
        st=self.send(s,action='answer',conversation_id=s.tutor.conversation_id,exercise_id=task['id'],value=raw['answers'][0])
        self.assertEqual(st['daily']['phase'],'lesson')

    def test_next_day_resumes_attached_dialogue_and_finishes_old_plan(self):
        s=self.session();self.finish_lesson(s);self.auto(s,'Hi!');old=s.daily.today()
        self.send(s,action='voice_stop');s.daily.today=lambda:old+timedelta(days=1)
        st=self.send(s,action='voice_start',daily_voice=True,confirm=False)
        self.assertEqual(st['daily']['day'],old.isoformat())
        self.assertEqual(st['conversation_practice']['step'],2)
        self.auto(s,'Thanks!');self.auto(s,'Bye!')
        self.assertFalse(s.voice.active);self.assertEqual(s.daily.state(day=old.isoformat())['phase'],'finished')
        self.assertIsNone(s.daily.state())
        st=self.send(s,action='voice_start',daily_voice=True,confirm=False)
        self.assertEqual(st['daily']['day'],(old+timedelta(days=1)).isoformat())
        self.assertEqual(st['daily']['block_id'],'en.introductions')

    def test_novel_dialogue_answer_uses_single_model_call_and_preserves_draft_on_failure(self):
        from ai_tutor.inference.provider import ProviderUnavailable
        from unittest.mock import patch
        s=self.session();self.finish_lesson(s);eid=s.voice.exercise_id
        st=self.listen(s,'Hi there, mate!');self.assertTrue(st['voice']['auto_send']);self.assertEqual(self.model.structured,[])
        with patch.object(self.model,'extract_structured',side_effect=ProviderUnavailable('offline')) as call:
            with self.assertRaises(ProviderUnavailable):self.send(s,action='voice_submit',automatic=True)
            self.assertEqual(call.call_count,1)
        self.assertEqual(s.voice.exercise_id,eid);self.assertEqual(s.voice.draft,'Hi there, mate!')
        self.assertFalse(s.state()['voice']['auto_send'])
        self.model.next={'outcome':'correct','feedback':'Hi there!'}
        self.send(s,action='voice_submit');self.assertEqual(s.tutor.conversation_practice.state()['step'],2)
        self.assertEqual(len(self.model.structured),1)

    def test_skip_pending_review_from_previous_day_does_not_restart_review_queue(self):
        self.due(3);s=self.session();old=s.daily.today();eid=s.voice.exercise_id
        self.send(s,action='voice_stop');s.daily.today=lambda:old+timedelta(days=1)
        self.send(s,action='voice_start',daily_voice=True,confirm=False)
        self.assertEqual(s.voice.exercise_id,eid);self.auto(s,'Пропустим повторение')
        self.assertEqual(s.voice.activity,'lesson');self.assertEqual(s.daily.state()['reviews']['answered'],0)
        self.assertEqual(s.daily.state()['reviews']['deferred'],3)
