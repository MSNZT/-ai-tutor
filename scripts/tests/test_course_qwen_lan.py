"""Loopback HTTP -> remote PCM -> course capture -> resident Qwen IPC.

The network, request protocol, capture/confirmation and Qwen client are real.
Only the MLX model output and the existing voice checkout's PCM helper are
fixtures. No course DB, cloud calls, microphone or TTS is required.
"""
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import Future
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import numpy as np

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT)]
from course_lan import Server, Worker
from course_remote_audio import RemoteAudio
from course_voice_io import VoiceBranchIO
from course_qwen_runtime import QwenSTT, REVISION, VERSIONS
from course.desktop_protocol import DesktopPort, SessionControl
from course.desktop_lesson import DesktopLesson

FAKE = '''
import base64,json,os,struct,sys,time,pathlib
assert "DEEPSEEK_API_KEY" not in os.environ
print(json.dumps({"event":"ready","revision":%r,"versions":%r}),flush=True)
for line in sys.stdin:
    r=json.loads(line)
    assert set(r)=={"id","pcm"}
    audio=base64.b64decode(r["pcm"],validate=True)
    assert len(audio)==32000
    marker=struct.unpack_from("<h",audio)[0]
    if marker>8000:
        pathlib.Path(%r).touch()
        time.sleep(20)
    if marker>4000:
        sys.exit(9)
    text="" if marker>1700 else "Can you repeat, только медленнее?"
    print(json.dumps({"event":"result","id":r["id"],"text":text}),flush=True)
'''

def pcm16(raw):
    # Same numeric conversion as the voice-first checkout; reject nonfinite
    # input, do not boost quiet audio or insert an expected text.
    x=np.asarray(raw,dtype=np.float32).reshape(-1)
    if not np.isfinite(x).all():
        raise ValueError("Non-finite audio")
    return (np.clip(x,-1,1)*32767).astype("<i2")

def signal(value):
    return np.tile(np.array([value,-value],dtype="<i2"),8000).tobytes()

class PortPipe:
    def __init__(self,port):
        self.port=port
    def write(self,line):
        self.port.receive(json.loads(line))
    def flush(self):
        pass

class QwenLANTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.spool=tempfile.TemporaryDirectory(dir=self.tmp.name)
        self.worker=Worker(ROOT)
        self.worker.spool=self.spool
        self.worker.running=True
        self.worker.generation=1
        self.port=DesktopPort(io.StringIO(),self.worker.emit)
        self.worker.process=SimpleNamespace(stdin=PortPipe(self.port))
        self.server=Server(("127.0.0.1",0),self.worker,"fixture-token")
        self.thread=threading.Thread(target=self.server.serve_forever,
                                     kwargs={"poll_interval":.03},daemon=True)
        self.thread.start()
        self.url="http://127.0.0.1:"+str(self.server.server_address[1])
        self.marker=Path(self.tmp.name)/"decoding"
        script=Path(self.tmp.name)/"fake.py"
        script.write_text(FAKE%(REVISION,VERSIONS,str(self.marker)))
        self.backend=QwenSTT(python=sys.executable,worker=script,
                              check=self.port.checkpoint,startup_timeout=3,timeout=4)
        voice=VoiceBranchIO.__new__(VoiceBranchIO)
        self.voice=voice
        voice.io=SimpleNamespace(stt=self.backend)
        voice.stt_backend="qwen"
        voice.remote_capture=RemoteAudio(self.port,self.spool.name,60).capture
        voice.capture_interactive=voice.capture
        voice.capture_observer=None
        voice.confirm_always=True
        voice.auto_retry_uncertain=True
        voice.guided_short=False
        voice.guided_spelling=False
        voice.guided_active=True
        voice.manual_port=None
        voice.capture_status="idle"
        voice.write=lambda text:None
        self.transcripts=[]
        def transcript(text,automatic):
            self.transcripts.append((text,automatic))
            self.worker.emit({"event":"transcript","text":text,"automatic":automatic})
        voice.on_transcript=transcript
        def read(_):
            action,text=self.port.ask("confirm",("confirm","discard"),text=self.transcripts[-1][0])
            return text if action=="confirm" else "/discard"
        voice.read=read
        # Exercise the actual lesson capture/phase/measurement methods without
        # constructing a database or provider.
        self.host=DesktopLesson.__new__(DesktopLesson)
        self.host.port=self.port
        self.host.io=voice
        self.host.report=None
        self.host.current_task="fixture.task"
        voice.measure=self.host.measure
        self.modules=patch.dict(sys.modules,{"ai_tutor.audio.processing":SimpleNamespace(pcm16=pcm16)})
        self.modules.start()
        self.threads=[]

    def tearDown(self):
        self.port.receive({"action":"finish"})
        for thread in self.threads:
            thread.join(5)
        self.backend.close()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(1)
        self.modules.stop()
        self.spool.cleanup()
        self.tmp.cleanup()

    def request(self,path,body=None):
        headers={"Authorization":"Bearer fixture-token"}
        if isinstance(body,dict):
            body=json.dumps(body).encode()
            headers["Content-Type"]="application/json"
        with urlopen(Request(self.url+path,data=body,headers=headers),timeout=4) as response:
            return json.loads(response.read())

    def command(self,action,request=None,text=""):
        body={"action":action,"generation":1}
        if request is not None:
            body.update(id=request["id"],text=text)
        return self.request("/api/command",body)

    def next_request(self,kind,after=0):
        with self.worker.condition:
            self.assertTrue(self.worker.condition.wait_for(
                lambda:self.worker.request and self.worker.request["id"]>after,timeout=5))
            req=dict(self.worker.request)
        self.assertEqual(req["kind"],kind)
        return req

    def capture(self):
        future=Future()
        def run():
            try:future.set_result(self.host.raw_capture(allow_question=True))
            except BaseException as exc:future.set_exception(exc)
        thread=threading.Thread(target=run,daemon=True)
        self.threads.append(thread)
        thread.start()
        return future

    def upload(self,req,raw):
        self.assertTrue(self.request("/api/voice?id=%d&generation=1"%req["id"],raw)["ok"])

    def successful_turn(self,future,req,corrected="Can you repeat that more slowly?"):
        self.upload(req,signal(1000))
        confirm=self.next_request("confirm",req["id"])
        self.assertEqual(confirm["text"],"Can you repeat, только медленнее?")
        self.command("confirm",confirm,corrected)
        result=future.result(timeout=5)
        self.assertEqual(result["text"],corrected)
        self.assertTrue(result["confirmed"])
        self.assertTrue(result["transcript_reviewed"])
        self.assertTrue(result["wav"].startswith(b"RIFF"))
        self.assertEqual(list(Path(self.spool.name).iterdir()),[])

    def test_mobile_confirmation_and_resident_worker_for_two_turns(self):
        one=self.capture()
        req=self.next_request("remote_capture")
        self.successful_turn(one,req)
        pid=self.backend.proc.pid
        two=self.capture()
        req=self.next_request("remote_capture",req["id"])
        self.successful_turn(two,req)
        self.assertEqual(self.backend.proc.pid,pid)
        self.assertEqual(len(self.transcripts),2)
        self.assertTrue(all(not automatic for _,automatic in self.transcripts))

    def test_guided_mixed_speech_passes_to_planner_without_confirmation(self):
        self.host.io.confirm_always=False
        future=self.capture()
        req=self.next_request("remote_capture")
        self.upload(req,signal(1000))
        result=future.result(timeout=5)
        self.assertEqual(result["text"],"Can you repeat, только медленнее?")
        self.assertTrue(result["confirmed"])
        self.assertFalse(result["transcript_reviewed"])
        self.assertEqual(self.transcripts,[(result["text"],True)])

    def test_silence_discard_and_empty_never_open_confirmation(self):
        for raw in (None,b"\0\0"*16000,signal(2000)):
            future=self.capture()
            req=self.next_request("remote_capture")
            if raw is None:self.command("discard",req)
            else:self.upload(req,raw)
            self.assertIsNone(future.result(timeout=5))
            self.assertIsNone(self.worker.request)
            if raw is None or raw==b"\0\0"*16000:
                self.assertIsNone(self.backend.proc)
        self.assertEqual(self.transcripts,[])
        self.assertEqual(list(Path(self.spool.name).iterdir()),[])

    def test_backend_exit_requires_explicit_retry_then_restarts(self):
        future=self.capture()
        req=self.next_request("remote_capture")
        self.upload(req,signal(5000))
        recovery=self.next_request("guided_recovery",req["id"])
        self.assertEqual(recovery["actions"],["retry","stop"])
        self.assertEqual(self.voice.capture_status,"technical_error")
        self.assertIsNone(self.backend.proc)
        self.assertEqual(self.transcripts,[])
        self.command("retry",recovery)
        self.successful_turn(future,self.next_request("remote_capture",recovery["id"]))

    def test_backend_exit_can_stop_without_learner_sample(self):
        future=self.capture()
        req=self.next_request("remote_capture")
        self.upload(req,signal(5000))
        recovery=self.next_request("guided_recovery",req["id"])
        self.command("stop",recovery)
        with self.assertRaises(SessionControl) as cm:future.result(timeout=5)
        self.assertEqual(cm.exception.reason,"finished")
        self.assertIsNone(self.backend.proc)
        self.assertEqual(self.transcripts,[])
        self.assertEqual(list(Path(self.spool.name).iterdir()),[])

    def test_pause_during_decoding_closes_child_and_resume_is_fresh(self):
        future=self.capture()
        req=self.next_request("remote_capture")
        self.upload(req,signal(9000))
        deadline=time.monotonic()+3
        while not self.marker.exists() and time.monotonic()<deadline:time.sleep(.01)
        self.assertTrue(self.marker.exists())
        self.command("pause")
        with self.assertRaises(SessionControl) as cm:future.result(timeout=5)
        self.assertEqual(cm.exception.reason,"paused")
        self.assertIsNone(self.backend.proc)
        self.assertEqual(self.transcripts,[])
        self.command("resume")
        again=self.capture()
        latest=self.next_request("remote_capture",req["id"])
        with self.assertRaises(HTTPError) as cm:
            self.request("/api/voice?id=%d&generation=1"%req["id"],signal(1000))
        self.assertEqual(cm.exception.code,400)
        cm.exception.close()
        self.successful_turn(again,latest)

if __name__=="__main__":
    unittest.main(verbosity=2)
