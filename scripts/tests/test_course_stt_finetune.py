"""Модель-независимые регрессии изолированного smoke; запуск на Mac."""
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from course_stt_finetune import (REVISION, answer_tokens, index_tables, native_lora_class,
                                 pcm_wave, sha, usable_en, validate_prepared, update_lora)


class FinetuneContractTests(unittest.TestCase):
    def tables(self, tables):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "fixture.tar.gz"
            with tarfile.open(path, "w:gz") as tf:
                for name, content in tables.items():
                    raw = content.encode()
                    info = tarfile.TarInfo(name)
                    info.size = len(raw)
                    tf.addfile(info, io.BytesIO(raw))
            with tarfile.open(path, "r:gz") as tf:
                return index_tables(tf, tf.getmembers())

    def test_only_explicit_split(self):
        rows, counts = self.tables({
            "all.tsv": "audio_file\ttranscription\tclient_id\tsplit\tduration_ms\n"
                       "a.mp3\tHi\ta\ttrain\t1000\n"
                       "b.mp3\tHi\tb\ttest\t1000\n"
                       "c.mp3\tHi\tc\t\t1000\n",
            "dev.tsv": "audio_file\ttranscription\tclient_id\tduration_ms\n"
                       "d.mp3\tHello\td\t1000\n",
        })
        self.assertEqual(counts, {"train": 1, "test": 1, "dev": 1})
        self.assertNotIn("c.mp3", rows)
        self.assertEqual(rows["b.mp3"]["split"], "test")

    def test_conflicting_split_fails(self):
        with self.assertRaises(ValueError):
            self.tables({"train.tsv": "audio_file\ttranscription\tclient_id\tsplit\n"
                                      "a.mp3\tHi\ta\ttest\n"})

    def test_conflicting_duplicate_fails(self):
        head = "audio_file\ttranscription\tclient_id\n"
        with self.assertRaises(ValueError):
            self.tables({"train.tsv": head + "a.mp3\tHi\ta\n",
                         "test.tsv": head + "a.mp3\tHi\ta\n"})

    def test_target_first_token_supervised_and_eos(self):
        inputs, offset, labels = answer_tokens([3, 5, 6], [7, 8, 9])
        self.assertEqual(inputs, [3, 5, 6, 7, 8])
        self.assertEqual(offset, 2)
        self.assertEqual(labels, [7, 8, 9])
        self.assertEqual(len(inputs) - offset, len(labels))

    def test_do_not_correct_learner_or_admit_annotation(self):
        self.assertTrue(usable_en("Am I Sam?"))
        self.assertTrue(usable_en("I'm um, Sam."))
        self.assertFalse(usable_en("[silence]"))
        self.assertFalse(usable_en("Hi [noise]"))
        self.assertFalse(usable_en("Привет"))
        self.assertFalse(usable_en("<|im_end|>"))

    def test_resume_prepared_rejects_modified_pcm(self):
        with tempfile.TemporaryDirectory() as d:
            output = Path(d)
            (output / "audio").mkdir()
            rows = []
            for i in range(4):
                name = f"clip{i}.mp3"
                uid = "train-cv6-en-" + sha(name.encode())[:18]
                path = output / "audio" / (uid + ".wav")
                pcm = bytes([i + 1, 0]) * 16000
                pcm_wave(path, pcm)
                rows.append(dict(id=uid, audio=str(path), sha256=sha(pcm), seconds=1.,
                                 text="Hi", language="en", split="train",
                                 source="common_voice_spontaneous_6.0", license="CC0-1.0",
                                 source_file=name, group=str(i)))
            summary = dict(archive_sha256="fixture", prepared=4, smoke=4)
            for name, value in {
                "data-summary.json": summary, "train.LOCAL.json": rows, "smoke.LOCAL.json": rows,
                "share.json": dict(revision=REVISION, purpose="engineering_smoke",
                                   status="blocked", data=summary),
                "sources.json": dict(en=dict(sha256="fixture")),
            }.items():
                (output / name).write_text(json.dumps(value))
            self.assertEqual(validate_prepared(output, output), summary)
            pcm_wave(Path(rows[0]["audio"]), b"\x08\x00" * 16000)
            with self.assertRaisesRegex(ValueError, "аудио изменилось"):
                validate_prepared(output, output)

    def test_native_lora_quantized_zero_gradient_and_disable(self):
        try:
            import mlx.core as mx
            import mlx.nn as nn
            import mlx.optimizers as optim
            from mlx.utils import tree_flatten
        except ImportError:
            self.skipTest("MLX доступен в отдельном окружении Qwen")
        base = nn.QuantizedLinear.from_linear(nn.Linear(64, 64), group_size=64, bits=8)
        x = mx.ones((1, 64), dtype=mx.float32)
        original = base(x)
        mx.eval(original)
        adapter = native_lora_class()(base, rank=4)
        adapter.freeze()
        adapter.unfreeze(keys=["lora_a", "lora_b"], recurse=False, strict=True)
        self.assertEqual(set(dict(tree_flatten(adapter.trainable_parameters()))), {"lora_a", "lora_b"})
        self.assertTrue(bool(mx.all(adapter(x) == original).item()))
        loss, grad = nn.value_and_grad(adapter, lambda m: mx.sum(m(x)))(adapter)
        self.assertTrue(bool(mx.all(mx.isfinite(grad["lora_b"])).item()))
        self.assertTrue(bool(mx.any(grad["lora_b"] != 0).item()))
        class Wrapper:
            # Как Model из MLX Audio: делегирует методы, но не __getitem__.
            def __getattr__(self, name):
                return getattr(adapter, name)

        wrapped = Wrapper()
        optimizer = optim.Adam(learning_rate=0.01)
        with self.assertRaisesRegex(RuntimeError, "Градиенты не совпадают"):
            update_lora(wrapped, optimizer, {"lora_a": grad["lora_a"]})
        update_lora(wrapped, optimizer, grad)
        mx.eval(adapter.parameters(), optimizer.state)
        self.assertTrue(bool(mx.any(adapter.lora_b != 0).item()))
        adapter._enabled = False
        self.assertTrue(bool(mx.all(adapter(x) == original).item()))
