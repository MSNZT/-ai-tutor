"""Contextual acquisition through existing persisted daily and review engines."""
import json
from datetime import timedelta
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import test_daily as text_base
import test_voice_daily as voice_base
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.vocabulary import PersonalVocabulary
from ai_tutor.tutor.lexical_learning import bank, form, MAX_UNTESTED
from ai_tutor.tutor.exercise import review_norm


class LexicalTests(TestCase):
    setUpClass=classmethod(text_base.DailyTests.setUpClass.__func__)
    setUp=text_base.DailyTests.setUp
    factory=text_base.DailyTests.factory
    open=text_base.DailyTests.open
    send=text_base.DailyTests.send
    answer=text_base.DailyTests.answer
    due=text_base.DailyTests.due

    def entries(self,s):
        return s.daily.lexical._contextual_rows()

    def finish_day(self,s):
        for _ in range(12):
            self.send(s,action='exercise');self.answer(s)
        for a in ('Hi!','Thanks!','Bye!'):self.send(s,action='chat',text=a)
        self.assertEqual(s.daily.state()['phase'],'finished')

    def test_bank_all_levels_and_no_answer_in_cloze(self):
        self.assertEqual(len(bank()),108)
        self.assertEqual({self.curr.get(e['block_id']).level for e in bank()}, {'A0','A1','A2','B1','B2','C1'})
        for e in bank():
            self.assertEqual(e['cloze'].count('___'),1)
            self.assertIn(form(e['text']),form(e['example']))
            self.assertNotIn(form(e['text']),form(e['cloze']))
            for variant in e['variants']:self.assertNotIn(form(variant),form(e['cloze']))

    def test_text_intro_does_not_grade_and_resume_is_idempotent(self):
        s=self.open();self.assertEqual(self.entries(s),[])
        self.finish_day(s)
        rows=self.entries(s);self.assertEqual(len(rows),2)
        self.assertEqual([self.v.get(r['id'])['text'] for r in rows],['Good to see you','Have a nice day'])
        for r in rows:self.assertEqual(self.v.history(r['id']),[])
        message=s.state()['history'][-2]['content']
        self.assertIn('Good to see you, Sam!',message);self.assertIn('Have a nice day',message)
        self.assertEqual(s.state()['history'][-2]['role'],'assistant')
        self.send(s,action='resume');self.assertEqual(len(self.entries(s)),2)
        self.send(s,action='new');self.assertEqual(len(self.entries(s)),2)
        other=Storage(self.path);self.addCleanup(other.close)
        self.assertEqual(len(self.entries(self.open(other))),2)
        self.assertEqual(self.model.structured,[]);self.assertEqual(self.model.calls,[])

    def test_new_card_recognition_before_production_and_context(self):
        s=self.open();self.finish_day(s);original_day=s.daily.today();ids=[r['id'] for r in self.entries(s)]
        s.daily.today=lambda:original_day+timedelta(days=1)
        self.send(s,action='resume');queue=json.loads(s.daily._row()['review_queue'])
        self.assertEqual([(x['vocabulary_id'],x['skill']) for x in queue],[(vid,'recognition') for vid in ids])
        self.assertTrue(all(x['new'] for x in queue))
        pending=s.tutor.exercises.pending();self.assertIn('Good to see you, Sam!',pending['prompt'])
        before=s.tutor.lesson.status()
        self.answer(s);self.answer(s)
        self.assertEqual(s.tutor.lesson.status(),before)
        self.assertEqual(s.daily.state()['reviews']['independent_correct'],2)
        s.daily.today=lambda:original_day+timedelta(days=2)
        self.send(s,action='resume');pending=s.tutor.exercises.pending()
        self.assertEqual(pending['review'],{'vocabulary_id':ids[0],'skill':'production'})
        self.assertIn('Hi, Alex! ___.',pending['prompt']);self.assertNotIn('Good to see you',pending['prompt'])
        self.send(s,action='hint',conversation_id=s.tutor.conversation_id,exercise_id=pending['id'])
        self.answer(s)
        self.assertEqual(self.v.get(ids[0])['skills']['production']['latest'],'partial')
        self.assertEqual(s.daily.state()['reviews']['independent_correct'],0)
        self.answer(s)
        self.assertEqual(self.v.get(ids[1])['learning_state'],'demonstrated')
        self.assertEqual(s.tutor.lesson.status(),before)
        self.assertEqual(self.model.structured,[])

    def test_new_cards_never_displace_due_review_and_archive_respected(self):
        s=self.open();self.finish_day(s);rows=self.entries(s)
        self.v.archive(rows[0]['id']);self.due(5)
        from datetime import date
        s.daily.today=lambda:date.today()+timedelta(days=1)
        self.send(s,action='resume');queue=json.loads(s.daily._row()['review_queue'])
        self.assertEqual(len(queue),5);self.assertTrue(all(not x.get('new') for x in queue))
        self.assertNotIn(rows[0]['id'],[x['vocabulary_id'] for x in queue])
        self.assertEqual(self.v.get(rows[0]['id'])['archived'],1)

    def test_existing_form_not_duplicated_even_if_archived(self):
        known=self.v.add('Good to see you!',translation='Рад видеть');self.v.archive(known['id'])
        s=self.open();self.finish_day(s)
        texts=[self.v.get(r['id'])['text'] for r in self.entries(s)]
        self.assertNotIn('Good to see you',texts);self.assertEqual(len(texts),2)
        self.assertEqual(self.v.get(known['id'])['archived'],1)

    def test_bounded_backlog_and_profile_isolation(self):
        s=self.open();self.finish_day(s)
        # Seed more incomplete contextual records as if several prior days had ended.
        with self.db.conn:
            for i in range(MAX_UNTESTED-2):
                self.db.conn.execute('''insert into personal_vocabulary(profile_id,text,lookup_key,kind,translation,lexicon_id,source_payload)
                    values(?,?,?,'word',?,?,?)''',(self.p['id'],f'old{i}',f'old{i}','старое','contextual.en.old'+str(i),json.dumps({'introduced_day':'2020-01-01'})))
        day=(s.daily.today()+timedelta(days=1)).isoformat()
        self.assertEqual(s.daily.lexical.introduce({'day':day,'block_id':'en.greetings'}),[])
        other=self.open(name='Other');self.assertEqual(self.entries(other),[])
        self.assertEqual(other.daily.state()['reviews']['planned'],0)


