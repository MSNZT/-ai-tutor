import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from ai_tutor.audio.player import AudioPlayer


class FakeStream:
    def __init__(self, blocks, **kwargs):
        self.blocks = blocks

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def write(self, block):
        self.blocks.append(block.copy())
        return False

    def abort(self):
        pass


class PlayerTests(unittest.TestCase):
    def test_blocking_worker_drains_queue(self):
        blocks = []
        sd = SimpleNamespace(OutputStream=lambda **kw: FakeStream(blocks, **kw))
        with patch.dict(sys.modules, {'sounddevice': sd}):
            player = AudioPlayer()
            try:
                player.push(np.ones(2500, dtype=np.float32), 48000)
                player.push(np.zeros(3000, dtype=np.float32), 48000)
                player.finish()
                self.assertEqual(sum(len(x) for x in blocks), 5500)
                self.assertEqual(player.underflows, 0)
                self.assertFalse(player.worker.is_alive())
            finally:
                player.close()
