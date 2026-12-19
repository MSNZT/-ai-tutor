"""Voice-loop integration tests without MLX, hardware or external APIs."""
import sqlite3
import unittest
from types import SimpleNamespace

from ai_tutor.tutor.oral_evidence import OralEvidence
from ai_tutor.tutor.session_v2 import TutorSessionV2,GOALS
from ai_tutor.tutor.voice_loop_v2 import run_voice_session
from test_session_journey_v2 import FaultProvider


class FakeVoice:
    def __init__(self,inputs=(),fail_speak=None,fail_listen=None):
        self.inputs=iter(inputs)
        self.events=[]
        self.speaks=0
        self.listens=0
        self.fail_speak=fail_speak
        self.fail_listen=fail_listen
    def speak(self,text):
        self.speaks+=1
        self.events.append(('speak',text))
        if self.speaks==self.fail_speak:
            raise RuntimeError('speaker disconnected')
        self.events.append(('played',text))
    def listen(self):
        self.listens+=1
        self.events.append(('listen',None))
        if self.listens==self.fail_listen:
            raise RuntimeError('microphone disconnected')
        value=next(self.inputs,None)
        if isinstance(value,BaseException):
            raise value
        return value


class VoiceLoopTests(unittest.TestCase):
    def setUp(self):
        self.conn=sqlite3.connect(':memory:')
        self.addCleanup(self.conn.close)
        self.conn.row_factory=sqlite3.Row
        self.conn.execute('pragma foreign_keys=on')
        self.conn.execute('create table profiles(id integer primary key,target_language text)')
        self.conn.execute("insert into profiles values(1,'en')")
        self.conn.commit()
        self.e=OralEvidence(SimpleNamespace(conn=self.conn),1)
        self.model=FaultProvider()
        self.s=TutorSessionV2(self.e,self.model,max_turns=3)
        self.messages=[]
    def run_loop(self,io,choices=(),confirm=True,**kwargs):
        iterator=iter(choices)
        def read(prompt):
            value=next(iterator)
            if isinstance(value,BaseException):
                raise value
            return value
        result=run_voice_session(self.s,io,confirm=confirm,read=read,
                                 write=lambda *args:self.messages.append(' '.join(map(str,args))),**kwargs)
        self.assertTrue(self.s.closed)
        row=self.conn.execute('select closed_at from v2_oral_sessions where id=?',(self.s.session,)).fetchone()
        self.assertIsNotNone(row[0])
        return result
    def assessments(self):
        return self.conn.execute("select count(*) from v2_oral_observations where result!='exposure'").fetchone()[0]

    def test_intro_interrupted_before_delivery(self):
        io=FakeVoice(fail_speak=2)
        result=self.run_loop(io)
        self.assertEqual(result['reason'],'audio_error')
        self.assertEqual(io.listens,0)
        self.assertFalse(self.e.status(GOALS[0],'listening')['introduced'])
        self.assertEqual(self.assessments(),0)
        self.assertEqual(len(self.model.calls),0)

    def test_task_playback_failure_no_listen_or_assessment(self):
        io=FakeVoice(fail_speak=4) # greeting, introduction, scene, audio
        result=self.run_loop(io)
        self.assertEqual(result['reason'],'audio_error')
        self.assertTrue(self.e.status(GOALS[0],'listening')['introduced'])
        self.assertFalse(self.s.delivered)
        self.assertEqual(io.listens,0)
        self.assertEqual(self.assessments(),0)

    def test_mic_failure_after_successful_playback(self):
        io=FakeVoice(fail_listen=1)
        result=self.run_loop(io)
        self.assertEqual(result['reason'],'audio_error')
        self.assertTrue(self.s.delivered)
        self.assertEqual(self.assessments(),0)
        self.assertEqual(io.events[-2][0],'played')
        self.assertEqual(io.events[-1][0],'listen')

    def test_feedback_failure_does_not_erase_committed_answer(self):
        io=FakeVoice(['Привет'],fail_speak=5)
        result=self.run_loop(io,[''])
        self.assertEqual(result['reason'],'audio_error')
        self.assertEqual(self.assessments(),1)
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],1)
        self.assertEqual(io.listens,1)

    def test_rejected_transcripts_never_reach_provider(self):
        io=FakeVoice(['Hello']*5)
        result=self.run_loop(io,['n']*5)
        self.assertEqual(result['reason'],'recognition_rejected')
        self.assertEqual(io.listens,5)
        self.assertEqual(self.assessments(),0)
        self.assertEqual(len(self.model.calls),0)

    def test_empty_and_whitespace_transcripts_stop_without_grade(self):
        io=FakeVoice([None,' ','\t',None,''])
        result=self.run_loop(io)
        self.assertEqual(result['reason'],'silence')
        self.assertEqual(io.listens,5)
        self.assertEqual(len(self.model.calls),0)
        self.assertEqual(self.assessments(),0)

    def test_bad_transcript_type_stops_as_audio_error(self):
        io=FakeVoice([123])
        self.assertEqual(self.run_loop(io)['reason'],'audio_error')
        self.assertEqual(self.assessments(),0)

    def test_malformed_model_responses_have_bounded_retry(self):
        self.model.fault='malformed'
        io=FakeVoice(['Привет']*3)
        result=self.run_loop(io,['']*3)
        self.assertEqual(result['reason'],'invalid_responses')
        self.assertEqual(io.listens,3)
        self.assertEqual(self.assessments(),0)
        self.assertEqual(result['turn_count'],0)

    def test_provider_unavailable_stops_without_retry(self):
        self.model.fault='unavailable'
        io=FakeVoice(['Привет'])
        result=self.run_loop(io,[''])
        self.assertEqual(result['reason'],'provider_unavailable')
        self.assertEqual(io.listens,1)
        self.assertEqual(self.assessments(),0)

    def test_pause_then_resume_same_task_and_stop(self):
        io=FakeVoice(['/pause','Привет','/stop'])
        result=self.run_loop(io,['','','',''])
        self.assertEqual(result['reason'],'learner_stop')
        self.assertEqual(io.listens,3)
        self.assertEqual(self.assessments(),1)
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],1)
        self.assertEqual(len(self.model.calls),1)
        listens=[i for i,(kind,_) in enumerate(io.events) if kind=='listen']
        self.assertIn(('played','Hi!'),io.events[:listens[0]])
        self.assertNotIn(('speak','Hi!'),io.events[listens[0]+1:listens[1]])
        # The next independent task may legitimately use the same word.
        self.assertEqual(self.model.calls[0]['heard_utterance'],'Hi!')

    def test_eof_during_confirmation_preserves_ungraded_state(self):
        io=FakeVoice(['Привет'])
        result=self.run_loop(io,[EOFError()])
        self.assertEqual(result['reason'],'interrupted')
        self.assertEqual(self.assessments(),0)

    def test_keyboard_interrupt_during_recording(self):
        io=FakeVoice([KeyboardInterrupt()])
        result=self.run_loop(io)
        self.assertEqual(result['reason'],'interrupted')
        self.assertEqual(self.assessments(),0)

    def test_no_confirm_demo_is_not_independent(self):
        io=FakeVoice(['Привет'])
        result=self.run_loop(io,confirm=False)
        self.assertEqual(result['reason'],'demo')
        self.assertEqual(self.assessments(),1)
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],0)

    def test_deadline_checked_even_when_task_active(self):
        times=iter((0,0,0,0,61))
        # Clock can advance after a silent recording; no further recording
        # should begin after the session deadline.
        io=FakeVoice([None])
        result=self.run_loop(io,minutes=1,clock=lambda:next(times,61))
        self.assertEqual(result['reason'],'time_limit')
        self.assertLessEqual(io.listens,1)
        self.assertEqual(self.assessments(),0)

    def test_complete_core_respects_turn_limit_and_half_duplex(self):
        io=FakeVoice(['Привет','Hello','My name is Alex'])
        result=self.run_loop(io,['']*3)
        self.assertEqual(result['reason'],'complete')
        self.assertEqual(result['turn_count'],3)
        self.assertEqual(self.assessments(),3)
        pending=False
        for kind,_ in io.events:
            if kind=='speak':
                self.assertFalse(pending)
                pending=True
            elif kind=='played':
                self.assertTrue(pending)
                pending=False
            else:
                self.assertFalse(pending)
        self.assertFalse(pending)


if __name__=='__main__':
    unittest.main()


