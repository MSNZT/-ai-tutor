"""Модель-независимые контракты отбора, лимитов и человеческой проверки."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import course_stt_yodas_review as yd


class YodasReviewTests(unittest.TestCase):
    def row(self, uid, text="Можно сказать Hi?", archive="a"):
        return dict(uid=uid, group=yd.source_group(uid), text=text,
                    kind=yd.mixed_kind(text), tutor=True, archive=archive)

    def test_caption_contract_and_no_language_guess(self):
        raw=("video_a-00000-00000100-00000300 Как переводится Am I right?\n"
             "video_b-00000-00000100-00000300 Нормально.\n"
             "video_c-00000-00000100-00000300 Слово hello 你好\n"
             "video_d-00000-00000100-00000300 Hello, как дела?\n"
             "unknown Hi привет\n").encode()
        rows,counts=yd.parse_text(raw,"one")
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]["text"],"Как переводится Am I right?")
        self.assertEqual(rows[1]["kind"],"en_first")
        self.assertEqual(counts["unknown_group"],1)
        self.assertIsNone(yd.mixed_kind("Адрес https://example.com"))
        self.assertIsNone(yd.mixed_kind("Hola ёй 漢"))
        self.assertEqual(yd.mixed_kind("Можно сказать Hi?"),"short_insert")

    def test_duplicate_caption_id_is_blocker(self):
        with self.assertRaises(ValueError):
            yd.parse_text(b"x-0-1-2 first\nx-0-1-2 second\n","a")

    def test_balance_and_group_cap(self):
        rows=[self.row(f"a-0-{i}-{i+1}",f"Можно сказать Hi {i}?") for i in range(10)]
        rows += [self.row("b-0-1-2","Hello, что это?"),
                 self.row("c-0-1-2","Как переводится Am I right?")]
        chosen=yd.select_rows(rows,12,per_group=2)
        self.assertEqual(len(chosen),4)
        self.assertEqual({r["kind"] for r in chosen},set(yd.KINDS))
        self.assertEqual(sum(r["group"]=="a" for r in chosen),2)

    def test_budget_and_no_download_of_empty_archives(self):
        entries=[dict(audio="a",audio_bytes=700),dict(audio="b",audio_bytes=400),
                 dict(audio="c",audio_bytes=300)]
        rows=[self.row("v-0-1-2",archive="a"),
              self.row("x-0-1-2","Почему Hi?",archive="b")]
        result=yd.choose_archives(entries,rows,1000,2)
        self.assertEqual(len(result),1)
        self.assertLessEqual(sum(e["audio_bytes"] for e in result),1000)
        self.assertNotIn("c",[e["audio"] for e in result])
        self.assertEqual(yd.choose_archives(entries,rows,299,2),[])

    def test_listen_gate_and_verbatim_correction(self):
        row=dict(text="Почему нельзя сказать I am agree?",wav_sha256="hash")
        req=dict(action="accept",text=row["text"],listened=True,wav_sha256="hash")
        self.assertEqual(yd.validate_decision(row,req)["text"],row["text"])
        for bad in (dict(listened=False),dict(wav_sha256="other"),dict(text="Почему нельзя сказать I agree?")):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                yd.validate_decision(row,dict(req,**bad))
        corrected=dict(req,action="edit",text="Почему нельзя сказать I is agree?")
        self.assertEqual(yd.validate_decision(row,corrected)["text"],corrected["text"])
        with self.assertRaises(ValueError):
            yd.validate_decision(row,dict(req,action="edit",text="Просто русский текст"))
        self.assertEqual(yd.validate_decision(row,dict(req,action="unclear"))["text"],"")

    def test_export_only_approved_and_not_training_ready(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)
            rows=[dict(self.row(f"v{i}-0-1-2",f"Можно сказать Hi {i}?"),
                       id=f"id{i}",wav_sha256=str(i)) for i in range(3)]
            panel=dict(rows=rows)
            yd.atomic(out/"panel.LOCAL.json",panel)
            decisions={"id0":yd.validate_decision(rows[0],dict(action="accept",
                        text=rows[0]["text"],listened=True,wav_sha256="0")),
                       "id1":yd.validate_decision(rows[1],dict(action="reject",
                        listened=True,wav_sha256="1"))}
            yd.export_reviews(out,panel,decisions)
            approved=yd.get(out/"approved.LOCAL.json")
            self.assertEqual([r["id"] for r in approved["rows"]],["id0"])
            self.assertFalse(approved["training_ready"])
            self.assertEqual(yd.get(out/"share.json")["reviewed"],2)

    def test_metadata_plan_uses_separate_files(self):
        class FakeFile:
            def __init__(self,path,size):
                self.path,self.size=path,size
        class API:
            def list_repo_tree(self,repo,path_in_repo,**kw):
                return [FakeFile(path_in_repo+"/text/00000000.txt",100),
                        FakeFile(path_in_repo+"/audio/00000000.tar.gz",500),
                        FakeFile(path_in_repo+"/text/00000001.txt",100)]
        entries=yd.files_for(API(),"r")
        chosen=yd.scan_entries(entries,200,2)
        self.assertEqual(len(chosen),2)
        self.assertTrue(all(x["text"].endswith(".txt") for x in chosen))
        self.assertTrue(all(x["audio"].endswith(".tar.gz") for x in chosen))

    def test_direct_seekable_m4a_input(self):
        import subprocess
        with tempfile.TemporaryDirectory() as d:
            dst=Path(d)/"clip.wav"
            with patch.object(yd.subprocess,"run",side_effect=subprocess.CalledProcessError(1,"ffmpeg")) as run:
                self.assertEqual(yd.decode_member(b"audio",".m4a",dst),(None,"decode_error"))
            cmd=run.call_args.args[0]
            self.assertNotEqual(cmd[cmd.index("-i")+1],"pipe:0")
            self.assertIn("-xerror",cmd)
