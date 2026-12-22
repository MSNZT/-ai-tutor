"""Local desktop beta JSON-lines protocol, independent of Swift and model stack."""
import json
import queue
import threading
import time

class SessionControl(BaseException):
    def __init__(self,reason):
        self.reason=reason

class ProtocolWriter:
    """A closed UI pipe is a disconnect, not a lesson or model error.

    Stop the session cooperatively and suppress only subsequent output to
    this disconnected transport. Keep real serialization/I/O errors visible.
    In particular, emitting final status during cleanup must never raise a
    second BrokenPipeError or mask the original exception.
    """
    def __init__(self,stream):
        self.stream=stream
        self.disconnected=False
        self._on_disconnect=None

    def bind_disconnect(self,callback):
        self._on_disconnect=callback
        if self.disconnected:
            callback()

    def __call__(self,row):
        if self.disconnected:
            return
        try:
            print(json.dumps(row,ensure_ascii=False),file=self.stream,flush=True)
        except BrokenPipeError:
            self.disconnected=True
            # Close the failed buffer too, so Python shutdown cannot retry
            # flushing it and print an 'Exception ignored' traceback.
            try:
                self.stream.close()
            except BrokenPipeError:
                pass
            if self._on_disconnect is not None:
                self._on_disconnect()


def learner_event(text,*,input_mode="voice",automatic=False):
    """Only final learner turns, never an ASR preview or a control command.

    The automatic flag distinguishes a committed ASR turn from human review;
    neither is a claim of acoustic correctness or independent mastery.
    """
    if (input_mode not in ("voice","written","question") or not isinstance(text,str)
            or not text.strip() or len(text)>20000):
        return None
    return {"event":"transcript","final":True,"text":text.strip(),
            "input_mode":input_mode,"automatic":bool(automatic)}


def accepted_turn(kind,action,text,payload):
    # This boundary knows which input is actually submitted. A confirmation
    # dialog's initial text lives in the request only, not dialogue history.
    if kind=="confirm" and action=="confirm" and text.strip() not in ("/quit","/discard"):
        return learner_event(text)
    if kind=="diagnostic_transcript" and action=="accept_transcript" and text=="":
        return learner_event(payload.get("text"))
    if action=="answer" and kind in ("answer","guided_answer"):
        return learner_event(text,input_mode="written")
    if action in ("answer_text","question_text") and len(text)<=1000:
        if action=="answer_text" and kind=="remote_capture":
            return learner_event(text,input_mode="written")
        if action=="question_text" and kind in ("remote_capture","teaching","guided_answer"):
            return learner_event(text,input_mode="question")
    return None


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
        self.capture_id=None
        self.capture_submit=False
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
                if not self.stopped:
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
            if action=="submit_voice":
                if not self.stopped and not self.paused and self.capture_id is not None and type(msg.get("id")) is int and msg["id"]==self.capture_id:
                    self.capture_submit=True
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
    def wait_before_retry(self,seconds):
        deadline=time.monotonic()+seconds
        while True:
            self.checkpoint()
            remaining=deadline-time.monotonic()
            if remaining<=0:
                return
            time.sleep(min(remaining,.05))
    def open_capture(self):
        with self.lock:
            if self.stopped:
                raise SessionControl("finished")
            if self.paused:
                raise SessionControl("paused")
            if self.capture_id is not None or self.current is not None:
                raise ValueError("Overlapping interactive operation")
            self.counter+=1
            token=self.counter
            self.capture_id=token
            self.capture_submit=False
        self.emit({"event":"capture","id":token})
        return token
    def capture_requested(self,token):
        with self.lock:
            if self.stopped:
                raise SessionControl("finished")
            if self.paused:
                raise SessionControl("paused")
            return self.capture_id==token and self.capture_submit
    def close_capture(self,token):
        with self.lock:
            if self.capture_id!=token:
                return
            self.capture_id=None
            self.capture_submit=False
        self.emit({"event":"capture_closed","id":token})
    def ask(self,kind,actions,*,timeout=None,**payload):
        with self.lock:
            if self.stopped:
                raise SessionControl("finished")
            if self.paused:
                raise SessionControl("paused")
            if self.current is not None or self.capture_id is not None:
                raise ValueError("Overlapping interactive operation")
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
                # Diagnostic acceptance is read-only even for a direct
                # native client bypassing the LAN command validator.
                if msg["action"]=="accept_transcript" and text:
                    continue
                self.checkpoint()
                action=msg["action"]
                if kind=="confirm" and action=="confirm" and "discard" in actions and text.strip() in ("","/quit","/discard"):
                    action,text="discard",""
                turn=accepted_turn(kind,action,text,payload)
                if turn is not None:
                    self.emit(turn)
                return action,text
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