class StructuredCloudRetryTests(unittest.TestCase):
    def make_provider(self, outcomes, **config):
        import json
        from io import BytesIO
        from dataclasses import replace
        from ai_tutor.config import Config
        from ai_tutor.inference.deepseek import DeepSeek
        calls = []
        outcomes = iter(outcomes)
        def opener(request, timeout):
            calls.append(request.data)
            outcome = next(outcomes)
            if isinstance(outcome, BaseException):
                raise outcome
            return BytesIO(json.dumps({
                'choices': [{'message': {'content': '{"action":"chat"}'}, 'finish_reason':'stop'}],
                'usage': {'prompt_tokens':100, 'completion_tokens':20}
            }).encode())
        provider = DeepSeek(replace(Config(),provider='deepseek',**config),api_key='test-key',opener=opener)
        provider.structured_retries = 1
        return provider, calls

    def test_timeout_retry_preserves_payload_and_accounts_both_attempts(self):
        from unittest.mock import patch
        provider, calls = self.make_provider([TimeoutError(), True])
        events = []
        provider.on_retry = lambda: events.append('retry')
        with patch('ai_tutor.inference.deepseek.sleep'):
            self.assertEqual(provider.extract('teacher','answer'),'{"action":"chat"}')
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[0],calls[1])
        self.assertEqual(events,['retry'])
        self.assertEqual(provider.usage_snapshot()['requests'],2)
        self.assertEqual(provider.usage_snapshot()['unknown_requests'],1)

    def test_second_timeout_is_terminal(self):
        from unittest.mock import patch
        from ai_tutor.inference.deepseek import CloudTransportError
        provider, calls = self.make_provider([TimeoutError(),TimeoutError()])
        with patch('ai_tutor.inference.deepseek.sleep'):
            with self.assertRaises(CloudTransportError) as caught:
                provider.extract('teacher','answer')
        self.assertEqual(caught.exception.kind,'timeout')
        self.assertEqual(caught.exception.phase,'connect_or_headers')
        self.assertEqual(len(calls),2)

    def test_auth_failure_is_not_retried(self):
        from io import BytesIO
        from urllib.error import HTTPError
        from ai_tutor.inference.deepseek import CloudTransportError, ENDPOINT
        provider, calls = self.make_provider([HTTPError(ENDPOINT,401,'private',{},BytesIO())])
        with self.assertRaises(CloudTransportError) as caught:
            provider.extract('teacher','answer')
        self.assertFalse(caught.exception.retryable)
        self.assertEqual(len(calls),1)

    def test_retry_after_is_respected_within_bound(self):
        from io import BytesIO
        from urllib.error import HTTPError
        from unittest.mock import patch
        from ai_tutor.inference.deepseek import ENDPOINT
        provider, calls = self.make_provider([HTTPError(ENDPOINT,429,'busy',{'Retry-After':'2'},BytesIO()), True])
        with patch('ai_tutor.inference.deepseek.sleep') as wait:
            provider.extract('teacher','answer')
        wait.assert_called_once_with(2.)
        self.assertEqual(len(calls),2)


class NativeV2AdapterTests(unittest.TestCase):
    def setUp(self):
        from ai_tutor.tutor.desktop_v2 import V2DesktopSession
        self.conn = sqlite3.connect(':memory:')
        self.addCleanup(self.conn.close)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('pragma foreign_keys=on')
        self.conn.execute('create table profiles(id integer primary key,target_language text)')
        self.conn.execute("insert into profiles values(1,'en')")
        self.conn.commit()
        self.e = OralEvidence(SimpleNamespace(conn=self.conn),1)
        self.model = FaultProvider()
        self.s = TutorSessionV2(self.e,self.model,max_turns=3)
        self.io = FakeVoice(['Привет'])
        self.events = []
        self.v = V2DesktopSession(self.s,self.io,self.events.append)
        self.addCleanup(self.v.finish)

    def action(self, action, **data):
        self.v.handle({'action':action,'task_id':self.v.visible_task,**data})

    def count(self):
        return self.conn.execute("select count(*) from v2_oral_observations where result!='exposure'").fetchone()[0]

    def test_delivery_confirmation_and_hidden_listening_transcript(self):
        self.v.start()
        self.assertEqual(self.v.phase,'ready')
        self.assertTrue(self.s.delivered)
        self.assertEqual(self.count(),0)
        self.assertEqual(self.v.state()['transcript'],'')
        self.assertNotIn('audio',self.v.state()['session']['task'])
        self.assertNotIn('answer',self.v.state()['session']['task'])
        self.action('v2_listen')
        self.assertEqual(self.v.phase,'draft')
        self.assertEqual(self.v.draft,'Привет')
        self.assertEqual(self.count(),0)
        self.action('v2_submit',text='Привет')
        self.assertEqual(self.count(),1)
        self.assertEqual(self.s.turn_count,1)
        self.assertFalse(self.v.pending)

    def test_provider_failure_manual_retry_keeps_turn_and_task(self):
        from ai_tutor.inference.deepseek import CloudTransportError
        original = self.model.extract_structured
        payloads = []
        def flaky(system,user,schema):
            payloads.append(user)
            if len(payloads)==1:
                raise CloudTransportError('timeout',kind='timeout',phase='read_body',retryable=True)
            return original(system,user,schema)
        self.model.extract_structured = flaky
        self.v.start()
        task = self.v.visible_task
        self.action('v2_listen')
        self.action('v2_submit')
        self.assertEqual(self.v.phase,'failed')
        self.assertEqual(self.v.draft,'Привет')
        self.assertEqual(self.s.task.id,task)
        self.assertEqual(self.count(),0)
        self.assertEqual(self.s.turn_count,0)
        self.action('v2_retry')
        self.assertEqual(payloads[0],payloads[1])
        self.assertEqual(self.count(),1)
        self.assertEqual(self.s.turn_count,1)
        self.assertEqual(self.io.listens,1)
        self.assertIsNone(self.v.pending)
        with self.assertRaises(ValueError):
            self.action('v2_retry',task_id=task)
        self.assertEqual(self.count(),1)

    def test_question_keeps_same_task_and_marks_support(self):
        self.v.start()
        task = self.s.task
        self.action('v2_submit',text='/help')
        self.assertEqual(self.s.task.id,task.id)
        self.assertEqual(self.count(),0)
        self.assertEqual(self.s.support,'hint')

    def test_pause_resume_preserves_unconfirmed_transcript(self):
        self.v.start()
        task = self.s.task.id
        self.action('v2_listen')
        self.action('v2_pause')
        self.assertEqual(self.v.phase,'paused')
        self.action('v2_resume')
        self.assertEqual(self.v.phase,'draft')
        self.assertEqual(self.v.draft,'Привет')
        self.assertEqual(self.s.task.id,task)
        self.assertEqual(self.count(),0)

    def test_edited_transcript_is_text_not_speech(self):
        import json
        original = self.model.extract_structured
        sources = []
        def capture(system,user,schema):
            sources.append(json.loads(user)['source'])
            return original(system,user,schema)
        self.model.extract_structured = capture
        self.v.start()
        self.action('v2_listen')
        self.action('v2_submit',text='Это приветствие')
        self.assertEqual(sources,['text'])

    def test_transcript_reveal_marks_support_before_display(self):
        self.v.start()
        task = self.s.task
        self.action('v2_transcript')
        self.assertEqual(self.v.transcript,task.audio)
        self.assertEqual(self.s.support,'transcript')
        self.assertEqual(self.e.recent_assistance(task.goal,task.kind,task.context),'transcript')
        self.assertEqual(self.count(),0)

    def test_audio_error_after_assessment_does_not_repeat_write(self):
        self.v.start()
        self.action('v2_listen')
        self.io.fail_speak = self.io.speaks+1
        self.action('v2_submit')
        self.assertEqual(self.v.phase,'audio_failed')
        self.assertTrue(self.v.active)
        self.assertEqual(self.count(),1)
        self.assertFalse(self.s.closed)
        self.assertEqual(len(self.model.calls),1)
        self.action('v2_audio_retry')
        self.assertEqual(self.v.phase,'ready')
        self.assertEqual(self.count(),1)
        self.assertEqual(len(self.model.calls),1)
        self.assertEqual(self.io.listens,1)

    def test_interrupted_task_audio_must_finish_before_listen(self):
        self.io.fail_speak=4
        self.v.start()
        self.assertEqual(self.v.phase,'audio_failed')
        self.assertFalse(self.s.delivered)
        with self.assertRaises(ValueError):
            self.action('v2_listen')
        self.assertEqual(self.io.listens,0)
        self.action('v2_audio_retry')
        self.assertEqual(self.v.phase,'ready')
        self.assertTrue(self.s.delivered)
        self.assertEqual(self.count(),0)

    def test_auto_accept_persists_provenance(self):
        self.v.auto_accept=True
        self.io.last_auto_acceptable=True
        self.v.start()
        self.action('v2_listen')
        self.assertEqual(self.v.phase,'ready')
        self.assertEqual(self.count(),1)
        row=self.conn.execute("select transcript_acceptance from v2_oral_observations where result!='exposure'").fetchone()
        self.assertEqual(row[0],'automatic')

    def test_uncertain_auto_accept_requires_confirmation(self):
        self.v.auto_accept=True
        self.io.last_auto_acceptable=False
        self.v.start()
        self.action('v2_listen')
        self.assertEqual(self.v.phase,'draft')
        self.assertEqual(len(self.model.calls),0)
        self.action('v2_submit')
        row=self.conn.execute("select transcript_acceptance from v2_oral_observations where result!='exposure'").fetchone()
        self.assertEqual(row[0],'manual')

    def test_record_again_does_not_send_rejected_text(self):
        self.io.inputs=iter(['Wrong transcript','Привет'])
        self.v.start()
        task=self.s.task.id
        self.action('v2_listen')
        self.action('v2_discard')
        self.assertEqual(self.s.task.id,task)
        self.assertEqual(len(self.model.calls),0)
        self.action('v2_listen')
        self.action('v2_submit')
        self.assertEqual(len(self.model.calls),1)
        self.assertEqual(self.count(),1)

    def test_microphone_recovery_keeps_same_task(self):
        self.io.fail_listen=1
        self.v.start()
        task=self.s.task.id
        self.action('v2_listen')
        self.assertEqual(self.v.phase,'mic_failed')
        self.action('v2_mic_retry')
        self.assertEqual(self.v.phase,'ready')
        self.assertEqual(self.s.task.id,task)
        self.action('v2_listen')
        self.assertEqual(self.v.phase,'draft')

    def test_history_keeps_protected_audio_hidden(self):
        self.v.start()
        state=self.v.state()
        self.assertIn('[Аудиореплика задания скрыта]',[r['text'] for r in state['history']])
        self.assertEqual(state['transcript'],'')
        self.assertNotIn('pronunciation_available_sample',state)
        self.assertIs(type(state['pronunciation_available']),bool)
        self.action('v2_listen')
        self.action('v2_submit')
        self.assertIn({'role':'learner','text':'Привет'},self.v.state()['history'])



    def test_natural_lesson_has_no_time_cutoff(self):
        self.v.minutes=None
        self.v.clock=lambda: self.v.started+100000
        self.v.start()
        self.assertEqual(self.v.phase,'ready')
        self.assertTrue(self.v.active)
        self.action('v2_listen')
        self.assertEqual(self.v.phase,'draft')

    def test_personal_greeting_without_fake_assessment(self):
        self.v.natural=True
        self.v.learner_name='Алекс'
        self.v.teacher_name='Даниэль'
        self.v.start()
        self.assertTrue(self.io.events[0][1].startswith('Привет, Алекс! Я Даниэль'))
        self.assertEqual(len(self.model.calls),0)
        self.assertEqual(self.count(),0)

    def test_silence_pauses_instead_of_ending_natural_lesson(self):
        self.v.natural=True
        self.io.inputs=iter([None]*5)
        self.v.start()
        task=self.s.task.id
        for _ in range(5): self.action('v2_listen')
        self.assertEqual(self.v.phase,'paused')
        self.assertTrue(self.v.active)
        self.action('v2_resume')
        self.assertEqual(self.v.phase,'ready')
        self.assertEqual(self.s.task.id,task)


