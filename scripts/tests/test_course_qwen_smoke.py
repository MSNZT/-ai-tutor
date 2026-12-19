"""Verify the native smoke selection, parity and cleanup without MLX."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
import wave
import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
from course_qwen_smoke import SLICES, run, select_cases, sha
from course_qwen_runtime import REVISION,VERSIONS

class FixtureBackend:
    def __init__(self,mismatch=False):
        self.proc=None
        self.calls=0
        self.mismatch=mismatch
    def start(self):
        self.proc=SimpleNamespace(pid=123)
        return {"revision":REVISION,"versions":VERSIONS}
    def recognize(self,audio,target):
        assert target=="en" and len(audio)==16000
        index=self.calls
        self.calls+=1
        if index==len(SLICES)-1:return None
        return SimpleNamespace(text="mismatch" if self.mismatch else "private hypothesis")
    def close(self):
        self.proc=None

class SmokeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        source=self.root/"source"
        (source/"audio").mkdir(parents=True)
        (self.root/"runs").mkdir()
        pcm=np.tile(np.array([100,-100],dtype="<i2"),8000).tobytes()
        refs=[]
        blind=[]
        self.first=None
        for i,label in enumerate(SLICES):
            # CV6 IDs differ from the diagnostic hashes.
            rid=f"cv6-{label[-2:]}-{i:018x}" if label.startswith("long_") else f"{i:020x}"
            path=source/"audio"/(rid+".wav")
            with wave.open(str(path),"wb") as w:
                w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(pcm)
            if self.first is None:self.first=path
            item={"id":rid,"panel":"diagnostic","file":"audio/"+path.name,
                  "sha256":sha(pcm),"context_mode":False}
            blind.append(item)
            refs.append({**item,"slice":label,"seconds":1.0,"reference":"never pass this target"})
            self.write("runs/"+rid+".json",{"id":rid,"signal":{"constant":False},
                "attempts":{"neutral":{"text":"" if label=="noise_control" else "private hypothesis","error":None}}})
        self.write("blind.json",blind)
        self.write("references.json",refs)
        self.write("sources.json",{"diagnostic":{"root":str(source)}})
        self.write("header.json",{"fingerprint":{"queue_sha256":sha((self.root/"blind.json").read_bytes()),
                                                  "revision":REVISION,"runtime":VERSIONS}})
        self.write("complete.json",{"count":len(blind)})

    def write(self,path,value):
        (self.root/path).write_text(json.dumps(value))

    def test_selects_six_and_prints_no_private_hypotheses(self):
        cases=select_cases(self.root)
        self.assertEqual([x[0] for x in cases],list(SLICES))
        backend=FixtureBackend()
        output=[]
        self.assertEqual(run(self.root,backend,output.append),0)
        self.assertEqual(backend.calls,6)
        self.assertIsNone(backend.proc)
        self.assertNotIn("private hypothesis","".join(output))
        self.assertNotIn("never pass this target","".join(output))
        self.assertEqual(json.loads(output[-1])["parity"],6)

    def test_mismatch_is_not_success_and_worker_closes(self):
        backend=FixtureBackend(mismatch=True)
        output=[]
        self.assertEqual(run(self.root,backend,output.append),1)
        self.assertIsNone(backend.proc)
        self.assertEqual(json.loads(output[-1])["parity"],1)

    def test_changed_pcm_fails_before_model_start(self):
        with wave.open(str(self.first),"wb") as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(b"\0\0"*16000)
        backend=FixtureBackend()
        with self.assertRaisesRegex(ValueError,"hash mismatch"):
            run(self.root,backend,lambda _:None)
        self.assertIsNone(backend.proc)
        self.assertEqual(backend.calls,0)

    def test_changed_manifest_rejected(self):
        with (self.root/"blind.json").open("a") as f:f.write(" ")
        with self.assertRaisesRegex(ValueError,"identity"):
            select_cases(self.root)

if __name__=="__main__":
    unittest.main(verbosity=2)
