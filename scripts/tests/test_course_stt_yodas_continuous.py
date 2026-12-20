"""Офлайн-контракты: метки, реальные границы и блокировка неполных записей."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import course_stt_yodas_continuous as yc
import course_stt_yodas_review as yd


class ContinuousYodasTests(unittest.TestCase):
    def metadata(self, texts, duration=b"video-a 20\n"):
        raw=json.dumps([{"audio_id":"video-a","text":texts}],ensure_ascii=False).encode()
        return raw,duration

    def test_exact_timestamp_and_prior_match(self):
        uid="video-a-00000-00000100-00000350"
        raw,duration=self.metadata({uid:"Как переводится Am I right?",
                                   "video-a-00001-00000000-00000100":"Можно сказать Hi?",
                                   "video-a-00002-00001900-00002000":"Hello, пока",
                                   "other-00003-00000200-00000300":"Hi, привет"})
        rows,counts=yc.parse_metadata(raw,duration,"a",{uid:(0,"Как переводится Am I right?")})
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]["start_cs"],rows[0]["end_cs"]),(100,350))
        self.assertEqual(rows[0]["prior_index"],0)
        self.assertEqual(counts["invalid_or_no_margin"],2)
        self.assertEqual(counts["bad_id_or_text"],1)
        rows,_=yc.parse_metadata(raw,duration,"a",{uid:(0,"Другой текст Hi")})
        self.assertIsNone(rows[0]["prior_index"])

    def test_archive_budget_and_pair_preference(self):
        entries=[dict(audio="a",audio_bytes=11),dict(audio="b",audio_bytes=8),dict(audio="c",audio_bytes=7)]
        rows=[dict(archive="a",prior_index=0,group="v",tutor=True),
              dict(archive="b",prior_index=None,group="b",tutor=True),
              dict(archive="c",prior_index=1,group="c",tutor=True)]
        self.assertEqual(yc.choose_entry(entries,rows,10)["audio"],"c")
        self.assertIsNone(yc.choose_entry(entries,rows,6))

    def test_no_vad_fixed_real_padding(self):
        n=5*yc.RATE
        a,b=yc.RATE,3*yc.RATE
        lo,hi,status=yc.bounds(n,a,b)
        self.assertEqual((lo,hi,status),(a-8000,b+8000,"not_checked_by_vad"))

    def test_vad_can_extend_but_not_shrink_caption(self):
        n=100*yc.FRAME
        a,b=35*yc.FRAME,65*yc.FRAME
        probs=[.1]*100
        for i in range(20,80):probs[i]=.95
        lo,hi,status=yc.bounds(n,a,b,probs)
        self.assertEqual(status,"quiet_edges_detected")
        self.assertLessEqual(lo,15*yc.FRAME)
        self.assertGreaterEqual(hi,85*yc.FRAME)
        self.assertLessEqual(lo,a-round(.4*yc.RATE))
        self.assertGreaterEqual(hi,b+round(.4*yc.RATE))
        self.assertEqual(yc.bounds(n,a,b,[.99]*100),(0,n,"speech_or_uncertain_edge"))

    def test_decode_window_blocks_missing_samples(self):
        row=dict(start_cs=200,end_cs=300,video_seconds=10)
        with patch.object(yc.subprocess,"run",return_value=type("Result",(),{"stdout":bytes(32)})()) as run:
            with self.assertRaisesRegex(ValueError,"Неполное окно"):
                yc.decode_window(Path("sample.flac"),row)
            cmd=run.call_args.args[0]
            self.assertEqual(cmd[cmd.index("-i")+1],"sample.flac")
            self.assertIn("-xerror",cmd)

    def test_pcm_is_real_slice_and_comparison_is_original_timestamp(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d);(out/"audio").mkdir()
            a,b=16000,32000
            n=48000
            pcm=b"".join(struct.pack("<h",i%3000-1500) for i in range(n))
            data=dict(revision="r",dataset_license="cc-by-4.0",entry=dict(text="text",text_sha256="hash",duration_sha256="hash2"))
            row=dict(uid="v-0-100-200",prior_index=None,text="Hi привет",group="v")
            with patch.object(yc,"decode_window",return_value=(pcm,a,b,0.0)):
                result=yc.make_clip(out,data,row,Path("not-used.wav"),None,[])
            with wave.open(str(out/result["audio"]),"rb") as w:
                self.assertEqual(w.readframes(w.getnframes()),pcm[8000*2:40000*2])
            with wave.open(str(out/result["comparison_audio"]),"rb") as w:
                self.assertEqual(w.readframes(w.getnframes()),pcm[a*2:b*2])
            self.assertEqual(result["margin_left_ms"],500)
            self.assertEqual(result["margin_right_ms"],500)

    def test_clipped_does_not_enter_approved(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)
            row=dict(id="id",uid="v-0-100-200",group="v",kind="short_insert",prior_index=0,
                     text="Можно сказать Hi?",wav_sha256="hash")
            panel=dict(schema=yc.SCHEMA,rows=[row])
            yd.atomic(out/"panel.LOCAL.json",panel)
            decision=yd.validate_decision(row,dict(action="clipped",listened=True,wav_sha256="hash"))
            yd.export_reviews(out,panel,{"id":decision})
            self.assertEqual(yd.get(out/"approved.LOCAL.json")["rows"],[])
            self.assertEqual(yd.get(out/"approved.LOCAL.json")["schema"],yc.SCHEMA)
            share=yd.get(out/"share.json")
            self.assertEqual(share["prior_pair_decisions"],{"clipped":1})
            self.assertFalse(share["training_ready"])
