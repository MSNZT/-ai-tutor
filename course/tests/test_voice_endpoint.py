import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from voice_endpoint import EndOfTurn

class EndpointTests(unittest.TestCase):
    def test_internal_pause_does_not_finish(self):
        p=EndOfTurn()
        for _ in range(40):
            self.assertIsNone(p.push(False))
        # Two seconds of thinking, then continued speech.
        for _ in range(62):
            self.assertIsNone(p.push(True))
        self.assertIsNone(p.push(False))
        self.assertEqual(p.quiet,0)
        for _ in range(78):
            self.assertIsNone(p.push(True))
        self.assertEqual(p.push(True),"silence")
    def test_configurable_and_bounded(self):
        p=EndOfTurn(silence_ms=4000)
        for _ in range(124):
            self.assertIsNone(p.push(True))
        self.assertEqual(p.push(True),"silence")
        p=EndOfTurn(max_seconds=1)
        for _ in range(30):
            self.assertIsNone(p.push(False))
        self.assertEqual(p.push(False),"limit")
