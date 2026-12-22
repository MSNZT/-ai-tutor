"""Model-free lifecycle, scheduling and WAV contract tests for resident TTS."""
import io
from pathlib import Path
import sys
import socket
import tempfile
import threading
import time
import unittest
import wave
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock,patch

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT)]
from course_tts_service import Broker,Speech,SpeechServer,ResidentClient,TTSHost,TTSError,rpc,ResidentRenderer
from course.guided_presentation import upcoming_speech

def wav():
    out=io.BytesIO()
    with wave.open(out,"wb") as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000)
        w.writeframes(b"\x00\x01"*64)
    return out.getvalue()

def wait_for(predicate):
    until=time.monotonic()+3
    while not predicate():
        if time.monotonic()>until:raise AssertionError("wait timed out")
        time.sleep(.005)

class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(self.temp.cleanup)
        self.calls=[]
        self.enter=threading.Event()
        self.release=threading.Event()
        self.addCleanup(self.release.set)
        def renderer(speech,check):
            self.calls.append(speech)
            if speech.text=="blocked":
                self.enter.set()
                if not self.release.wait(3):raise AssertionError("test wait")
            check()
            return wav()
        self.broker=Broker(renderer,cache_bytes=len(wav())*2)
        self.addCleanup(self.broker.close)
        self.lease="a"*32
        self.broker.activate(self.lease)

    def test_warm_exact_identity_and_reuse_across_lesson(self):
        s=Speech("Hello")
        self.broker.warm(self.lease,[s])
        wait_for(lambda:s in self.broker.cache)
        self.assertEqual(self.broker.render(self.lease,s).result(2),(wav(),True))
        self.assertEqual(self.calls,[s])
        for new in (replace(s,voice="F1"),replace(s,speed=1.1),replace(s,pause=100)):
            self.assertEqual(self.broker.render(self.lease,new).result(2),(wav(),False))
        for _ in range(2):
            self.assertEqual(self.broker.render(self.lease,Speech("Hello",kind="practice")).result(2),(wav(),False))
        self.assertEqual(sum(r.kind=="practice" for r in self.calls),2)
        self.broker.revoke(self.lease)
        self.assertFalse(self.broker.cache)
        with self.assertRaises(TTSError):self.broker.render(self.lease,s)
        new_lease="b"*32
        self.broker.activate(new_lease)
        self.broker.revoke(self.lease)
        self.assertEqual(self.broker.render(new_lease,s).result(2),(wav(),False))
        self.assertEqual(self.calls.count(s),2)

    def test_foreground_cache_hit_and_duplicate_queued_request(self):
        s=Speech("blocked")
        first=self.broker.render(self.lease,s)
        self.assertTrue(self.enter.wait(2))
        second=self.broker.render(self.lease,s)
        self.release.set()
        self.assertEqual(first.result(2),(wav(),False))
        self.assertEqual(second.result(2),(wav(),True))
        self.assertEqual(self.broker.render(self.lease,s).result(2),(wav(),True))
        self.assertEqual(self.calls,[s])
        self.assertLessEqual(self.broker.cache_bytes,self.broker.limit)
        self.broker.revoke(self.lease)
        self.assertFalse(self.broker.cache)

    def test_cancelled_and_invalid_foreground_are_not_cached(self):
        s=Speech("blocked")
        future=self.broker.render(self.lease,s)
        self.assertTrue(self.enter.wait(2))
        self.broker.cancel(self.lease)
        self.release.set()
        with self.assertRaises(TTSError):future.result(2)
        self.assertNotIn(s,self.broker.cache)
        self.broker.renderer=lambda *_:b"not WAV"*100
        bad=Speech("invalid")
        with self.assertRaises(TTSError):self.broker.render(self.lease,bad).result(2)
        self.assertNotIn(bad,self.broker.cache)

    def test_foreground_supersedes_warm_and_lease_cancel(self):
        self.broker.warm(self.lease,[Speech("blocked"),Speech("next")])
        self.assertTrue(self.enter.wait(2))
        speech=Speech("foreground")
        future=self.broker.render(self.lease,speech)
        self.release.set()
        self.assertEqual(future.result(2),(wav(),False))
        wait_for(lambda:Speech("next") in self.broker.cache)
        self.assertNotIn(Speech("blocked"),self.broker.cache)
        self.assertEqual([x.text for x in self.calls],["blocked","foreground","next"])

    def test_cancel_warm_retains_completed_cache(self):
        ready=Speech("ready")
        self.broker.warm(self.lease,[ready])
        wait_for(lambda:ready in self.broker.cache)
        self.broker.warm(self.lease,[Speech("blocked"),Speech("next")])
        self.assertTrue(self.enter.wait(2))
        self.broker.cancel(self.lease,warm_only=True);self.release.set()
        self.broker.render(self.lease,Speech("foreground")).result(2)
        self.assertIn(ready,self.broker.cache)
        self.assertNotIn(Speech("blocked"),self.broker.cache)
        self.assertNotIn(Speech("next"),self.calls)

    def test_warm_validation_and_bounded_cache(self):
        with self.assertRaises(ValueError):
            self.broker.warm(self.lease,[Speech("x",kind="practice")])
        items=[Speech("text "+str(i)) for i in range(4)]
        self.broker.warm(self.lease,items)
        wait_for(lambda:items[-1] in self.broker.cache)
        self.assertEqual(list(self.broker.cache),items[-2:])
        self.assertLessEqual(self.broker.cache_bytes,self.broker.limit)