class SpeechPlanningTests(unittest.TestCase):
    def test_bilingual_boundaries_and_contractions(self):
        from ai_tutor.audio.speech_plan import speech_parts
        parts=speech_parts('Привет — Hi! По-английски скажи I’m Alex.')
        self.assertEqual([p.language for p in parts],['ru','en','ru','en'])
        self.assertEqual(parts[1].text,'Hi!')
        self.assertEqual(parts[-1].text,'I’m Alex.')
        self.assertEqual(parts[0].pause_before,0.)
        self.assertTrue(all(p.pause_before>=.3 for p in parts[1:]))

    def test_whole_english_sentence_preserved(self):
        from ai_tutor.audio.speech_plan import speech_parts
        parts=speech_parts("Thanks. I worked late and missed the last train.")
        self.assertEqual(len(parts),1)
        self.assertEqual(parts[0].language,'en')
        self.assertTrue(parts[0].text.endswith('last train.'))

    def test_no_punctuation_only_audio(self):
        from ai_tutor.audio.speech_plan import speech_parts
        self.assertEqual(speech_parts('— / ...'),[])


    def test_short_inline_switch_preserves_sentence_pause(self):
        from ai_tutor.audio.speech_plan import speech_parts
        parts=speech_parts('Фраза I missed the bus означает, что я опоздал. Goodbye!',switch_pause=.14)
        self.assertEqual([p.language for p in parts],['ru','en','ru','en'])
        self.assertEqual([p.pause_before for p in parts],[0.,.14,.14,.32])
        self.assertEqual(parts[1].text,'I missed the bus.')

    def test_zero_switch_is_allowed(self):
        from ai_tutor.audio.speech_plan import speech_parts
        self.assertEqual(speech_parts('Привет — Hi!',switch_pause=0)[1].pause_before,0.)


class SupertonicAdapterTests(unittest.TestCase):
    def test_explicit_language_and_same_style(self):
        from ai_tutor.inference.supertonic_tts import SupertonicTTS
        class Wave:
            size=10
            def astype(self,dtype,copy=False): return self
            def reshape(self,*args): return self
        class Engine:
            sample_rate=44100
            def __init__(self,model):
                self.model=model
                self.calls=[]
            def get_voice_style(self,voice): return 'style:'+voice
            def synthesize(self,text,**kwargs):
                self.calls.append((text,kwargs))
                return Wave(),[.1]
        tts=SupertonicTTS(engine_factory=Engine,trim=False,stress=False)
        self.assertEqual(tts.engine.model,'supertonic-3')
        self.assertEqual(tts.voice,'M1')
        self.assertEqual(list(tts.stream('Привет!','ru'))[0][1],44100)
        list(tts.stream('Hi!','en'))
        self.assertEqual([call[1]['lang'] for call in tts.engine.calls],['ru','en'])
        self.assertEqual([call[1]['voice_style'] for call in tts.engine.calls],['style:M1']*2)
        self.assertEqual(tts.engine.calls[0][1]['speed'],1.)
        tts.set_voice('F2')
        list(tts.stream('Hello','en'))
        self.assertEqual(tts.engine.calls[-1][1]['voice_style'],'style:F2')
        with self.assertRaises(ValueError): tts.set_voice('daniel')


class EdgeSilenceTests(unittest.TestCase):
    def test_preserve_quiet_consonants_and_internal_pause(self):
        from ai_tutor.audio.edge_silence import trim_block_bounds
        # 300 ms edge silence, a quiet initial sound, voiced samples,
        # internal pause, quiet final sound, and another 300 ms of silence.
        peaks=[0.]*60+[.0006]+[.4]*30+[0.]*50+[.4]*20+[.0006]+[0.]*60
        start,end=trim_block_bounds(peaks,5,len(peaks)*5,1000)
        self.assertEqual(start,250)
        self.assertEqual(end,len(peaks)*5-220)
        self.assertLess(start,60*5)
        self.assertGreater(end,(len(peaks)-60)*5)

    def test_quiet_or_silent_audio_unchanged(self):
        from ai_tutor.audio.edge_silence import trim_block_bounds
        for peaks in ([0.]*100,[.0001]*100,[.005]*100):
            self.assertEqual(trim_block_bounds(peaks,5,500,1000),(0,500))

    def test_no_removal_when_speech_reaches_edges(self):
        from ai_tutor.audio.edge_silence import trim_block_bounds
        self.assertEqual(trim_block_bounds([.4]*20,5,100,1000),(0,100))

    def test_case_07_has_two_inline_and_two_sentence_boundaries(self):
        from ai_tutor.audio.speech_plan import speech_parts
        text='Привет — Hi! По-английски спасибо будет Thank you. Попробуй сказать это сам.'
        self.assertEqual([p.pause_before for p in speech_parts(text,switch_pause=0)], [0.,0.,.32,0.,.32])


