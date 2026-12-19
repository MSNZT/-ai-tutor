import io
import math
import struct
import tempfile
import unittest
import wave
import sys
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from synthesized_audio import SynthesizedPracticeAudio,wave_duration
from course_session import CourseSession
from pilot import PilotPractice,PILOT_CAPABILITIES

def fixture_wave(silent=False):
    out=io.BytesIO()
    with wave.open(out,"wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h",0 if silent else int(2000*math.sin(2*math.pi*i*220/16000))) for i in range(16000)))
    return out.getvalue()

class SynthesizedAudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw=fixture_wave()

    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"learner.sqlite"
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.calls=[]
        self.adapter=SynthesizedPracticeAudio(ROOT,self.render)
        self.session=self.open()

    def render(self,text):
        self.calls.append(text)
        return self.raw

    def open(self):
        return CourseSession(self.path,ROOT,allow_draft=True,capabilities=PILOT_CAPABILITIES,
                             synthesized_audio=self.adapter,clock=lambda:self.now)

    def start(self):
        target="en.a0.listening.02.o03"
        self.session.practice.mark_taught("p",target)
        return self.session.practice.present("p",target)["attempt_id"]

    def play(self,raw):
        self.assertEqual(raw,self.raw)
        self.now+=timedelta(seconds=2)

    def test_on_demand_no_diagnostics_or_reviewed_credit(self):
        self.assertFalse(self.calls)
        self.assertTrue(self.session.practice.target_ready("en.a0.listening.02.o03"))
        self.assertFalse(self.session.practice.target_ready("en.a0.phonology.01.o02"))
        self.assertFalse(self.session.diagnostics.readiness("en.a0.listening.02.o03","initial")["ready"])
        self.assertFalse(self.calls)
        aid=self.start()
        p=PilotPractice(self.session)
        with self.assertRaisesRegex(ValueError,"Completed playback"):
            p.answer("p",aid,0)
        p.playback("p",aid,self.play)
        self.assertEqual(self.calls,["Open your book, please."])
        # Fresh process/session needs no rendered files and does not
        # resynthesize after successful playback merely to grade an answer.
        self.session=self.open()
        result=PilotPractice(self.session).answer("p",aid,0)
        self.assertEqual(result["status"],"formative_synthesized_audio_observation")
        self.assertEqual(result["mastery_status"],"not_validated")
        self.assertEqual(self.calls,["Open your book, please."])
        row=self.session.practice.evidence_history("p","en.a0.listening.02.o03")[0]
        self.assertIn("synthesized_audio",row["artifact_hashes"])
        self.assertNotIn("reviewed_audio",row["artifact_hashes"])
        self.assertFalse(self.session.diagnostics.readiness("en.a0.listening.02.o03","delayed")["ready"])

    def test_failed_or_short_playback_never_credited(self):
        aid=self.start()
        p=PilotPractice(self.session)
        def fail(_):
            raise RuntimeError("no output")
        with self.assertRaisesRegex(RuntimeError,"no output"):
            p.playback("p",aid,fail)
        with self.assertRaisesRegex(ValueError,"Completed playback"):
            p.answer("p",aid,0)
        event=self.session.practice.begin_playback("p",aid)
        with self.assertRaisesRegex(ValueError,"expected duration"):
            self.session.practice.finish_playback("p",aid,event["playback_id"],completed=True)
        self.session.practice.finish_playback("p",aid,event["playback_id"],completed=False)
        p.playback("p",aid,self.play)
        self.assertTrue(p.answer("p",aid,0)["assisted"])

    def test_silence_and_truncation_rejected(self):
        with self.assertRaises(ValueError):
            wave_duration(fixture_wave(silent=True))
        with self.assertRaises(ValueError):
            wave_duration(self.raw[:-20])
        with self.assertRaises(ValueError):
            wave_duration(b"not wav")
        self.assertAlmostEqual(wave_duration(self.raw),1.0)

    def test_render_failure_does_not_create_playback(self):
        aid=self.start()
        self.adapter._render=lambda _:fixture_wave(silent=True)
        with self.assertRaisesRegex(ValueError,"Silent"):
            self.session.practice.begin_playback("p",aid)
        with self.session.practice._connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM practice_playbacks").fetchone()[0],0)
