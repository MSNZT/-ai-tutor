"""Модель-независимые контракты SwitchLingua train-only и внешнего разделения."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import course_stt_switchlingua_adapter as sl


class SwitchLinguaAdapterTests(unittest.TestCase):
    def setUp(self):
        self.header=["file_name","text","first_language","second_language"]
        self.index=[
            {"path":"Russian/0_0.m4a","context":0,"turn":0},
            {"path":"Russian/1_0.m4a","context":1,"turn":0},
            {"path":"Russian/1_0 2.m4a","context":1,"turn":0},
            {"path":"Russian/2_0.m4a","context":2,"turn":0},
        ]

    def test_exact_filename_and_duplicate_turn(self):
        rows=[
            ["0_0.m4a","Можно сказать Hi?","Russian","English"],
            ["Russian/1_0.m4a","Скажи Hello","Russian","English"],
            ["2_0.m4a","Hello there, как дела?","Russian","English"],
        ]
        data, skipped=sl.exact_rows(self.header,rows,self.index)
        self.assertEqual(len(data),2)
        self.assertEqual(skipped["ambiguous_turn"],1)
        self.assertEqual(data[0]["remote"],"Russian/0_0.m4a")
        self.assertTrue(all(r["split"]=="train" and r["speaker"] is None for r in data))
        self.assertTrue(all(r["label_kind"]=="read_script_unverified" for r in data))

    def test_never_infer_id_or_language(self):
        for row in (["0","Можно Hi?","Russian","English"],
                    ["0_0.m4a","Можно Hi?","Spanish","English"],
                    ["../0_0.m4a","Можно Hi?","Russian","English"]):
            with self.subTest(row=row), self.assertRaises(ValueError):
                sl.exact_rows(self.header,[row],self.index)

    def test_text_filter_and_matrix(self):
        self.assertEqual(sl.text_label("Я сказал **Hi**. I is Alex."),"Я сказал Hi. I is Alex.")
        self.assertEqual(sl.text_label("Hello"),"")
        self.assertEqual(sl.text_label("Привет Hello 中文"),"")
        self.assertEqual(sl.matrix_language("I am very happy, понимаешь?"),"en")
        self.assertEqual(sl.matrix_language("Я хотел сказать Hi"),"ru")

    def test_external_split_no_text_leakage(self):
        rows=[dict(id=str(i),text=f"Я сказал Hi {i}") for i in range(128)]
        dev,test=sl.split_external(rows)
        self.assertEqual((len(dev),len(test)),(48,80))
        self.assertTrue({sl.key(r["text"]) for r in dev}.isdisjoint(sl.key(r["text"]) for r in test))
        self.assertEqual(sl.split_external(list(reversed(rows))),(dev,test))

    def test_seekable_m4a_input(self):
        source=Path("/cache/audio.m4a")
        with patch.object(sl.subprocess,"run",return_value=Mock(stdout=b"pcm")) as run:
            self.assertEqual(sl.decode_source(source),b"pcm")
        cmd=run.call_args.args[0]
        self.assertEqual(cmd[cmd.index("-i")+1],str(source))
        self.assertIn("-xerror",cmd)
        self.assertNotIn("input",run.call_args.kwargs)

    def test_full_pcm_duration_not_truncated(self):
        pcm=lambda seconds: bytes(int(seconds*sl.ft.RATE)*2)
        self.assertEqual(sl.pcm_rejection(pcm(.1),None),"too_short")
        self.assertIsNone(sl.pcm_rejection(pcm(15),15))
        self.assertEqual(sl.pcm_rejection(pcm(40.1),41),"too_long")
        self.assertEqual(sl.pcm_rejection(pcm(4),10),"duration_mismatch")
        self.assertEqual(sl.pcm_rejection(b"x",None),"invalid_pcm")

    def test_duration_summary_and_token_limit(self):
        stats=sl.duration_summary([None,1,13,40.1])
        self.assertEqual((stats["n"],stats["median"],stats["buckets"]["40+"]),(3,13,1))
        sl.ft.check_sequence_length({},448)
        with self.assertRaises(sl.ft.TrainingSequenceTooLong):
            sl.ft.check_sequence_length({},449)
        sl.ft.check_sequence_length({"sequence_budget":768},768)
        with self.assertRaises(sl.ft.TrainingSequenceTooLong):
            sl.ft.check_sequence_length({"sequence_budget":768},769)
        with self.assertRaises(ValueError):
            sl.ft.check_sequence_length({"sequence_budget":1000},1)