class RussianStressTests(unittest.TestCase):
    def test_dictionary_fallback_preserves_case_and_manual_marks(self):
        from ai_tutor.inference.russian_stress import RussianStress
        def unavailable():
            raise ImportError('test')
        stress=RussianStress(factory=unavailable)
        self.assertEqual(stress.apply('Поздороваться! ЗДОРОВАТЬСЯ. замо́к + 2.'),
                         'Поздоро́ваться! ЗДОРО́ВАТЬСЯ. замо́к + 2.')
        self.assertEqual(stress.last['stress_mode'],'dictionary')

    def test_ruaccent_conversion_and_context(self):
        from ai_tutor.inference.russian_stress import RussianStress
        class Fake:
            def load(self,**kwargs): pass
            def process_all(self,text):
                return text.replace('На двери висит замок.', 'На двер+и вис+ит зам+ок.')
        stress=RussianStress(factory=Fake)
        self.assertEqual(stress.apply('На двери висит замок.'),'На двери́ виси́т замо́к.')
        self.assertEqual(stress.last['stress_mode'],'ruaccent')
        model=stress.model
        stress.apply('Поздороваться.')
        self.assertIs(stress.model,model)

    def test_changed_text_is_rejected(self):
        from ai_tutor.inference.russian_stress import RussianStress
        class Fake:
            def load(self,**kwargs): pass
            def process_all(self,text): return 'unexpected'
        stress=RussianStress(factory=Fake)
        self.assertEqual(stress.apply('Поздороваться.'),'Поздоро́ваться.')
        self.assertEqual(stress.last['stress_mode'],'dictionary')

    def test_supertonic_english_bypasses_accentizer(self):
        from ai_tutor.inference.supertonic_tts import SupertonicTTS
        class Wave:
            size=10
            def astype(self,*args,**kwargs): return self
            def reshape(self,*args): return self
        class Engine:
            sample_rate=44100
            def __init__(self,model): self.calls=[]
            def get_voice_style(self,voice): return voice
            def synthesize(self,text,**kwargs):
                self.calls.append(text)
                return Wave(),[.1]
        class Fake:
            def load(self,**kwargs): pass
            def process_all(self,text): return text
        tts=SupertonicTTS(engine_factory=Engine,trim=False,stress_factory=Fake)
        list(tts.stream('Nice to meet you!','en'))
        self.assertIsNone(tts.stress.model)
        list(tts.stream('Поздороваться.','ru'))
        self.assertEqual(tts.engine.calls,['Nice to meet you!','Поздоро́ваться.'])


class DurableLessonTests(unittest.TestCase):
    def setUp(self):
        from ai_tutor.tutor.lesson_resume_v2 import LessonResume
        from ai_tutor.tutor.desktop_v2 import V2DesktopSession
        self.conn=sqlite3.connect(':memory:')
        self.addCleanup(self.conn.close)
        self.conn.row_factory=sqlite3.Row
        self.conn.execute('pragma foreign_keys=on')
        self.conn.execute('create table profiles(id integer primary key,target_language text)')
        self.conn.executemany("insert into profiles values(?,'en')",[(1,),(2,)])
        self.conn.commit()
        self.e=OralEvidence(SimpleNamespace(conn=self.conn),1)
        self.store=LessonResume(self.e)
        self.model=FaultProvider()
        self.s=TutorSessionV2(self.e,self.model,max_turns=None)
        self.v=V2DesktopSession(self.s,FakeVoice(['Привет']),lambda event:None,
                                 minutes=None,natural=True,resume_store=self.store)

    def restore(self):
        from ai_tutor.tutor.lesson_resume_v2 import restore_core
        from ai_tutor.tutor.desktop_v2 import V2DesktopSession
        sid,data=self.store.load()
        s=TutorSessionV2(self.e,self.model,max_turns=None,resume_session_id=sid)
        interrupted=restore_core(s,data)
        v=V2DesktopSession(s,FakeVoice(),lambda event:None,minutes=None,
                           natural=True,resume_store=self.store)
        v.restore(data,interrupted)
        return s,v

    def test_suspend_resume_same_task_and_history(self):
        self.v.start()
        self.v.handle({'action':'v2_transcript','task_id':self.s.task.id})
        old=self.s.task
        history=list(self.v.history)
        self.v.handle({'action':'v2_stop'})
        self.assertFalse(self.v.active)
        self.assertFalse(self.s.closed)
        self.assertEqual(self.v.reason,'suspended')
        self.assertIsNotNone(self.store.load())
        s,v=self.restore()
        self.assertEqual(s.session,self.s.session)
        self.assertEqual(s.task,old)
        self.assertEqual(s.support,'transcript')
        self.assertEqual(v.history[:len(history)],history)
        self.assertEqual(v.phase,'ready')
        self.assertTrue(s.delivered)
        self.assertEqual(len(self.model.calls),0)

    def test_unconfirmed_speech_draft_resumes_without_model_request(self):
        self.v.start()
        task=self.s.task.id
        self.v.handle({'action':'v2_listen','task_id':task})
        self.assertEqual(self.v.phase,'draft')
        self.v.suspend()
        s,v=self.restore()
        self.assertEqual(s.task.id,task)
        self.assertEqual(v.phase,'draft')
        self.assertEqual(v.draft,'Привет')
        self.assertEqual(v.draft_source,'speech')
        self.assertEqual(len(self.model.calls),0)

    def test_typed_pending_reply_does_not_become_speech(self):
        self.v.start()
        self.v.draft='Привет'
        self.v.draft_source='text'
        self.v._status('processing')
        s,v=self.restore()
        self.assertEqual(v.phase,'draft')
        self.assertEqual(v.draft_source,'text')
        self.assertEqual(v.draft,'Привет')

    def test_crash_after_observation_does_not_regrade(self):
        self.v.start()
        old=self.s.task.id
        self.v.draft='Привет'
        self.v.draft_source='speech'
        self.v._status('processing')
        # Simulate the narrow gap between evidence commit and the
        # adapter's next checkpoint; intentionally leave the old snapshot.
        self.s.submit(old,'Привет',confirmed=True,source='speech',transcript_acceptance='manual')
        count=self.conn.execute("select count(*) from v2_oral_observations where event_id=?",(old,)).fetchone()[0]
        self.assertGreater(count,0)
        calls=len(self.model.calls)
        s,v=self.restore()
        self.assertNotEqual(s.task.id if s.task else None,old)
        self.assertEqual(s.turn_count,1)
        self.assertEqual(v.draft,'')
        self.assertEqual(len(self.model.calls),calls)
        self.assertEqual(self.conn.execute("select count(*) from v2_oral_observations where event_id=?",(old,)).fetchone()[0],count)

    def test_profiles_are_isolated_and_final_completion_clears(self):
        from ai_tutor.tutor.lesson_resume_v2 import LessonResume
        self.v.start()
        other=LessonResume(OralEvidence(SimpleNamespace(conn=self.conn),2))
        self.assertIsNone(other.load())
        self.v.finish('complete_or_deferred')
        self.assertIsNone(self.store.load())
        self.assertTrue(self.s.closed)


