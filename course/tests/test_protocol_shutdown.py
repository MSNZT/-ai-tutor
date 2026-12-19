"""Regression for a native client disappearing during a lesson."""
import io
import json
import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from desktop_protocol import DesktopPort,ProtocolWriter,SessionControl

class ProtocolShutdownTests(unittest.TestCase):
    def closed_pipe(self):
        reader,writer=os.pipe()
        os.close(reader)
        stream=os.fdopen(writer,"w",encoding="utf-8")
        self.addCleanup(stream.close)
        return stream

    def test_disconnect_cancels_active_request_and_cleanup_is_safe(self):
        stream=self.closed_pipe()
        emit=ProtocolWriter(stream)
        interrupts=[]
        port=DesktopPort([],emit,interrupt=lambda:interrupts.append(True))
        emit.bind_disconnect(lambda:port.receive({"action":"finish"}))
        with self.assertRaises(SessionControl) as cm:
            port.ask("confirm",("confirm","discard"),text="Hello")
        self.assertEqual(cm.exception.reason,"finished")
        self.assertTrue(port.stopped)
        self.assertIsNone(port.current)
        self.assertTrue(emit.disconnected)
        self.assertTrue(stream.closed)
        emit({"event":"phase","phase":"finished"})
        emit({"event":"error","text":"late cleanup"})
        port.receive({"action":"finish"})
        self.assertEqual(interrupts,[True])

    def test_disconnect_before_port_binding(self):
        emit=ProtocolWriter(self.closed_pipe())
        emit({"event":"ready"})
        port=DesktopPort([],emit)
        emit.bind_disconnect(lambda:port.receive({"action":"finish"}))
        with self.assertRaises(SessionControl):
            port.checkpoint()

    def test_normal_output_and_real_errors(self):
        stream=io.StringIO()
        emit=ProtocolWriter(stream)
        emit({"event":"phase","phase":"finished"})
        self.assertEqual(json.loads(stream.getvalue()),{"event":"phase","phase":"finished"})
        self.assertFalse(emit.disconnected)
        with self.assertRaises(TypeError):
            emit({"bad":object()})
        self.assertFalse(emit.disconnected)
        class Failing:
            def write(self,_):raise OSError("unexpected I/O failure")
        with self.assertRaisesRegex(OSError,"unexpected I/O failure"):
            ProtocolWriter(Failing())({"event":"phase"})

if __name__=="__main__":
    unittest.main()
