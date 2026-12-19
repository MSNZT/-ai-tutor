"""Synthetic CTC outputs test control flow; not validation of acoustic accuracy."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import numpy as np
from ai_tutor.inference.pronunciation import Pronunciation,PHONES,BLANK


def logits(tokens):
    ids=[BLANK]
    for token in tokens.split():
        ids.extend([PHONES.index(token)]*2+[BLANK])
    output=np.full((1,len(ids),len(PHONES)),-10,dtype=np.float32)
    output[0,np.arange(len(ids)),ids]=10
    return output


class TranscriptTests(TestCase):
    def setUp(self):
        directory=TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path=Path(directory.name)/'model.onnx'
        self.path.touch()
        self.calls=[]
        self.output=logits('AY L AY K T IY')
        self.p=Pronunciation(self.path,session_factory=lambda _:SimpleNamespace(get_inputs=self.get_inputs,get_outputs=self.get_outputs,run=self.infer))
        self.audio=(.05*np.sin(np.arange(16000)*.03)).astype(np.float32)
        self.refs=(('AY','L','AY','K','T','IY'),)
        self.env=patch.dict('os.environ',{'AI_TUTOR_PRONUNCIATION':'1'})
        self.env.start()
        self.addCleanup(self.env.stop)

    def get_inputs(self):
        return [SimpleNamespace(name='input')]
    def get_outputs(self):
        return [SimpleNamespace(name='logits')]
    def infer(self,outputs,inputs):
        self.calls.append(inputs['input'].shape)
        return [self.output]

    def test_dictionary_phrase_match_is_not_grade(self):
        with patch('ai_tutor.inference.phone_references.reference_sequences',return_value=self.refs):
            result=self.p.assess_transcript('I like tea.',self.audio)
        self.assertEqual(result.status,'match')
        self.assertIn('не оценка акцента',result.text)
        self.assertEqual(self.calls,[(1,16000)])

    def test_mismatch_and_unclear_audio_abstain(self):
        self.output=logits('AY L AY K D IY')
        with patch('ai_tutor.inference.phone_references.reference_sequences',return_value=self.refs):
            result=self.p.assess_transcript('I like tea.',self.audio)
            self.assertEqual(result.status,'uncertain')
            self.assertIn('не обязательно ошибка',result.text)
            self.assertEqual(self.p.assess_transcript('I like tea.',np.zeros(16000)).status,'uncertain')
        self.assertEqual(len(self.calls),1)

    def test_mixed_and_unknown_not_analyzed(self):
        self.assertEqual(self.p.assess_transcript('I люблю tea',self.audio).status,'not_english')
        with patch('ai_tutor.inference.phone_references.reference_sequences',return_value=()):
            self.assertEqual(self.p.assess_transcript('Unknown words',self.audio).status,'uncertain')
        self.assertFalse(self.calls)

    def test_long_transcript_uses_extended_audio_limit(self):
        with patch('ai_tutor.inference.phone_references.reference_sequences',return_value=self.refs):
            result=self.p.assess_transcript('I like tea.',np.tile(self.audio,12))
        self.assertEqual(result.status,'match')
        self.assertEqual(self.calls,[(1,192000)])


class ParakeetAdapterTests(TestCase):
    def test_local_wave_removed_and_never_automatically_accepted(self):
        import wave
        from ai_tutor.inference.parakeet_stt import ParakeetSTT,MODEL
        paths=[]
        class Model:
            def transcribe(self,path):
                paths.append(Path(path))
                with wave.open(path,'rb') as f:
                    assert (f.getframerate(),f.getnchannels(),f.getsampwidth())==(16000,1,2)
                    assert f.getnframes()==16000
                return SimpleNamespace(text='Нет.')
        def factory(model):
            self.assertEqual(model,MODEL)
            return Model()
        p=ParakeetSTT(factory=factory)
        a=(.05*np.sin(np.arange(16000)*.03)).astype(np.float32)
        r=p.recognize(a,'en')
        self.assertEqual(r.text,'Нет.')
        self.assertEqual(r.language,'und')
        self.assertFalse(r.auto_acceptable)
        self.assertFalse(paths[0].exists())
        self.assertIsNone(p.recognize(np.zeros(16000),'en'))
        self.assertIsNone(p.recognize(np.full(16000,np.nan),'en'))
        self.assertEqual(len(paths),1)


class TranscriptQualityTests(TestCase):
    def test_control_tokens_and_polarity(self):
        from ai_tutor.inference.transcript_quality import valid_transcript,agree
        self.assertFalse(valid_transcript('<unk>'*20))
        self.assertFalse(valid_transcript('Hi <unk>'))
        self.assertFalse(valid_transcript('...'))
        self.assertTrue(valid_transcript('Привет, как дела?'))
        self.assertTrue(agree('Привет, как дела?','привет как дела'))
        self.assertFalse(agree('Нет.','Yep.'))
        self.assertFalse(agree("I don't agree","I agree"))