class ActivityTests(unittest.TestCase):
    def setUp(self):
        from ai_tutor.tutor.activity_v2 import ActivityTracker
        self.conn=sqlite3.connect(':memory:')
        self.addCleanup(self.conn.close)
        self.conn.row_factory=sqlite3.Row
        self.conn.execute('pragma foreign_keys=on')
        self.conn.execute('create table profiles(id integer primary key,target_language text)')
        self.conn.executemany("insert into profiles values(?,'en')",[(1,),(2,)])
        self.conn.commit()
        self.e=OralEvidence(SimpleNamespace(conn=self.conn),1)
        self.s=TutorSessionV2(self.e,FaultProvider(),max_turns=None)
        self.tracker=ActivityTracker(self.e,self.s.session,'A0')

    def test_primary_activity_and_actual_speech_counted_once(self):
        t=self.tracker
        t.add('listening',7.,learner_speech=2.)
        t.add('speaking',4.,learner_speech=4.)
        t.add('explanation',6.)
        t.add('screen',3.)
        a=t.snapshot()
        self.assertEqual(a['total_s'],20.)
        self.assertEqual(a['learner_speech_s'],6.)
        self.assertEqual(a['percent'],{'speaking':20.,'listening':35.,'explanation':30.,'screen':15.})
        self.assertEqual(a['target'],{'speaking':35,'listening':35,'explanation':20,'screen':10})
        self.assertEqual(t.preferred_modality(),'speaking')

    def test_invalid_time_is_not_counted(self):
        t=self.tracker
        for value in (float('nan'),float('inf'),-5.,None,601.):
            t.add('speaking',value)
        t.add('speaking',2.,learner_speech=4.)
        self.assertEqual(t.snapshot()['total_s'],0.)

    def test_rolling_window_resume_and_profile_isolation(self):
        from ai_tutor.tutor.activity_v2 import ActivityTracker
        self.tracker.add('screen',5.)
        self.tracker.close()
        for i in range(10):
            t=ActivityTracker(self.e,self.s.session,'A0')
            t.add('speaking',1.)
            t.close()
        self.assertEqual(t.snapshot()['visits'],10)
        self.assertEqual(t.snapshot()['total_s'],10.)
        self.assertEqual(t.snapshot()['seconds']['screen'],0.)
        other=OralEvidence(SimpleNamespace(conn=self.conn),2)
        sid=other.begin_core([GOALS[0]])
        other_tracker=ActivityTracker(other,sid,'A0')
        self.assertEqual(other_tracker.snapshot()['total_s'],0.)

    def test_natural_choice_respects_repair_and_delayed_priority(self):
        from ai_tutor.tutor.activity_v2 import choose_natural_candidate
        rows=[('01',4,2,0,'greet'),('02',2,0,1,'name'),('03',2,0,2,'later')]
        self.assertEqual(choose_natural_candidate(rows,'greet',lambda _:True)[-1],'name')
        self.assertEqual(choose_natural_candidate(rows,'greet',lambda _:False)[-1],'greet')
        repair=[('01',1,2,0,'greet'),*rows[1:]]
        self.assertEqual(choose_natural_candidate(repair,'greet',lambda _:True)[-1],'greet')

    def test_adapter_counts_pcm_and_speech_but_not_model_wait(self):
        from ai_tutor.tutor.desktop_v2 import V2DesktopSession
        from ai_tutor.tutor.lesson_resume_v2 import LessonResume
        class MeasuredVoice(FakeVoice):
            def speak(self,text):
                super().speak(text)
                self.last_voice_metrics={'speech_audio_s':2.0,'total_s':90.}
            def listen(self):
                self.last_speech_s=1.
                return super().listen()
        io=MeasuredVoice(['Привет'])
        v=V2DesktopSession(self.s,io,lambda event:None,minutes=None,natural=True,
                            resume_store=LessonResume(self.e))
        v.start()
        before=v.activity.snapshot()['total_s']
        v.handle({'action':'v2_listen','task_id':self.s.task.id})
        after=v.activity.snapshot()
        self.assertEqual(after['total_s']-before,1.)
        self.assertEqual(after['learner_speech_s'],1.)
        self.assertLess(after['total_s'],20.)
        v.suspend()
        self.assertTrue(v.activity.closed)


class STTBenchmarkTests(unittest.TestCase):
    def test_text_metrics_mixed_and_silence(self):
        from ai_tutor.inference.stt_benchmark import metrics
        self.assertTrue(metrics('Что значит Hello?', 'что значит hello')['exact'])
        self.assertTrue(metrics('Всё хорошо.', 'все хорошо')['exact'])
        self.assertEqual(metrics("She don't like coffee.",'She likes coffee')['word_errors'],2)
        self.assertTrue(metrics('','Thanks for watching')['false_speech'])
        self.assertFalse(metrics('','')['false_speech'])

    def test_dictionary_reference_variants_are_bounded(self):
        from ai_tutor.inference.phone_references import reference_sequences
        lex={'i':[['AY1']],'read':[['R','IY1','D'],['R','EH1','D']]}
        self.assertEqual(reference_sequences('I read.',lex),(('AY','R','IY','D'),('AY','R','EH','D')))
        self.assertEqual(reference_sequences('I читаю',lex),())
        self.assertEqual(reference_sequences('I unknown',lex),())
        self.assertEqual(reference_sequences('read '*7,lex),())
        self.assertEqual(reference_sequences('I 123',lex),())


class TaskPresentationTests(unittest.TestCase):
    def test_instruction_and_hidden_audio(self):
        from ai_tutor.tutor.session_v2 import Task
        from ai_tutor.tutor.task_presentation_v2 import presentation
        t=Task('x','g','c','listening','Послушай и передай смысл.','Secret audio','Secret rubric')
        p=presentation(t,'A0')
        self.assertIn('по-русски',p.instruction)
        self.assertEqual(p.response_language,'either')
        self.assertNotIn('Secret',str(p.public()))

    def test_spoken_instruction_not_repeated_in_dialogue(self):
        from ai_tutor.tutor.session_v2 import Task
        from ai_tutor.tutor.task_presentation_v2 import presentation
        t=Task('x','g','c','speaking','','How are you?','Answer')
        p=presentation(t,'A0',conversation=True)
        self.assertEqual(p.response_language,'en')
        self.assertTrue(p.instruction)
        self.assertEqual(p.spoken_instruction,'')

    def test_checkpoint_and_existing_language_constraints(self):
        from ai_tutor.tutor.session_v2 import Task
        from ai_tutor.tutor.task_presentation_v2 import presentation
        t=Task('x','g','c','listening','Назови цифры по порядку.','One, two','1, 2')
        self.assertEqual(presentation(t,'A0',checkpoint=True).spoken_instruction,t.scene)
        t=Task('x','g','c','speaking','Ответь по-английски.','','Answer')
        self.assertEqual(presentation(t,'A0').instruction,t.scene)

    def test_only_empty_repeated_praise_is_suppressed(self):
        from ai_tutor.tutor.task_presentation_v2 import feedback_for_display
        self.assertEqual(feedback_for_display('Отлично!','отлично.'),'')
        self.assertEqual(feedback_for_display('Отлично. Но нужен артикль.','Отлично. Но нужен артикль.'),'Отлично. Но нужен артикль.')
        self.assertEqual(feedback_for_display('Good.','Well done.'),'Good.')


class OpeningMaterialTests(unittest.TestCase):
    def test_opening_listening_slots_are_distinct(self):
        from ai_tutor.tutor.session_v2 import MATERIAL
        import re
        for goal in GOALS[:11]:
            rows=MATERIAL[goal]['listening']
            self.assertEqual(len({re.sub(r'[\W_]+','',x['audio'].casefold()) for x in rows}),3,goal)

    def test_learner_initiated_greeting_has_no_answer_audio(self):
        from ai_tutor.tutor.session_v2 import MATERIAL
        self.assertEqual(MATERIAL[GOALS[0]]['speaking'][1]['audio'],'')
        self.assertEqual(MATERIAL[GOALS[2]]['speaking'][2]['audio'],'')
        self.assertEqual(MATERIAL[GOALS[0]]['listening'][0]['audio'],'Hi!')

    def test_dialogue_question_is_not_uttered_twice(self):
        from ai_tutor.tutor.pilot_dialogues_v2 import CONVERSATIONS
        for cid,scene,turns in CONVERSATIONS:
            for a,b in zip(turns,turns[1:]):
                self.assertFalse(a[3] and a[3].strip().casefold()==b[1].strip().casefold(),cid)


