#!/usr/bin/env python3
"""Offline protocol, cancellation and fallback tests; no MLX or devices."""
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from course_vox_runtime import VoxClient,VoxSpeech,WorkerError

FAKE=r'''
import json,os,struct,sys,time
def send(m,data=b""):
    sys.stdout.buffer.write(json.dumps(m).encode()+b"\n"+data)
    sys.stdout.buffer.flush()
send({"event":"ready","pid":os.getpid()})
for line in sys.stdin:
    r=json.loads(line);i=r["id"];text=r["text"]
    if text=="startup error":
        send({"event":"error","id":i,"error":"TestFailure"});break
    if text=="timeout":time.sleep(5);continue
    data=struct.pack("<4f",.1,-.2,.3,-.4)
    if text=="bad pcm":data=struct.pack("<4f",.1,float("nan"),.3,-.4)
    send({"event":"pcm","id":i+1 if text=="wrong id" else i,"rate":48000,
          "frames":4,"bytes":len(data)},data)
    if text=="partial error":
        send({"event":"error","id":i,"error":"TestFailure"});break
    if text=="cut pipe":break
    send({"event":"done","id":i,"rate":48000,"frames":3 if text=="wrong count" else 4,
          "max_abs_delta":.01 if text=="oracle failed" else .0000001})
'''

class Cancelled(RuntimeError):pass

class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base=Path(self.temp.name)
        worker=base/"worker.py";worker.write_text(FAKE)
        ref=base/"reference.wav";ref.write_bytes(b"fixture")
        self.cancel=False
        self.client=VoxClient(ref,puck=ref,python=sys.executable,worker=worker,
                              check=self.check,timeout=.5)
        self.addCleanup(self.client.close)
    def check(self):
        if self.cancel:raise Cancelled("cancelled")
    def test_persistent_worker_switches_voices(self):
        frames=[]
        for voice in ("daniel-friendly","puck","daniel-friendly"):
            result=self.client.synthesize("Hello!",voice,lambda pcm,rate:frames.append((pcm.copy(),rate)))
            self.assertEqual(result["frames"],4)
            self.assertEqual(result["rate"],48000)
            pid=self.client.proc.pid
            self.assertEqual(pid,self.client.ready["pid"])
            if len(frames)==1:first=pid
            else:self.assertEqual(pid,first)
        self.assertEqual(len(frames),3)
        np.testing.assert_allclose(frames[0][0],[.1,-.2,.3,-.4])
        self.assertEqual(self.client.seq,3)
    def test_errors_fail_closed_and_allow_restart(self):
        for text in ("startup error","bad pcm","wrong id","partial error","cut pipe",
                     "wrong count","oracle failed","timeout"):
            with self.subTest(text=text):
                with self.assertRaises(WorkerError):
                    self.client.synthesize(text,"puck",lambda *_:None)
                self.assertIsNone(self.client.proc)
                self.assertEqual(self.client.synthesize("Hello!","puck",lambda *_:None)["frames"],4)
    def test_cancel_after_chunk_kills_worker_and_can_resume(self):
        self.client.start();proc=self.client.proc
        def sink(*_):self.cancel=True
        with self.assertRaises(Cancelled):
            self.client.synthesize("Hello!","puck",sink)
        self.assertIsNone(self.client.proc)
        self.assertIsNotNone(proc.poll())
        self.cancel=False
        self.assertEqual(self.client.synthesize("Hello!","puck",lambda *_:None)["frames"],4)
    def test_invalid_request_does_not_start_worker(self):
        with self.assertRaises(ValueError):self.client.synthesize("Hello","unknown",lambda *_:None)
        self.assertIsNone(self.client.proc)
    def test_cleanup_idempotent(self):
        self.client.start();proc=self.client.proc
        self.client.close();self.client.close()
        self.assertIsNotNone(proc.poll())

class FakePlayback:
    instances=[]
    def __init__(self,rate,started):
        import threading
        self.rate=rate;self.frames=0;self.closed=False;self.finished=threading.Event()
        self.__class__.instances.append(self)
    def put(self,audio):self.frames+=len(audio)
    def seal(self):self.finished.set()
    def await_drain(self,timeout):
        return {"output_frames":self.frames,"device_underflows":0,"starvation_s":0.}
    def close(self):self.closed=True

class FakeClient:
    def __init__(self,fail=None):
        self.fail=fail;self.closed=False;self.calls=0
    def synthesize(self,text,voice,sink):
        self.calls+=1
        if self.fail=="before":raise WorkerError("before")
        sink(np.array([.1,-.2,.3,-.4],np.float32),48000)
        if self.fail=="after":raise WorkerError("after")
        return {"frames":4,"rate":48000}
    def close(self):self.closed=True

