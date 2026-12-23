"""Offline A0 candidate plans; all audio in these tests is a byte fixture."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from a0_audio_plan import PATH,plans,select_jobs,segment_renderer
from audio_assets import recording_queue
from render_directions import a0_directions

class A0AudioPlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.queue=recording_queue(ROOT)
        cls.plans=plans(ROOT,cls.queue)
        cls.jobs={j["clip_id"]:j for j in cls.queue["jobs"] if j["level"]=="A0"}

    def test_scope_and_exact_current_jobs(self):
        self.assertEqual(len(self.jobs),51)
        self.assertEqual(set(self.plans),set(self.jobs))
        practice=select_jobs(self.queue,"practice")
        diagnostic=select_jobs(self.queue,"diagnostic")
        self.assertEqual(len(practice),15)
        self.assertEqual(len(diagnostic),36)
        recovery=select_jobs(self.queue,"recovery")
        self.assertEqual(len(recovery),18)
        self.assertTrue(all(j["source_kind"]=="recovery" for j in recovery))
        self.assertTrue(set(j["clip_id"] for j in recovery)<=set(j["clip_id"] for j in diagnostic))
        self.assertEqual({j["clip_id"] for j in practice+diagnostic},set(self.jobs))
        self.assertFalse(any(j["source_kind"] not in ("audio_unit","integrated") for j in practice))
        self.assertFalse(any(j["source_kind"] in ("audio_unit","integrated") for j in diagnostic))
        with self.assertRaises(ValueError):
            select_jobs(self.queue,"practice",["clip.exam.a0a.listening"])

    def test_structured_letters_numbers_and_contrasts(self):
        expected={
            "clip.en.a0.listening.01.o01.1":(["M.","I.","A."],500),
            "clip.en.a0.listening.01.o02.1":(["Thirteen.","Thirty.","Seventy-two."],1000),
            "clip.exam.a0b.listening":(["L.","I.","A.","M."],500),
            "clip.delayed.en.a0.listening.01.o01.v1":(["My name is Leo.","L.","E.","O."],500)}
        for cid,(parts,gap) in expected.items():
            segment=self.plans[cid]["segments"][0]
            self.assertEqual(segment["parts"],parts)
            self.assertEqual(segment["part_gap_ms"],gap)
        minimal=self.plans["clip.en.a0.phonology.02.o01.2"]
        self.assertEqual([x["parts"] for x in minimal["segments"]],
                         [["Teethe."],["West."],["Live."]])
        self.assertEqual(minimal["gap_ms"],900)

    def test_revised_diagnostic_segments_and_letters_are_current(self):
        contrast=self.plans["clip.delayed.en.a0.phonology.02.o01.v1"]
        self.assertEqual([x["parts"] for x in contrast["segments"]],[["Teeth."],["Vest."],["Sheep."]])
        self.assertEqual(len(contrast["instructions"]),3)
        self.assertEqual(contrast["gap_ms"],900)
        for cid,names in (
            ("clip.exam.a0a.integration",(["A.","N.","N.","A."],["H.","I.","L.","L."])),
            ("clip.recovery.en.a0.integration.01.o02.initial.v1",
                (["E.","M.","M.","A."],["R.","E.","E.","D."])),
        ):
            plan=self.plans[cid]
            self.assertEqual(len(plan["segments"]),4)
            self.assertEqual(len(plan["instructions"]),4)
            self.assertEqual([x["parts"] for x in plan["segments"][1:3]],list(names))
            self.assertEqual([x["part_gap_ms"] for x in plan["segments"][1:3]],[500,500])
            # All segments, not only the spelling segments, are consumed in order.
            calls=[]
            render=segment_renderer(self.jobs[cid],plan,
                lambda text,voice,rate:(calls.append(text) or b"\x01\x00"*4))
            for orig,instruction in zip(self.jobs[cid]["segments"],plan["instructions"]):
                render(orig["text"],"M1",instruction,16000)
            self.assertEqual(calls,[p for row in plan["segments"] for p in row["parts"]])
        # Every authored multi-letter spelling has one part per letter, not a
        # synthesized word that happens to resemble the name.
        import re
        for plan in self.plans.values():
            for seg in plan["segments"]:
                if re.fullmatch(r"[A-Z](?:-[A-Z])+[.!?]?",seg["text"].strip()):
                    self.assertEqual(seg["parts"],[x+"." for x in seg["text"].rstrip(".!?").split("-")])

    def test_reserve_audio_segments_have_independent_private_pauses(self):
        cid="clip.recovery.en.a0.listening.01.o01.initial.v1"
        reserve=self.plans[cid]
        self.assertEqual([x["parts"] for x in reserve["segments"]],[["N."],["I."],["N."],["A."]])
        self.assertEqual(reserve["gap_ms"],900)
        self.assertEqual(self.jobs[cid]["source_kind"],"recovery")
        self.assertNotEqual(self.jobs[cid]["script_sha256"],self.jobs["clip.exam.a0b.listening"]["script_sha256"])

    def test_callback_never_synthesizes_directions_or_combines_letters(self):
        cid="clip.en.a0.listening.01.o01.1"
        job,plan=self.jobs[cid],self.plans[cid]
        calls=[]
        pcm=b"\x01\x00"*4
        def synth(text,voice,rate):
            calls.append((text,voice,rate))
            return pcm
        render=segment_renderer(job,plan,synth)
        raw=render(job["segments"][0]["text"],"M1",plan["instructions"][0],16000)
        self.assertEqual(calls,[(part,"M1",16000) for part in ("M.","I.","A.")])
        self.assertEqual(raw,(pcm+b"\x00\x00"*8000)*2+pcm)
        with self.assertRaisesRegex(ValueError,"extra"):
            render("M-I-A.","M1",plan["instructions"][0],16000)
        render=segment_renderer(job,plan,synth)
        with self.assertRaisesRegex(ValueError,"differs"):
            render("B-E-N.","M1",plan["instructions"][0],16000)

    def test_changed_source_and_omitted_letter_rejected(self):
        cid="clip.en.a0.listening.01.o01.1"
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            path=root/PATH
            path.parent.mkdir(parents=True)
            original=json.loads((ROOT/PATH).read_bytes())
            direction=path.parent/"a0.json"
            direction.write_bytes((ROOT/"authoring/audio_render/a0.json").read_bytes())
            for field,value in (("source","M-A."),("parts",["M.","A."]),("parts",["I.","M.","A."])):
                data=copy.deepcopy(original)
                data["segmented_clips"][cid][0][field]=value
                path.write_text(json.dumps(data),encoding="utf-8")
                with self.assertRaisesRegex(ValueError,"segmentation"):
                    plans(root,self.queue)

            data=copy.deepcopy(original)
            data["segmented_clips"].pop(cid)
            path.write_text(json.dumps(data),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"letter segmentation"):
                plans(root,self.queue)
            integration="clip.exam.a0a.integration"
            data=copy.deepcopy(original)
            data["segmented_clips"][integration][1]["segment_index"]=1
            path.write_text(json.dumps(data),encoding="utf-8")
            with self.assertRaisesRegex(ValueError,"segmentation"):
                plans(root,self.queue)

if __name__=="__main__":
    unittest.main()