class StartingLevelTests(unittest.TestCase):
    def setUp(self):
        self.conn=sqlite3.connect(':memory:')
        self.addCleanup(self.conn.close)
        self.conn.row_factory=sqlite3.Row
        self.conn.execute('pragma foreign_keys=on')
        self.conn.execute('create table profiles(id integer primary key,target_language text)')
        self.conn.execute("insert into profiles values(1,'en')")
        self.conn.commit()

    def evidence(self,level):
        return OralEvidence(SimpleNamespace(conn=self.conn),1,start_level=level)

    def test_every_selected_level_starts_its_own_material(self):
        from ai_tutor.tutor.session_v2 import LEVEL_GOALS
        for level in LEVEL_GOALS:
            with self.subTest(level=level):
                e=self.evidence(level)
                s=TutorSessionV2(e,FaultProvider(),max_turns=None)
                self.assertEqual(s.current_level,level)
                self.assertEqual(s.goals,LEVEL_GOALS[level])
                state=s.next()
                self.assertEqual(state['stage'],'introduce')
                self.assertIn(state['goal'],LEVEL_GOALS[level])
                state=s.intro_delivered(state['goal'])
                self.assertIn(s.task.goal,LEVEL_GOALS[level])
                self.assertEqual(s.state()['current_level'],level)
                self.assertFalse(e.level_completed(level))
                self.assertFalse(e.level_readiness(level)['ready'])
                s.finish()

    def test_c1_entry_does_not_award_lower_level_evidence(self):
        e=self.evidence('C1')
        s=TutorSessionV2(e,FaultProvider())
        report=e.course_report()
        self.assertEqual(report['current_level'],'C1')
        self.assertEqual(report['start_level'],'C1')
        self.assertFalse(report['course_completed'])
        for row in report['levels'][:-1]:
            self.assertTrue(row['below_start'])
            self.assertFalse(row['checkpoint_passed'])
            self.assertEqual(row['demonstrated_skills'],0)
        self.assertEqual(self.conn.execute('select count(*) from v2_oral_observations').fetchone()[0],0)
        self.assertFalse(e.level_readiness('C1')['ready'])
        self.assertFalse(s.state()['course_completed'])

    def test_legacy_a0_resume_is_closed_without_deleting_evidence(self):
        from ai_tutor.tutor.lesson_resume_v2 import LessonResume
        from ai_tutor.tutor.desktop_v2 import V2DesktopSession
        e=self.evidence('A0')
        s=TutorSessionV2(e,FaultProvider(),max_turns=None)
        store=LessonResume(e)
        v=V2DesktopSession(s,FakeVoice(),lambda event:None,minutes=None,natural=True,resume_store=store)
        v.start()
        v.suspend()
        before=self.conn.execute('select count(*) from v2_oral_observations').fetchone()[0]
        self.assertGreater(before,0)
        advanced=self.evidence('C1')
        self.assertIsNone(LessonResume(advanced).load_for_start_level())
        self.assertIsNotNone(self.conn.execute('select closed_at from v2_oral_sessions where id=?',(s.session,)).fetchone()[0])
        self.assertEqual(self.conn.execute('select count(*) from v2_oral_observations').fetchone()[0],before)
        new=TutorSessionV2(advanced,FaultProvider(),max_turns=None)
        self.assertEqual(new.current_level,'C1')

    def test_matching_advanced_lesson_resumes(self):
        from ai_tutor.tutor.lesson_resume_v2 import LessonResume,restore_core
        from ai_tutor.tutor.desktop_v2 import V2DesktopSession
        e=self.evidence('B2')
        s=TutorSessionV2(e,FaultProvider(),max_turns=None)
        store=LessonResume(e)
        v=V2DesktopSession(s,FakeVoice(),lambda event:None,minutes=None,natural=True,resume_store=store)
        v.start()
        old=s.task
        v.suspend()
        sid,data=store.load_for_start_level()
        new=TutorSessionV2(e,FaultProvider(),max_turns=None,resume_session_id=sid)
        self.assertFalse(restore_core(new,data))
        self.assertEqual(new.task,old)
        self.assertEqual(new.current_level,'B2')


class VocabularyReviewV2Tests(unittest.TestCase):
    def setUp(self):
        from datetime import datetime,timezone,timedelta
        from ai_tutor.memory.storage import Storage
        from ai_tutor.memory.vocabulary import PersonalVocabulary
        from ai_tutor.tutor.vocabulary_review_v2 import VocabularyReview
        import tempfile
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.storage=Storage(tmp.name+'/tutor.db')
        self.addCleanup(self.storage.close)
        self.conn=self.storage.conn
        self.pid=self.storage.get_or_create_profile('review','en','A0')['id']
        self.now=datetime.now(timezone.utc)+timedelta(days=2)
        self.e=OralEvidence(self.storage,self.pid,clock=lambda:self.now)
        self.vocab=PersonalVocabulary(self.storage,self.pid)
        self.s=TutorSessionV2(self.e,FaultProvider(),vocabulary=self.vocab,max_turns=None)
        class Cards:
            skill='recognition'
            def cards(inner,*args,vocabulary_ids=None,**kwargs):
                return [{'vocabulary_id':vid,'skill':inner.skill,'due':True} for vid in sorted(vocabulary_ids)]
        self.cards=Cards()
        self.s.vocabulary_review=VocabularyReview(self.s,repetition=self.cards)
        # Deliver an actual authored introduction, not a mastery observation.
        self.s.pending_intro=GOALS[2]
        self.s.intro_delivered(GOALS[2])
        self.s.task=None
        self.s.pending_intro=None
        self.s.last_goal=GOALS[0]
        self.s.turn_count=3

    def task(self):
        self.assertTrue(self.s.next_review())
        task=self.s.task
        self.assertIsNotNone(task.review)
        self.s.task_delivered(task.id)
        return task

    def count(self):
        return self.conn.execute('select count(*) from vocabulary_observations').fetchone()[0]

    def test_explicit_recall_only_updates_vocabulary(self):
        task=self.task()
        before=self.conn.execute('select count(*) from v2_oral_observations').fetchone()[0]
        result=self.s.submit(task.id,task.answer,confirmed=True,source='speech',transcript_acceptance='manual')
        self.assertEqual(result['intent'],'vocabulary_review')
        self.assertEqual(self.count(),1)
        self.assertEqual(self.conn.execute('select count(*) from v2_oral_observations').fetchone()[0],before)
        self.assertFalse(self.s.next_review(force=True))
        self.assertFalse(self.s.evidence.status(task.goal,'speaking')['demonstrated'])

    def test_other_translation_does_not_penalize(self):
        task=self.task()
        self.s.submit(task.id,'Хорошего дня',confirmed=True,source='speech')
        self.assertEqual(self.count(),0)

    def test_typed_production_does_not_grade(self):
        self.cards.skill='production'
        task=self.task()
        self.s.submit(task.id,task.answer,confirmed=True,source='text')
        self.assertEqual(self.count(),0)

    def test_explicit_forgotten_and_auto_confirmation(self):
        task=self.task()
        self.s.submit(task.id,'не помню',confirmed=True,source='speech')
        self.assertEqual(self.conn.execute('select result from vocabulary_observations').fetchone()[0],'incorrect')

    def test_repeat_skip_and_no_answer_leak(self):
        task=self.task()
        self.assertNotIn('answer',task.public())
        with self.assertRaises(ValueError):
            self.s.reveal_transcript(task.id)
        self.s.submit(task.id,'/repeat',confirmed=True)
        self.assertEqual(self.s.task.id,task.id)
        self.s.submit(task.id,'/next',confirmed=True)
        self.assertEqual(self.count(),0)

    def test_recover_after_committed_review(self):
        from ai_tutor.tutor.lesson_resume_v2 import LessonResume,restore_core
        from ai_tutor.tutor.desktop_v2 import V2DesktopSession
        task=self.task()
        store=LessonResume(self.e)
        adapter=V2DesktopSession(self.s,FakeVoice(),lambda event:None,minutes=None,natural=True,resume_store=store)
        adapter.visible_task=task.id
        store.save(adapter)
        self.vocab.observe(task.review['vocabulary_id'],task.review['skill'],'correct',task.answer,event_key='v2-recall:'+task.id)
        sid,data=store.load()
        from ai_tutor.tutor.vocabulary_review_v2 import VocabularyReview
        new=TutorSessionV2(self.e,FaultProvider(),vocabulary=self.vocab,max_turns=None,resume_session_id=sid)
        new.vocabulary_review=VocabularyReview(new,repetition=self.cards)
        self.assertTrue(restore_core(new,data))
        self.assertIsNone(new.task)
        self.assertEqual(self.count(),1)

    def test_automatic_transcript_is_not_graded(self):
        task=self.task()
        self.s.submit(task.id,task.answer,confirmed=True,source='speech',transcript_acceptance='automatic')
        self.assertEqual(self.count(),0)


    def test_existing_fsrs_scheduler_reads_the_same_observation(self):
        try:
            import fsrs
        except ImportError:
            self.skipTest('FSRS package not installed')
        from ai_tutor.memory.repetition import Repetition
        from ai_tutor.tutor.vocabulary_review_v2 import VocabularyReview
        repetition=Repetition(self.conn,self.pid)
        self.s.vocabulary_review=VocabularyReview(self.s,repetition=repetition)
        task=self.task()
        self.s.submit(task.id,task.answer,confirmed=True,source='speech',transcript_acceptance='manual')
        cards=repetition.cards(self.e._now(),vocabulary_ids=[task.review['vocabulary_id']])
        card=next(c for c in cards if c['skill']==task.review['skill'])
        self.assertEqual(card['reviews'],1)
        self.assertEqual(self.count(),1)


    def test_contextual_recognition_accepts_authored_equivalent(self):
        task=self.task()
        self.assertTrue(task.review['contextual'])
        self.assertIn('Bye!',task.audio)
        self.assertNotIn('Bye',task.scene)
        self.s.submit(task.id,'До свидания',confirmed=True,source='speech')
        self.assertEqual(self.count(),1)

    def test_contextual_production_accepts_only_full_authored_form(self):
        self.cards.skill='production'
        task=self.task()
        self.assertTrue(task.review['contextual'])
        self.assertNotIn('Bye',task.scene)
        self.assertFalse(self.s.vocabulary_review.matches(task,'I do not know what bye means'))
        self.s.submit(task.id,'Bye!',confirmed=True,source='speech')
        self.assertEqual(self.count(),1)

    def test_context_bank_targets_are_real_course_entries(self):
        from ai_tutor.tutor.contextual_recall_v2 import ROWS,context_for
        from ai_tutor.tutor.pilot_vocabulary_v2 import CARDS,PREFIX
        from ai_tutor.tutor.vocabulary_review_v2 import norm,eligible_text
        levels=set()
        for goal,word,audio,scene,cue,en,ru in ROWS:
            with self.subTest(goal=goal,word=word):
                meaning=next(m for w,m in CARDS[goal] if norm(w)==norm(word))
                self.assertTrue(eligible_text(word,meaning))
                self.assertIn(norm(word),norm(audio))
                self.assertNotIn(norm(word),norm(scene+' '+cue))
                context=context_for(goal,word,'recognition')
                self.assertTrue(context)
                self.assertIn('Ответь по-русски',context['scene'])
                self.assertNotIn(norm(word),norm(context['scene']))
                levels.add(self.e.pilot.goals[PREFIX+goal].get('level','A0'))
        self.assertEqual(levels,{'A0','A1','A2','B1','B2','C1'})


