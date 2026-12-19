"""Регрессии наблюдателя и отделения калибровки от проверки, без загрузки MLX."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from course_stt_confidence import (observe_stream, summarize_trace, selection,
                                   aggregate, fit_threshold, auc)


class Tokenizer:
    pieces = {1: "language", 2: " English", 3: "<asr_text>", 4: "Am",
              5: " I", 6: " Alex", 7: "?", 8: " Spanish", 99: "<|im_end|>"}

    def decode(self, ids, **kwargs):
        return "".join(self.pieces[i] for i in ids)


class Model:
    def stream_generate(self, audio, sampler=None):
        yield 1, [1., 2.]
        yield 2, [3., 4.]


def row(i, lp, exact, subset="calibration", *, kind="verbatim",
        status="observed", parity=True, false_accept=0):
    return dict(id=str(i), parity=parity, status=status,
                features=None if lp is None else dict(min_logp=lp, mean_logp=lp,
                                                       first_logp=lp, min_margin=1.),
                score=dict(subset=subset, slice="short_en", seconds=.9,
                           error=False, exact_n=int(kind=="verbatim"), exact=exact,
                           false_accept=false_accept, noise=int(kind=="noise"),
                           outside=int(kind=="outside")))


class ConfidenceTests(unittest.TestCase):
    def test_observer_preserves_generator_and_restores_method(self):
        model = Model()
        original = Model.stream_generate
        baseline = list(model.stream_generate(None))
        with observe_stream(model, lambda t, lp: (t, lp[0])) as seen:
            self.assertEqual(list(model.stream_generate(None)), baseline)
            self.assertEqual(list(Model().stream_generate(None)), baseline)
        self.assertEqual(seen, [[(1, 1.), (2, 3.)]])
        self.assertIs(Model.stream_generate, original)

    def test_missing_hook_and_exception_restore(self):
        original = Model.stream_generate
        with self.assertRaises(RuntimeError):
            with observe_stream(Model(), lambda t, lp: t):
                pass
        self.assertIs(Model.stream_generate, original)
        model = Model()
        def bad(t, lp):
            raise ValueError("observer")
        with self.assertRaises(ValueError):
            with observe_stream(model, bad):
                list(model.stream_generate(None))
        self.assertIs(Model.stream_generate, original)

    def test_header_eos_not_scored_and_exact_body(self):
        stream = [(1, -8., .1), (2, -8., .1), (3, -8., .1),
                  (4, -.1, 3.), (5, -.8, 1.), (6, -.2, 2.), (7, -.1, 3.),
                  (99, -10., .01)]
        features, status = summarize_trace([stream], Tokenizer(), {99}, "Am I Alex?")
        self.assertEqual(status, "observed")
        self.assertEqual(features["tokens"], 4)
        self.assertEqual(features["min_logp"], -.8)
        self.assertEqual(features["first_logp"], -.1)
        self.assertEqual(features["min_margin"], 1.)
        self.assertEqual(summarize_trace([stream], Tokenizer(), {99}, "I am Alex?"),
                         (None, "body_unverified"))
        self.assertEqual(summarize_trace([stream[3:]], Tokenizer(), {99}, "Am I Alex?"),
                         (None, "header_unverified"))

    def test_outside_header_excluded_even_if_text_is_latin(self):
        stream = [(1, -.1, 3.), (8, -.1, 3.), (3, -.1, 3.),
                  (4, -.1, 3.), (5, -.1, 3.)]
        self.assertEqual(summarize_trace([stream], Tokenizer(), {99}, "Am I"),
                         (None, "outside_or_unknown_header"))

    def test_empty_stream_can_be_valid_immediate_eos(self):
        class Empty:
            def stream_generate(self, audio, sampler=None):
                yield from ()
        model = Empty()
        with observe_stream(model, lambda t, lp: t) as seen:
            self.assertEqual(list(model.stream_generate(None)), [])
        self.assertEqual(seen, [[]])

    def test_threshold_uses_calibration_only_and_does_not_authorize_release(self):
        calibration = [row(i, -.1, 1) for i in range(25)]
        calibration += [row(100, -2., 0)]
        self.assertEqual(fit_threshold(calibration), -.1)
        holdout = [row(200, -.01, 0, "holdout")]
        aggregate_report = aggregate(calibration + holdout)
        self.assertEqual(aggregate_report["threshold"], -.1)
        self.assertEqual(aggregate_report["metrics"]["holdout"]["wrong"], 1)
        self.assertEqual(aggregate_report["release"], "not_authorized")

    def test_noise_outside_false_accept_and_no_signal_never_hidden(self):
        calibration = [row(i, -.1, 1) for i in range(25)]
        for kind in ("noise", "outside"):
            self.assertIsNone(fit_threshold(calibration + [row(40, -.01, 0, kind=kind)]))
        self.assertIsNone(fit_threshold(calibration + [row(40, -.01, 0, false_accept=1)]))
        self.assertIsNone(fit_threshold(calibration + [row(i+100, None, 1) for i in range(30)]))
        self.assertEqual(selection([row(1, None, 0)], -.1)["rejected_wrong"], 1)

    def test_wrong_learner_answer_can_be_correctly_transcribed(self):
        # Метка exact относится к эталону сказанного, а не ключу задания.
        r = row(9, -.1, 1)
        self.assertEqual(selection([r], -.2)["correct"], 1)
        self.assertEqual(auc([r, row(2, -.8, 0)], "min_logp")["auc"], 1.)

    def test_any_parity_mismatch_prevents_threshold(self):
        calibration = [row(i, -.1, 1) for i in range(25)]
        self.assertIsNone(aggregate(calibration + [row(40, -.1, 1, "live",
                                                       parity=False)])["threshold"])


if __name__ == "__main__":
    unittest.main()
