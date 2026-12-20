"""Модель-независимые инварианты. Запуск владельцем на Mac."""
from pathlib import Path
import sys
import unittest
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from course_stt_signal_context import (ARMS, CONTEXT, activity_metrics, settings, decode_all)
from course_stt_quality import score


def pulse(lead, duration, tail, amplitude=.02):
    n = round(duration * 16000)
    t = np.arange(n) / 16000
    return np.concatenate([np.zeros(round(lead * 16000)), amplitude * np.sin(2 * np.pi * 240 * t),
                           np.zeros(round(tail * 16000))]).astype(np.float32)


def dummy(audio, context):
    return dict(text="Am I Sam?", output="Am I Sam?", language="English", retry=0,
                error=None, changes=0, ms=10.)


class SignalContextTests(unittest.TestCase):
    def test_short_actual_speech_in_long_record_not_padded_adaptively(self):
        rows, sig, activity, flat, count = decode_all(pulse(.7, .35, .9), dummy)
        self.assertFalse(flat)
        self.assertTrue(activity["reliable"])
        self.assertLess(activity["span_ms"], 600)
        self.assertEqual((rows["activity-pad"]["pad_left"], rows["activity-pad"]["pad_right"]), (1600, 1600))
        self.assertEqual((rows["asym-pad"]["pad_left"], rows["asym-pad"]["pad_right"]), (4800, 2400))

    def test_adaptive_accounts_existing_silence(self):
        rows, _, activity, _, _ = decode_all(pulse(.35, 1, .2), dummy)
        self.assertTrue(activity["reliable"])
        self.assertEqual(rows["activity-pad"]["pad_left"], 1600)
        self.assertEqual(rows["activity-pad"]["pad_right"], 1600)

    def test_amplification_separate_and_limited(self):
        calls = []
        def decode(audio, use_context):
            calls.append((float(np.max(np.abs(audio))), use_context))
            return dummy(audio, use_context)
        # 0.006 peak даёт RMS ~0.0042: ниже целевого уровня,
        # но выше порога надёжной активности 0.003 после PCM16.
        rows, _, activity, _, count = decode_all(pulse(.15, .95, .15, .006), decode)
        self.assertTrue(activity["reliable"])
        self.assertGreater(rows["gain-only"]["gain"], 1.)
        self.assertLessEqual(rows["gain-only"]["gain"], 3.)
        self.assertEqual(rows["gain-only"]["pad_left"], 1600)
        self.assertEqual(rows["context-only"]["gain"], 1.)
        self.assertTrue(rows["context-only"]["context"])
        self.assertTrue(all(peak <= 1. for peak, _ in calls))
        self.assertEqual(count, len(calls))
        self.assertLessEqual(count, len(ARMS))

    def test_flat_even_with_context_not_decoded(self):
        def forbidden(*args):
            raise AssertionError("Тишина передана модели")
        rows, _, _, flat, count = decode_all(np.zeros(16000, dtype=np.float32), forbidden)
        self.assertTrue(flat)
        self.assertEqual(count, 0)
        self.assertTrue(all(r["output"] == "" for r in rows.values()))

    def test_below_reliable_activity_floor_no_gain(self):
        # 0.004 peak синусоиды даёт RMS < 0.003, несмотря на тихие края.
        rows, _, activity, flat, _ = decode_all(pulse(.15, .95, .15, .004), dummy)
        self.assertFalse(flat)
        self.assertFalse(activity["reliable"])
        self.assertEqual(rows["gain-only"]["gain"], 1.)
        self.assertEqual(rows["combined"]["gain"], 1.)

    def test_stationary_background_no_gain(self):
        audio = (.004 * np.sin(2 * np.pi * 240 * np.arange(16000) / 16000)).astype(np.float32)
        a = activity_metrics(audio)
        self.assertFalse(a["reliable"])
        self.assertEqual(settings("gain-only", {"peak": .004, "seconds": 1.}, a)[2], 1.)

    def test_context_is_constant_and_does_not_replace_incorrect_answer(self):
        self.assertNotIn("Sam", CONTEXT)
        self.assertNotIn("Expected", CONTEXT)
        rows, sig, _, _, _ = decode_all(pulse(.35, .8, .3), dummy)
        ref = dict(id="case", subset="live", slice="live_contrast", scoring="verbatim",
                   reference="Am I Sam?", target="I am Sam", seconds=sig["seconds"])
        for arm in ARMS:
            m = score(ref, rows[arm])
            self.assertEqual(m["negative"], 1)
            self.assertEqual(m["false_accept"], 0)
            self.assertEqual(m["exact"], 1)


class CaptureReportTests(unittest.TestCase):
    def value(self):
        track = dict(autoGainControl=None, echoCancellation=True, noiseSuppression=True,
                     sampleRate=48000, channelCount=1)
        return dict(initial=dict(prepare_ms=10, context_sample_rate=48000, track=dict(track)),
                    measurements=[dict(track=dict(track), graph_ms=2, first_chunk_ms=30,
                                       first_nonzero_ms=50, frames=48000, flush_ok=True,
                                       beginning_audible=True)])

    def test_numeric_only_and_review_required(self):
        from course_stt_record import validate_capture_probe
        v = self.value()
        self.assertEqual(validate_capture_probe(v), v)
        v["measurements"][0]["track"]["deviceId"] = "private"
        with self.assertRaises(ValueError):
            validate_capture_probe(v)
        v = self.value()
        v["measurements"][0]["beginning_audible"] = None
        with self.assertRaises(ValueError):
            validate_capture_probe(v)