class TeachingBoardV2Tests(unittest.TestCase):
    def setUp(self):
        import json
        from ai_tutor.tutor.lesson_resume_v2 import LessonResume
        from ai_tutor.tutor.desktop_v2 import V2DesktopSession
        self.conn=sqlite3.connect(':memory:')
        self.addCleanup(self.conn.close)
        self.conn.row_factory=sqlite3.Row
        self.conn.execute('pragma foreign_keys=on')
        self.conn.execute('create table profiles(id integer primary key,target_language text)')
        self.conn.execute("insert into profiles values(1,'en')")
        self.conn.commit()
        self.e=OralEvidence(SimpleNamespace(conn=self.conn),1)
        class Provider(FaultProvider):
            card=None
            def extract_structured(inner,system,user,schema):
                result=json.loads(super().extract_structured(system,user,schema))
                inner.has_card_field='teaching_card' in schema['properties']
                if inner.card is not None:
                    result['teaching_card']=inner.card
                return json.dumps(result)
        self.model=Provider()
        self.model.card=json.dumps({'type':'show_comparison','payload':{'title':'Приветствия','entries':[['Hi','Неформально'],['Hello','Нейтрально']]}})
        self.s=TutorSessionV2(self.e,self.model,max_turns=None)
        self.store=LessonResume(self.e)
        self.v=V2DesktopSession(self.s,FakeVoice(),lambda event:None,minutes=None,natural=True,resume_store=self.store)
        self.v.start()

    def ask(self):
        self.model.intent='explain_again'
        self.model.grade='ungraded'
        self.model.reply='Hi — неформальное приветствие.'
        task=self.s.task
        self.v.handle({'action':'v2_submit','task_id':task.id,'text':'/explain'})
        return task

    def test_help_shows_card_without_extra_provider_call(self):
        old=self.ask()
        self.assertTrue(self.model.has_card_field)
        self.assertEqual(len(self.model.calls),1)
        self.assertEqual(self.s.task.id,old.id)
        self.assertEqual(self.s.support,'hint')
        card=self.v.state()['teaching_card']
        self.assertEqual(card['type'],'show_comparison')
        self.assertEqual(self.conn.execute("select count(*) from v2_oral_observations where result!='exposure'").fetchone()[0],0)

    def test_bad_optional_card_does_not_break_help(self):
        self.model.card='{"type":"clear_board","payload":{}}'
        self.ask()
        self.assertIsNone(self.v.state()['teaching_card'])
        self.assertTrue(self.v.reply)
        self.assertEqual(self.v.phase,'ready')

    def test_board_not_visible_on_next_independent_task(self):
        old=self.ask()
        self.model.intent='answer'
        self.model.grade='success'
        self.v.handle({'action':'v2_submit','task_id':old.id,'text':'Привет'})
        self.assertIsNone(self.v.state()['teaching_card'])
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],0)

    def test_restore_assisted_card_and_no_new_provider_call(self):
        from ai_tutor.tutor.lesson_resume_v2 import restore_core
        from ai_tutor.tutor.desktop_v2 import V2DesktopSession
        old=self.ask()
        self.v.suspend()
        sid,data=self.store.load()
        s=TutorSessionV2(self.e,self.model,max_turns=None,resume_session_id=sid)
        interrupted=restore_core(s,data)
        v=V2DesktopSession(s,FakeVoice(),lambda event:None,minutes=None,natural=True,resume_store=self.store)
        v.restore(data,interrupted)
        self.assertEqual(s.task.id,old.id)
        self.assertEqual(v.state()['teaching_card']['type'],'show_comparison')
        self.assertEqual(len(self.model.calls),1)

    def test_card_validator_only_allows_bounded_visual_data(self):
        import json
        from ai_tutor.tutor.board_v2 import parse_card
        for raw in ('{}','exercise:choice','{"type":"show_text","payload":{"title":"x","text":"https://example.com"}}',
                    '{"type":"show_table","payload":{"title":"x","headers":["A","B"],"rows":[["a"]]}}',
                    '{"type":"show_text","payload":{"title":"x","text":"<ui>"}}',
                    '{"type":"show_text","payload":{"title":"x","text":"a","text":"b"}}',
                    'x'*1801):
            self.assertIsNone(parse_card(raw),raw)
        self.assertIsNotNone(parse_card(json.dumps({'type':'show_flashcard','payload':{'front':'Hello','back':'Привет'}})))


class BoardPracticeV2Tests(unittest.TestCase):
    setUp=TeachingBoardV2Tests.setUp
    ask=TeachingBoardV2Tests.ask

    def ask_choice(self):
        import json
        self.model.card=json.dumps({'type':'practice_choice','payload':{'prompt':'Выбери корректную форму.','options':['She works.','She work.'],'answer':0,'explanation':'В третьем лице добавляется -s.'}})
        return self.ask()

    def test_choice_grade_local_and_no_answer_exposure(self):
        task=self.ask_choice()
        self.assertEqual(self.v.phase,'board_practice')
        self.assertIsNone(self.v.state()['teaching_card'])
        card=self.v.state()['board_practice']
        self.assertIsNone(card['result'])
        self.assertNotIn('answer',card)
        selected=next(x['id'] for x in card['items'] if x['text']=='She works.')
        with self.assertRaises(ValueError):
            self.v.handle({'action':'v2_board_submit','task_id':task.id,'card_id':'wrong','ids':[selected]})
        with self.assertRaises(ValueError):
            self.v.handle({'action':'v2_listen','task_id':task.id})
        self.v.handle({'action':'v2_board_submit','task_id':task.id,'card_id':card['id'],'ids':[selected]})
        self.assertEqual(self.v.phase,'board_result')
        self.assertTrue(self.v.state()['board_practice']['result']['correct'])
        self.assertEqual(len(self.model.calls),1)
        self.assertEqual(self.conn.execute("select count(*) from v2_oral_observations where result!='exposure'").fetchone()[0],0)
        with self.assertRaises(ValueError):
            self.v.handle({'action':'v2_board_submit','task_id':task.id,'card_id':card['id'],'ids':[selected]})
        self.v.handle({'action':'v2_board_exit','task_id':task.id,'card_id':card['id']})
        self.assertEqual(self.v.phase,'ready')
        self.assertEqual(self.s.task.id,task.id)
        self.assertEqual(self.s.support,'hint')

    def test_restore_completed_practice_without_provider(self):
        from ai_tutor.tutor.lesson_resume_v2 import restore_core
        from ai_tutor.tutor.desktop_v2 import V2DesktopSession
        task=self.ask_choice()
        card=self.v.state()['board_practice']
        wrong=next(x['id'] for x in card['items'] if x['text']=='She work.')
        self.v.handle({'action':'v2_board_submit','task_id':task.id,'card_id':card['id'],'ids':[wrong]})
        self.v.suspend()
        sid,data=self.store.load()
        s=TutorSessionV2(self.e,self.model,max_turns=None,resume_session_id=sid)
        interrupted=restore_core(s,data)
        v=V2DesktopSession(s,FakeVoice(),lambda event:None,minutes=None,natural=True,resume_store=self.store)
        v.restore(data,interrupted)
        self.assertEqual(v.phase,'board_result')
        self.assertFalse(v.state()['board_practice']['result']['correct'])
        self.assertEqual(len(self.model.calls),1)

    def test_reorder_grading_repeated_words(self):
        import json
        from ai_tutor.tutor.board_v2 import parse_card
        from ai_tutor.tutor.board_practice_v2 import public,grade
        c=parse_card(json.dumps({'type':'practice_reorder','payload':{'prompt':'Собери предложение','words':['I','know','I','can.'],'explanation':'Порядок слов.'}}))
        self.assertIsNotNone(c)
        items=public(c)['items']
        self.assertNotEqual([x['text'] for x in items],c['payload']['words'])
        remaining=items[:]
        ids=[]
        for word in c['payload']['words']:
            i=next(i for i,x in enumerate(remaining) if x['text']==word)
            ids.append(remaining.pop(i)['id'])
        self.assertTrue(grade(c,ids)['correct'])
        with self.assertRaises(ValueError):
            grade(c,[ids[0]]*4)
        self.assertIsNone(parse_card(json.dumps({'type':'practice_choice','payload':{'prompt':'X','options':['A','B'],'answer':True,'explanation':'X'}})))


