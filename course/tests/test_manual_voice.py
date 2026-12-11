import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from desktop_protocol import DesktopPort,SessionControl
from voice_endpoint import ManualEnd

class ManualVoiceTests(unittest.TestCase):
    def test_silence_cannot_submit_and_limit_does_not_send(self):
        end=ManualEnd(200)
        for _ in range(150):
            self.assertIsNone(end.push(False))
        self.assertEqual(end.push(True),"submitted")
        end=ManualEnd(2)
        self.assertIsNone(end.push(False))
        self.assertEqual(end.push(False),"limit")
    def test_manual_send_is_capture_bound(self):
        events=[]
        p=DesktopPort([],events.append)
        a=p.open_capture()
        p.receive({"action":"submit_voice","id":a-1})
        self.assertFalse(p.capture_requested(a))
        p.receive({"action":"submit_voice","id":a})
        p.receive({"action":"submit_voice","id":a})
        self.assertTrue(p.capture_requested(a))
        p.close_capture(a)
        b=p.open_capture()
        p.receive({"action":"submit_voice","id":a})
        self.assertFalse(p.capture_requested(b))
        p.receive({"action":"pause"})
        with self.assertRaises(SessionControl):
            p.capture_requested(b)
        p.close_capture(b)
        self.assertEqual([x["event"] for x in events],["capture","capture_closed","capture","capture_closed"])
