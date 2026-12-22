"""Model-free contracts; no MLX, network or speech generation."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qwen_tts_audition as audition


class AuditionContractTests(unittest.TestCase):
    def test_stream_timing_uses_pcm_not_only_generation_speed(self):
        # Playback started at 200 ms; second block comes 100 ms before
        # the first runs out, third arrives 150 ms after both run out.
        metrics = audition.timing_summary([(0.2, 24000), (1.1, 12000), (1.85, 24000)], 2.0, 24000)
        self.assertEqual(metrics["first_audio_ms"], 200)
        self.assertEqual(metrics["audio_s"], 2.5)
        self.assertEqual(metrics["rtf"], 0.8)
        self.assertEqual(metrics["realtime_x"], 1.25)
        self.assertEqual(metrics["estimated_extra_buffer_ms"], 150)
        self.assertEqual(metrics["chunks"], 3)

    def test_missing_or_invalid_audio_metrics_are_rejected(self):
        for chunks, finish, rate in (
            ([], 1, 24000), ([(0.2, 0)], 1, 24000), ([(1, 1), (0.1, 1)], 2, 24000),
            ([(1, 1)], 0.1, 24000), ([(float("nan"), 1)], 1, 24000),
            ([(0.2, 1)], 1, 0),
        ):
            with self.subTest(chunks=chunks, finish=finish, rate=rate):
                with self.assertRaises(ValueError):
                    audition.timing_summary(chunks, finish, rate)

    def test_only_unchanged_generated_reference_is_valid(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "warm.wav"
            audition.write_wav(path, b"\x00\x01" * 240, 24000)
            row = {"id": "warm", "status": "generated", "text": audition.REFERENCE,
                   "file": "warm.wav", "sha256": audition.sha256(path)}
            report = {"schema_version": 1, "mode": "design", "results": [row]}
            (root / "report.json").write_text(json.dumps(report))
            self.assertEqual(audition.reference_from_design(root, "warm")[1], audition.REFERENCE)
            with self.assertRaises(ValueError):
                audition.reference_from_design(root, "lively")
            path.write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError, "изменён"):
                audition.reference_from_design(root, "warm")

    def test_panel_has_language_switch_and_same_text_for_speed_comparison(self):
        cases = {cid: (lang, text, speed) for cid, lang, text, speed in audition.CASES}
        self.assertEqual(len(cases), len(audition.CASES))
        self.assertEqual(cases["en_phrase"][:2], cases["en_slow_request"][:2])
        self.assertNotEqual(cases["en_phrase"][2], cases["en_slow_request"][2])
        self.assertEqual({lang for lang, _, _ in cases.values()}, {"English", "Russian", "auto"})
        for cid in ("mixed_example", "mixed_grammar", "mixed_question"):
            lang, text, _ = cases[cid]
            self.assertEqual(lang, "auto")
            self.assertRegex(text, "[А-Яа-я]")
            self.assertRegex(text, "[A-Za-z]")


if __name__ == "__main__":
    unittest.main()
