"""Local desktop beta JSON-lines protocol, independent of Swift and model stack."""
import json
import queue
import threading
import time

class SessionControl(BaseException):
    def __init__(self,reason):
        self.reason=reason

class DesktopPort:
    def __init__(self,source,emit,interrupt=lambda:None):
        self.source=source
        self.emit=emit
        self.interrupt=interrupt
        self.inbox=queue.Queue(maxsize=32)
        self.lock=threading.Lock()
        self.paused=False
        self.stopped=False
        self.counter=0
        self.current=None
        self.thread=None
    def start(self):
        self.thread=threading.Thread(target=self._read,daemon=True)
        self.thread.start()
    def _read(self):
        try:
            for line in self.source:
                if len(line)>65536:
                    continue
                try:
                    msg=json.loads(line)
                    if isinstance(msg,dict):
                        self.receive(msg)
                except (ValueError,TypeError):
                    continue
        finally:
            self.receive({"action":"finish"})
    def receive(self,msg):
        action=msg.get("action")
        with self.lock:
            if action=="finish":
                self.stopped=True
                self.interrupt()
                return
            if action=="pause":
                self.paused=True
                self.interrupt()
                return
            if action=="resume":
                self.paused=False
                return
            if self.stopped or self.paused or type(msg.get("id")) is not int or msg["id"]!=self.current:
                return
            try:
                self.inbox.put_nowait(msg)
            except queue.Full:
                pass
    def checkpoint(self):
        with self.lock:
            if self.stopped:
                raise SessionControl("finished")
            if self.paused:
                raise SessionControl("paused")
    def ask(self,kind,actions,*,timeout=None,**payload):
        self.checkpoint()
        with self.lock:
            self.counter+=1
            token=self.counter
            self.current=token
        self.emit({"event":"request","kind":kind,"id":token,"actions":list(actions),**payload})
        deadline=time.monotonic()+timeout if timeout is not None else None
        try:
            while True:
                self.checkpoint()
                if deadline is not None and time.monotonic()>=deadline:
                    self.emit({"event":"request_expired","id":token})
                    return "timeout",""
                try:
                    msg=self.inbox.get(timeout=.1)
                except queue.Empty:
                    continue
                if msg.get("id")!=token or msg.get("action") not in actions:
                    continue
                text=msg.get("text","")
                if not isinstance(text,str) or len(text)>20000:
                    continue
                self.checkpoint()
                return msg["action"],text
        finally:
            with self.lock:
                self.current=None
    def wait_resume(self):
        self.emit({"event":"phase","phase":"paused"})
        while True:
            with self.lock:
                if self.stopped:
                    raise SessionControl("finished")
                if not self.paused:
                    return
            threading.Event().wait(.1)
