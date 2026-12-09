"""CPU tempo DSP and actual voice bridge with fake inference/audio."""
import json
from unittest import TestCase
from unittest.mock import patch
import numpy as np
import test_voice_learning as base
from ai_tutor.audio.tempo import stretch, speech_rate
from ai_tutor.tutor.voice_learning import LocalVoiceIO
from ai_tutor.inference.provider import ProviderUnavailable


class TempoTests(TestCase):
    def test_duration_and_pitch(self):
        rate=24000
        audio=np.sin(2*np.pi*220*np.arange(rate*2)/rate).astype(np.float32)
        for speed in (.8, .95, 1., 1.15, 1.3):
            with self.subTest(speed=speed):
                out=stretch(audio,rate,speed)
                self.assertEqual(len(out),round(len(audio)/speed))
                self.assertTrue(np.all(np.isfinite(out)))
                peak=np.argmax(np.abs(np.fft.rfft(out*np.hanning(len(out)))))*rate/len(out)
                self.assertLess(abs(peak-220),2)
        self.assertTrue(np.shares_memory(stretch(audio,rate),audio));np.testing.assert_array_equal(stretch(audio,rate),audio)

    def test_silence_short_and_invalid(self):
        for speed in (.8,1.3):
            audio=np.zeros(24000,dtype=np.float32)
            self.assertFalse(np.any(stretch(audio,24000,speed)))
            self.assertEqual(len(stretch(audio[:10],24000,speed)),10)
        for bad in (True, '1.2',float('nan'),float('inf'),0.79,1.31,None):
            with self.assertRaises(ValueError):speech_rate(bad)

    def test_local_voice_sends_adjusted_audio_to_player(self):
        from ai_tutor.audio.player import AudioPlayer
        class TTS:
            def stream(self,*args,**kwargs):yield np.zeros(24000,dtype=np.float32),24000
        io=LocalVoiceIO.__new__(LocalVoiceIO);io.tts=TTS();player=AudioPlayer(enabled=False);io.player_factory=lambda:player
        io.set_speed(1.25);io.speak('Hello!')
        self.assertEqual(player.rate,24000);self.assertEqual(player.frames,19200)


class AdaptiveVoiceTests(TestCase):
    setUpClass=classmethod(base.VoiceTests.setUpClass.__func__)
    setUp=base.VoiceTests.setUp
    factory=base.VoiceTests.factory
    send=base.VoiceTests.send
    session=base.VoiceTests.session
    listen=base.VoiceTests.listen
    answer=base.VoiceTests.answer

    def wrong_choice(self,s):
        task=s.tutor.exercises.pending();raw=json.loads(s.tutor.exercises._row(task['id'])['payload'])
        wrong=next(i for i,v in enumerate(task['options'],1) if v not in raw['answers'])
        self.listen(s,str(wrong));return self.send(s,action='voice_submit')

    def test_repeated_error_changes_teaching_not_grade(self):
        s=self.session();self.send(s,action='voice_skip_echo')
        self.wrong_choice(s);self.assertEqual(s.voice.metrics['repair_method'],'authored')
        self.assertEqual(self.model.calls,[])
        with patch.object(self.model,'stream', wraps=self.model.stream) as model:
            self.wrong_choice(s)
            self.assertEqual(model.call_count,1)
            self.assertEqual(s.voice.metrics['repair_method'],'model')
            self.assertIn('Поздороваться с собеседником',self.model.calls[-1][3])
            self.wrong_choice(s);self.assertEqual(model.call_count,1)
        history=s.tutor.exercises.history();self.assertEqual(len(history),3)
        self.assertTrue(all(x['grade']['result']=='incorrect' for x in history))
        self.assertEqual(s.tutor.exercises.pedagogy.status('en.greetings','practice')['objectives'][0]['passed_tasks'],[])
        self.assertEqual(s.voice.metrics['repair_model_attempts'],1)
        self.assertEqual(s.voice.phase,'ready')
        self.assertEqual(self.db.conn.execute("select count(*) from turns where initiative_key like 'voice:repair:%'").fetchone()[0],3)
        self.answer(s);self.assertEqual(len(s.tutor.exercises.history()),4)

    def test_failed_provider_does_not_repeat_or_lose_grade(self):
        s=self.session();self.send(s,action='voice_skip_echo');self.wrong_choice(s)
        with patch.object(self.model,'stream',side_effect=ProviderUnavailable('offline')) as model:
            self.wrong_choice(s);self.assertEqual(model.call_count,1)
        self.assertEqual(s.voice.metrics['repair_method'],'fallback')
        self.assertEqual(len(s.tutor.exercises.history()),2);self.assertEqual(s.voice.phase,'ready')
        self.assertTrue(s.voice.active)

    def test_question_about_repair_preserves_new_pending_task(self):
        s=self.session();self.send(s,action='voice_skip_echo');self.wrong_choice(s)
        repair=s.voice.teaching.last[1]
        eid=s.voice.exercise_id
        self.listen(s,'Почему так?');self.send(s,action='voice_ask')
        self.assertIn(repair,json.loads(self.model.calls[-1][3].split('\n\n')[-1])['previous_explanation'])
        self.assertEqual(s.voice.exercise_id,eid)
        self.assertEqual(len(s.tutor.exercises.history()),1)
        self.assertEqual(s.tutor.exercises.pending()['hint_used'],1)

    def test_speed_from_bridge_and_update(self):
        rates=[];self.audio.set_speed=rates.append
        s=self.session(voice=False)
        self.send(s,action='voice_start',speech_rate=0.85)
        self.assertEqual(rates[-1],0.85);self.assertEqual(s.state()['voice']['speed'],0.85)
        self.audio.next='Hello!';self.send(s,action='voice_listen',speech_rate=1.2)
        self.assertEqual(rates[-1],1.2)
        with self.assertRaises(ValueError):self.send(s,action='voice_submit',speech_rate=100)
        self.assertEqual(s.voice.draft,'Hello!');self.assertEqual(s.voice.speed,1.2)
        self.send(s,action='voice_submit');self.assertEqual(s.voice.metrics['speech_rate'],1.2)