class InvalidASRTests(TeachingBoardV2Tests):
    def test_decoder_tokens_do_not_become_a_learner_turn(self):
        self.v.io.inputs=iter(['<unk>'*100])
        self.v.handle({'action':'v2_listen','task_id':self.s.task.id})
        self.assertEqual(self.v.phase,'ready')
        self.assertEqual(self.v.draft,'')
        self.assertFalse(self.model.calls)


class NaturalLessonRegressionTests(unittest.TestCase):
    def test_initial_pair_before_new_goal_and_new_before_second_probe(self):
        from ai_tutor.tutor.activity_v2 import choose_natural_candidate
        rows=[('01',4,2,0,'greet'),('01',3,1,1,'name'),('02',2,0,2,'thanks')]
        self.assertEqual(choose_natural_candidate(rows,'name',lambda g:g!='name')[-1],'name')
        self.assertEqual(choose_natural_candidate(rows,'greet',lambda _:True)[-1],'thanks')

    def test_beginner_explanation_translates_both_answers(self):
        from ai_tutor.tutor.session_v2 import MATERIAL,PREFIX
        intro=MATERIAL[PREFIX+'how-are-you']['model']
        self.assertIn('Хорошо, спасибо',intro)
        self.assertIn('У меня всё хорошо',intro)

    def test_listening_language_hint_visible_not_spoken(self):
        from ai_tutor.tutor.session_v2 import Task
        from ai_tutor.tutor.task_presentation_v2 import presentation
        task=Task('x','g','c','listening','Послушай и передай смысл. Можно по-русски.','Hi','rubric')
        p=presentation(task,'A0')
        self.assertIn('по-русски',p.instruction)
        self.assertNotIn('по-русски',p.spoken_instruction)

    def test_c1_explicit_confusion_invalid_json_keeps_task(self):
        conn=sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        conn.row_factory=sqlite3.Row
        conn.execute('create table profiles(id integer primary key,target_language text)')
        conn.execute("insert into profiles values(1,'en')")
        conn.commit()
        evidence=OralEvidence(SimpleNamespace(conn=conn),1,start_level='C1')
        provider=FaultProvider()
        provider.fault='malformed'
        s=TutorSessionV2(evidence,provider)
        state=s.next()
        s.intro_delivered(state['goal'])
        task=s.task
        s.task_delivered(task.id)
        result=s.submit(task.id,'Я ничего не понял.',confirmed=True)
        self.assertEqual(result['intent'],'simpler')
        self.assertEqual(s.task.id,task.id)
        self.assertEqual(s.support,'hint')
        self.assertEqual(conn.execute("select count(*) from v2_oral_observations where result!='exposure'").fetchone()[0],0)


class SpeechNaturalnessTests(unittest.TestCase):
    def test_tts_only_russian_overrides(self):
        from ai_tutor.inference.russian_orthoepy import spoken_russian
        self.assertEqual(spoken_russian('Мы начнём с того́ места. Самочу́вствие.'),'Мы начнём с тово́ места. Самочу́ствие.')
        self.assertEqual(spoken_russian('Много дорог.'),'Много дорог.')

    def test_short_vocative_has_explicit_pause(self):
        from ai_tutor.audio.speech_plan import speech_parts
        parts=speech_parts('Bye, Sam!',vocative_pause=.16)
        self.assertEqual([x.text for x in parts],['Bye,','Sam!'])
        self.assertEqual(parts[1].pause_before,.16)
        self.assertEqual(len(speech_parts('Well, I agree.',vocative_pause=.16)),1)


class AudioInterruptionTests(unittest.TestCase):
    setUp=TeachingBoardV2Tests.setUp

    def test_interrupted_task_audio_is_not_marked_delivered(self):
        from ai_tutor.audio import interruption
        # Simulate the user pressing Pause while replaying an undelivered
        # prompt. Keep the continuation; no new model call or evidence.
        task=self.s.task
        self.s.delivered=False
        interruption.begin()
        try:
            interruption.request()
            self.v._play([(task.audio,False)],lambda:self.s.task_delivered(task.id))
            self.assertEqual(self.v.phase,'audio_interrupted')
            self.assertFalse(self.s.delivered)
        finally:
            interruption.end()
        self.v.handle({'action':'v2_pause'})
        self.assertEqual(self.v.phase,'paused')
        self.v.handle({'action':'v2_resume'})
        self.assertTrue(self.s.delivered)
        self.assertFalse(self.model.calls)

    def test_interrupted_capture_does_not_count_silence_or_submit(self):
        from ai_tutor.audio import interruption
        self.v.io.inputs=iter(['Привет'])
        self.v.auto_accept=True
        self.v.io.last_auto_acceptable=True
        interruption.begin()
        try:
            interruption.request()
            self.v.handle({'action':'v2_listen','task_id':self.s.task.id})
            self.assertEqual(self.v.phase,'draft')
            self.assertFalse(self.model.calls)
            self.assertEqual(self.v.silences,0)
        finally:
            interruption.end()


class ScreenWarmupTests(unittest.TestCase):
    setUp=TeachingBoardV2Tests.setUp

    def test_normal_lesson_offers_once_after_oral_pair_and_resumes(self):
        # The initial first listening and speaking probes succeed without help.
        for _ in range(2):
            self.assertEqual(self.s.task.goal,GOALS[0])
            self.v.io.inputs=iter(['Привет' if self.s.task.kind=='listening' else 'Hi'])
            self.v.handle({'action':'v2_listen','task_id':self.s.task.id})
            self.v.handle({'action':'v2_submit','task_id':self.s.task.id})
        self.assertEqual(self.v.phase,'board_practice')
        self.assertTrue(self.v.state()['board_interlude'])
        self.assertIsNone(self.s.task)
        card=self.v.state()['board_practice']
        before=self.conn.execute("select count(*) from v2_oral_observations where result!='exposure'").fetchone()[0]
        self.v.handle({'action':'v2_pause'})
        self.v.handle({'action':'v2_resume'})
        self.assertEqual(self.v.phase,'board_practice')
        self.assertIsNone(self.s.task)
        self.v.handle({'action':'v2_board_submit','card_id':card['id'],'ids':[card['items'][0]['id']]})
        self.assertEqual(self.v.phase,'board_result')
        self.assertEqual(self.conn.execute("select count(*) from v2_oral_observations where result!='exposure'").fetchone()[0],before)
        self.v.suspend()
        from ai_tutor.tutor.lesson_resume_v2 import restore_core
        from ai_tutor.tutor.desktop_v2 import V2DesktopSession
        sid,data=self.store.load()
        s=TutorSessionV2(self.e,self.model,max_turns=None,resume_session_id=sid)
        interrupted=restore_core(s,data)
        v=V2DesktopSession(s,FakeVoice(),lambda event:None,minutes=None,natural=True,resume_store=self.store)
        v.restore(data,interrupted)
        self.assertEqual(v.phase,'board_result')
        self.assertTrue(v.state()['board_interlude'])
        v.handle({'action':'v2_board_exit','card_id':v.state()['board_practice']['id']})
        self.assertEqual(v.phase,'ready')
        self.assertNotEqual(s.task.goal,GOALS[0])