def require_unix_socket(test):
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM):pass
    except PermissionError:
        test.skipTest("Execution sandbox blocks AF_UNIX sockets")

class SocketTests(unittest.TestCase):
    def test_real_socket_render_and_lease(self):
        require_unix_socket(self)
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            path=Path(tmp)/"tts.sock"
            broker=Broker(lambda speech,check:wav())
            try:
                with SpeechServer(path,broker) as server:
                    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
                    try:
                        lease="a"*32
                        rpc(path,{"op":"activate","lease":lease})
                        client=ResidentClient(path,lease)
                        client.warm([Speech("Hello")])
                        wait_for(lambda:Speech("Hello") in broker.cache)
                        self.assertEqual(client.render(Speech("Hello")),wav())
                        self.assertTrue(client.last_cached)
                        rpc(path,{"op":"revoke","lease":lease})
                        with self.assertRaises(TTSError):client.render(Speech("Hello"))
                    finally:server.shutdown()
            finally:broker.close()

class LifecycleTests(unittest.TestCase):
    def test_parent_uses_one_real_child_and_revokes_between_leases(self):
        require_unix_socket(self)
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            root=Path(tmp)
            (root/".venv/bin").mkdir(parents=True)
            (root/".venv/bin/python").symlink_to(sys.executable)
            for path in ("inference/supertonic_tts.py","tutor/voice_learning.py","inference/pronunciation.py"):
                p=root/"src/ai_tutor"/path;p.parent.mkdir(parents=True,exist_ok=True);p.touch()
            host=TTSHost(root)
            try:
                path,first=host.activate()
                pid=host.process.pid
                host.revoke(first)
                second_path,second=host.activate()
                self.assertEqual(path,second_path)
                self.assertEqual(pid,host.process.pid)
                self.assertNotEqual(first,second)
            finally:host.close()
            self.assertFalse(path.exists())

    def test_authored_prefetch_uses_presented_words_only(self):
        current={"id":"s1","kind":"model","instruction":"Повтори","cue":"Hi"}
        next_step={"id":"s2","kind":"model","instruction":"Скажи","cue":"Hello"}
        hidden={"id":"s3","kind":"listen_choice","instruction":"Выбери","cue":"hidden answer"}
        after={"id":"s4","kind":"model","instruction":"Другой","cue":"Bye"}
        lesson={"steps":[current,next_step,hidden,after]}
        plan=SimpleNamespace(steps={s["id"]:(lesson,s) for s in lesson["steps"]})
        self.assertEqual(upcoming_speech(plan,{"s2":{"instruction":"Повтори за мной"}},"s1"),("Повтори за мной","Hello"))
        self.assertEqual(upcoming_speech(plan,{},"s2"),())
        self.assertEqual(upcoming_speech(plan,{},"s4"),())

if __name__=="__main__":unittest.main()
