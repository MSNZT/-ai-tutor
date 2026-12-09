import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from ai_tutor.inference.llm import LLM

class Recurrent:
    def __init__(self):
        self.cache = [None, None]

class HybridTests(unittest.TestCase):
    def setUp(self):
        m = self.m = LLM.__new__(LLM)
        m.config = SimpleNamespace(context_tokens=4096, max_tokens=20)
        m.model = m.tokenizer = m.sampler = None
        m.processors = []
        m.arrays_cache_type = Recurrent
        m.make_cache = lambda _: [SimpleNamespace(offset=0), Recurrent()]
        m.render = lambda messages, generation=True: list(''.join(x['content'] for x in messages) + ('!' if generation else ''))
        def advance(cache, tokens):
            cache[0].offset += len(tokens)
            for i in range(2):
                cache[1].cache[i] = (cache[1].cache[i] or '') + ''.join(tokens)
        m._prefill = lambda tokens: advance(m.cache, tokens)
        def generate(*args, prompt, prompt_cache=None, **kwargs):
            if prompt_cache is not None:
                advance(prompt_cache, prompt)
                self.assertEqual(prompt_cache[0].offset, len(prompt_cache[1].cache[0]))
            yield SimpleNamespace(text='x')
        m.generate_tokens = generate
        m.reset()
    def turn(self, user, history=(), ref=''):
        return ''.join(self.m.stream('s', history, user, ref))
    def test_reuse_and_reference_isolation(self):
        self.assertEqual(self.turn('u', ref='reference'), 'x')
        self.assertEqual(self.m.cache[1].cache, ['su','su'])
        history = [{'role':'user','content':'u'}, {'role':'assistant','content':'x'}]
        self.turn('v', history, 'other reference')
        self.assertEqual(self.m.last_reused, 2)
        self.assertEqual(self.m.cache[1].cache, ['suxv','suxv'])
    def test_changed_prefix_rebuilds(self):
        self.turn('u'); self.turn('different')
        self.assertEqual(self.m.last_reused, 0)
        self.assertEqual(self.m.cache[1].cache[0], 'sdifferent')
    def test_bad_offset_rebuilds(self):
        self.turn('u'); self.m.cache[0].offset = 0
        self.turn('uv'); self.assertEqual(self.m.last_reused, 0)
    def test_missing_recurrent_state_rebuilds(self):
        self.turn('u'); self.m.cache[1].cache[1] = None
        self.turn('uv'); self.assertEqual(self.m.last_reused, 0)
    def test_cancel_invalidates(self):
        stream = self.m.stream('s', [], 'u'); next(stream); stream.close()
        self.assertIsNone(self.m.cache)
        self.assertEqual(self.m._checkpoint_tokens, 0)
    def test_explicit_fallback(self):
        self.turn('u')
        with patch.dict(os.environ, {'AI_TUTOR_DISABLE_PREFIX_CACHE':'1'}):
            self.turn('uv')
        self.assertEqual(self.m.last_reused, 0)
        self.assertIsNone(self.m.cache)
    def test_unknown_type_fallback(self):
        self.m.make_cache = lambda _: [object()]
        self.assertEqual(self.turn('u'), 'x')
        self.assertIsNone(self.m.cache)
        self.assertEqual(self.m.last_reused, 0)

    def test_finish_reason_on_cached_and_uncached_stream(self):
        for disable in ('0','1'):
            with patch.dict(os.environ, {'AI_TUTOR_DISABLE_PREFIX_CACHE':disable}):
                def generate(*args, **kwargs):
                    yield SimpleNamespace(text='x', finish_reason=None)
                    yield SimpleNamespace(text='', finish_reason='length')
                self.m.generate_tokens=generate
                self.assertEqual(self.turn('u'),'x')
                self.assertEqual(self.m.last_finish_reason,'length')
