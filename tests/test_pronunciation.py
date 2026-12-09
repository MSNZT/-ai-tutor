"""Deterministic tests of the acoustic adapter; no downloaded weights required."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import numpy as np
from ai_tutor.inference.pronunciation import (BLANK, PHONES, Phone, Feedback, Pronunciation,
    decode, feedback, normalize_audio, REFERENCES)
from ai_tutor.tutor.voice_learning import LocalVoiceIO
import test_voice_learning as voice_tests


def logits(tokens):
    ids=[BLANK]
    for token in tokens.split():ids.extend([PHONES.index(token)]*2+[BLANK])
    result=np.full((1,len(ids),len(PHONES)),-10,dtype=np.float32)
    result[0,np.arange(len(ids)),ids]=10
    return result


def phones(tokens, confidence=.99):return tuple(Phone(t,confidence) for t in tokens.split())

def audio():return (.05*np.sin(np.arange(16000)*.03)).astype(np.float32)


class PhonemeTests(TestCase):
    def test_ctc_repeats_blank_and_token_map(self):
        self.assertEqual(len(PHONES),41);self.assertEqual(PHONES[40],'[PAD]')
        self.assertEqual(tuple(p.token for p in decode(logits('HH AH L L OW'))),('HH','AH','L','L','OW'))
        self.assertTrue(all(p.confidence>.99 for p in decode(logits('TH AE NG K Y UW'))))
        with self.assertRaises(ValueError):decode(np.zeros((1,5,39)))
        with self.assertRaises(ValueError):decode(np.full((1,5,41),np.nan))
    def test_valid_variants_cue_and_uncertainty(self):
        for sample,variants in REFERENCES.items():
            for variant in variants:self.assertEqual(feedback(sample,phones(variant)).status,'match')
        self.assertEqual(feedback('Thank you!',phones('T AE NG K Y UW')).status,'cue')
        self.assertIn('языка между зубами',feedback('Thank you!',phones('T AE NG K Y UW')).text)
        self.assertEqual(feedback('Bye!',phones('P AY')).status,'cue')
        self.assertEqual(feedback('Thank you!',phones('T AE NG K Y UW',.7)).status,'uncertain')
        for bad in ('TH AE K Y UW','S EH NG K Y UW','[UNK] AE NG K Y UW'):
            self.assertEqual(feedback('Thank you!',phones(bad)).status,'uncertain')
        self.assertEqual(feedback('Unprepared sentence',phones('T AE NG K Y UW')).status,'uncertain')
    def test_audio_validation(self):
        x=normalize_audio(audio());self.assertAlmostEqual(float(x.mean()),0,places=5)
        for bad in (np.zeros(16000),np.ones(16000),np.zeros(20),np.zeros(16000*9),np.zeros((2,16000)),np.full(16000,np.nan)):
            self.assertIsNone(normalize_audio(bad))
    def test_lazy_backend_failure_and_release(self):
        class Session:
            def get_inputs(self):return [SimpleNamespace(name='input_values')]
            def get_outputs(self):return [SimpleNamespace(name='logits')]
            def run(self,outputs,inputs):
                assert outputs==['logits'];assert inputs['input_values'].shape==(1,16000)
                return [logits('HH AH L OW')]
        with TemporaryDirectory() as d:
            path=Path(d)/'model.onnx';calls=[]
            p=Pronunciation(path,session_factory=lambda f:(calls.append(f),Session())[1])
            self.assertIsNone(p.assess('Hello!',audio()));self.assertFalse(calls)
            path.touch()
            with patch.dict(os.environ,{'AI_TUTOR_PRONUNCIATION':'0'}):self.assertIsNone(p.assess('Hello!',audio()))
            self.assertIsNone(p.assess('Unknown',audio()));self.assertFalse(calls)
            self.assertEqual(p.assess('Hello!',audio()).status,'match');self.assertEqual(len(calls),1)
            self.assertEqual(p.assess('Hello!',audio()).status,'match');self.assertEqual(len(calls),1)
            p.release();self.assertIsNone(p.session)
            p.session_factory=lambda f:(_ for _ in ()).throw(RuntimeError('mock error'))
            self.assertEqual(p.assess('Hello!',audio()).status,'unavailable')
            self.assertIsNone(p.assess('Hello!',audio()))
    def test_audio_capture_only_for_current_utterance(self):
        p=LocalVoiceIO.__new__(LocalVoiceIO)
        p.pronunciation=SimpleNamespace(available=lambda sample:True,release=lambda:None,assess=lambda sample,a:feedback(sample,phones('HH AH L OW')))
        p.mic=SimpleNamespace(record=lambda **kw:audio())
        p.stt=SimpleNamespace(recognize=lambda a,l:SimpleNamespace(text='Hello!'))
        p.prepare_pronunciation('Hello!');self.assertEqual(p.listen(),'Hello!')
        self.assertIsNotNone(p._recording);self.assertEqual(p.analyze_pronunciation('Hello!').status,'match')
        self.assertIsNone(p._recording);self.assertIsNone(p.analyze_pronunciation('Hello!'))
        p.prepare_pronunciation(None);p.listen();self.assertIsNone(p._recording)
        p.prepare_pronunciation('Hello!');p.listen();p.clear_recording();self.assertIsNone(p.analyze_pronunciation('Hello!'))


class VoicePronunciationTests(TestCase):
    # Reuse the real desktop fixture without inheriting unrelated test methods.
    setUpClass=classmethod(voice_tests.VoiceTests.setUpClass.__func__)
    setUp=voice_tests.VoiceTests.setUp
    factory=voice_tests.VoiceTests.factory
    session=voice_tests.VoiceTests.session
    send=voice_tests.VoiceTests.send
    listen=voice_tests.VoiceTests.listen
    answer=voice_tests.VoiceTests.answer

    def install_audio(self):
        calls=[];clears=[];prepared=[];released=[]
        self.audio.analyze_pronunciation=lambda sample:(calls.append(sample),Feedback('cue','Тестовая фонетическая подсказка.',('HH',)))[1]
        self.audio.clear_recording=lambda:clears.append(True)
        self.audio.prepare_pronunciation=lambda sample:prepared.append(sample)
        self.audio.release_pronunciation=lambda:released.append(True)
        return calls,clears,prepared,released

    def test_cue_retries_once_without_grading(self):
        calls,clears,prepared,released=self.install_audio();s=self.session(confirm=False);eid=s.voice.exercise_id
        self.answer(s,automatic=True)
        self.assertEqual(s.voice.stage,'echo');self.assertEqual(s.voice.exercise_id,eid)
        self.assertEqual(calls,['Hello!']);self.assertIn('Тестовая фонетическая подсказка.',str(s.state()['history']))
        self.assertFalse(s.tutor.exercises.history())
        self.answer(s,automatic=True)
        self.assertEqual(s.voice.stage,'exercise');self.assertEqual(calls,['Hello!','Hello!']);self.assertTrue(released)
        self.assertFalse(s.tutor.exercises.history());self.assertEqual(self.db.conn.execute('select count(*) from vocabulary_observations').fetchone()[0],0)
        self.answer(s,automatic=True);self.assertEqual(calls,['Hello!','Hello!']);self.assertIsNone(prepared[-1])
    def test_edited_question_and_discard_do_not_score(self):
        calls,clears,prepared,released=self.install_audio();s=self.session()
        self.listen(s,'Hello!');self.send(s,action='voice_discard');self.assertTrue(clears)
        self.listen(s,'Что означает Hi?');self.send(s,action='voice_ask');self.assertFalse(calls)
        self.listen(s,'Helo!');self.send(s,action='voice_submit',text='Hello!');self.assertFalse(calls)
        self.assertEqual(s.voice.stage,'exercise')
        self.send(s,action='voice_stop');self.assertTrue(released)
    def test_match_does_not_retry_or_claim_mastery(self):
        calls,clears,prepared,released=self.install_audio();self.audio.analyze_pronunciation=lambda sample:Feedback('match','Распознанная последовательность звуков близка к образцу.',('HH','AH','L','OW'))
        s=self.session();self.answer(s)
        self.assertEqual(s.voice.stage,'exercise');self.assertFalse(s.tutor.exercises.history())
        self.assertIn('близка к образцу',str(s.state()['history']));self.assertTrue(released)