class SpeechTests(unittest.TestCase):
    def setUp(self):
        self.fallback=[];self.notices=[];self.cancel=False
        FakePlayback.instances.clear()
        fake={}
        for name in ("ai_tutor","ai_tutor.audio","ai_tutor.audio.processing","ai_tutor.audio.tempo",
                     "voxcpm2_native_stream_validation"):
            fake[name]=types.ModuleType(name)
        fake["ai_tutor.audio.processing"].prepare_text=lambda text:text
        fake["ai_tutor.audio.tempo"].stretch=lambda audio,rate,speed:np.repeat(audio,2)
        fake["voxcpm2_native_stream_validation"].DrainPlayback=FakePlayback
        self.patcher=patch.dict(sys.modules,fake)
        self.patcher.start();self.addCleanup(self.patcher.stop)
    def check(self):
        if self.cancel:raise Cancelled("cancelled")
    def speech(self,fail=None,remote=None):
        return VoxSpeech(FakeClient(fail),"daniel-friendly",check=self.check,
                         interrupted=lambda:self.cancel,remote_player=remote,notice=self.notices.append)
    def test_success_and_complete_tempo(self):
        speech=self.speech()
        speech.speak("Hello!",1.,self.fallback.append)
        self.assertEqual(speech.last_metrics["device_mode"],"incremental")
        self.assertEqual(FakePlayback.instances[-1].frames,4)
        speech.speak("Hello!",.95,self.fallback.append)
        self.assertEqual(speech.last_metrics["device_mode"],"whole-tempo")
        self.assertEqual(FakePlayback.instances[-1].frames,8)
        self.assertTrue(all(p.closed for p in FakePlayback.instances))
        self.assertFalse(self.fallback)
    def test_beta_cache_reuses_only_same_successful_audio(self):
        class Remote:
            def __init__(self):self.audio=None
            def push(self,audio,rate):self.audio=audio.copy()
            def finish(self):pass
            def close(self):pass
        players=[]
        def remote():
            player=Remote();players.append(player);return player
        with tempfile.TemporaryDirectory() as folder:
            def speech():
                return VoxSpeech(FakeClient(),"daniel-friendly",check=self.check,
                                 interrupted=lambda:False,remote_player=remote,cache_dir=folder)
            first=speech();first.speak("Hello!",1.,self.fallback.append)
            second=speech();second.speak("Hello!",1.,self.fallback.append)
            self.assertEqual(first.client.calls,1)
            self.assertEqual(second.client.calls,0)
            self.assertTrue(second.last_metrics["cache_hit"])
            np.testing.assert_array_equal(players[0].audio,players[1].audio)
            second.speak("Hello!",.95,self.fallback.append)
            self.assertEqual(second.client.calls,1)
            second.speak("Bye!",1.,self.fallback.append)
            self.assertEqual(second.client.calls,2)

    def test_fallback_only_before_output_and_latched(self):
        speech=self.speech("before")
        speech.speak("Hello!",1.,self.fallback.append)
        speech.speak("Bye!",1.,self.fallback.append)
        self.assertEqual(self.fallback,["Hello!","Bye!"])
        self.assertEqual(speech.client.calls,1)
        self.assertTrue(speech.disabled)
        self.assertTrue(self.notices)
    def test_no_duplicate_after_partial_playback(self):
        speech=self.speech("after")
        with self.assertRaises(WorkerError):speech.speak("Hello!",1.,self.fallback.append)
        self.assertFalse(self.fallback)
        self.assertTrue(speech.disabled)
        self.assertTrue(FakePlayback.instances[-1].closed)
        speech.speak("Bye!",1.,self.fallback.append)
        self.assertEqual(self.fallback,["Bye!"])
    def test_buffered_error_safe_to_fallback(self):
        speech=self.speech("after")
        speech.speak("Hello!",.95,self.fallback.append)
        self.assertEqual(self.fallback,["Hello!"])
        self.assertFalse(FakePlayback.instances)
    def test_cancellation_not_fallback(self):
        speech=self.speech()
        def cancel(text,voice,sink):
            sink(np.array([.2],np.float32),48000)
            self.cancel=True
            self.check()
        speech.client.synthesize=cancel
        with self.assertRaises(Cancelled):speech.speak("Hello!",1.,self.fallback.append)
        self.assertFalse(speech.disabled)
        self.assertFalse(self.fallback)
        self.assertTrue(FakePlayback.instances[-1].closed)

if __name__=="__main__":
    unittest.main(verbosity=2)