class VoiceLexicalTests(TestCase):
    setUpClass=classmethod(voice_base.DailyVoiceTests.setUpClass.__func__)
    setUp=voice_base.DailyVoiceTests.setUp
    factory=voice_base.DailyVoiceTests.factory
    session=voice_base.DailyVoiceTests.session
    send=voice_base.DailyVoiceTests.send
    listen=voice_base.DailyVoiceTests.listen
    answer=voice_base.DailyVoiceTests.answer
    auto=voice_base.DailyVoiceTests.auto
    finish_lesson=voice_base.DailyVoiceTests.finish_lesson

    def test_voice_introduction_and_contextual_recall_next_day(self):
        s=self.session();self.finish_lesson(s)
        for a in ('Hi!','Thanks!','Bye!'):self.auto(s,a)
        self.assertFalse(s.voice.active)
        self.assertIn('Good to see you, Sam!',self.audio.log[-2][1])
        self.assertIn('План занятия завершён',self.audio.log[-1][1])
        old=s.daily.today();s.daily.today=lambda:old+timedelta(days=1)
        self.send(s,action='voice_start',daily_voice=True,confirm=False)
        self.assertEqual(s.voice.activity,'review');self.assertIn('Good to see you, Sam!',self.audio.log[-1][1])
        self.answer(s,automatic=True);self.answer(s,automatic=True)
        self.assertEqual(s.voice.activity,'lesson')
        self.assertEqual(s.daily.state()['reviews']['independent_correct'],2)
        self.assertEqual(self.model.structured,[])
