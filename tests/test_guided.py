import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
from ai_tutor.inference.guided import JSONMask, exercise_schema, grade_schema
from ai_tutor.inference.llm import LLM
from ai_tutor.tutor.board import StreamParser, decode
from ai_tutor.tutor.exercise import KINDS, RESULTS


class Matcher:
    def __init__(self): self.tokens = []
    def is_error(self): return False
    def is_accepting(self): return self.tokens == [1, 2]
    def consume_token(self, token):
        self.tokens.append(token)
        return self.tokens in ([1], [1, 2])
    def compute_bitmask(self): return bytes([0b10 if not self.tokens else 0b100])


class GuidedTests(unittest.TestCase):
    def test_mask_and_prompt_isolation_and_eos_prefetch(self):
        mx = SimpleNamespace(array=np.array, where=np.where)
        matcher = Matcher()
        p = JSONMask(mx, matcher, [0], 5, 2)
        logits = np.zeros((1, 8))  # padded vocabulary must be masked
        for tokens, expected in (([3,4], 1), ([3,4,1],2), ([3,4,1,2],0), ([3,4,1,2,0],0)):
            out = p(np.array(tokens), logits)
            self.assertEqual(np.flatnonzero(np.isfinite(out)).tolist(), [expected])
        self.assertEqual(matcher.tokens, [1,2])

    def test_prompt_mismatch_fails_closed(self):
        p = JSONMask(SimpleNamespace(array=np.array,where=np.where), Matcher(), [0], 5, 2)
        with self.assertRaisesRegex(ValueError, 'prompt length'):
            p(np.array([1]),np.zeros((1,5)))

    def test_schemas(self):
        choice=exercise_schema('choice', KINDS)
        self.assertEqual(set(choice['required']), {'prompt','options','correct_index','hint','criterion'})
        self.assertFalse(choice['additionalProperties'])
        self.assertEqual(exercise_schema('translation',KINDS)['properties']['kind']['enum'], ['translation'])
        self.assertEqual(grade_schema(RESULTS)['properties']['result']['enum'], list(RESULTS))

    def test_constrained_extraction_does_not_change_chat_processors(self):
        model=LLM.__new__(LLM)
        model.config=SimpleNamespace(context_tokens=4096)
        model.render=lambda messages: [10,11]
        model.model=model.tokenizer=model.greedy=None
        model.processors=['base']; model.cache=object(); cache=model.cache
        def generate(*args, **kw):
            self.assertEqual(kw['logits_processors'], ['base','mask'])
            yield SimpleNamespace(text='{}',finish_reason='stop')
        model.generate_tokens=generate
        with patch.dict(os.environ, {'AI_TUTOR_GUIDED':'1'}), patch('ai_tutor.inference.guided.make_json_mask',return_value='mask'):
            self.assertEqual(model.extract_structured('s','u',{}),'{}')
        self.assertEqual(model.processors,['base']); self.assertIs(model.cache,cache)

    def test_optional_mode_and_missing_backend(self):
        model=LLM.__new__(LLM); model.extract=lambda a,b:'plain'
        with patch.dict(os.environ, {'AI_TUTOR_GUIDED':'0'}):
            self.assertEqual(model.extract_structured('s','u',{}),'plain')
        model._extract=lambda *args,**kw: (_ for _ in ()).throw(ValueError('backend failed'))
        with patch.dict(os.environ, {'AI_TUTOR_GUIDED':'1'}), self.assertRaisesRegex(ValueError,'backend failed'):
            model.extract_structured('s','u',{})

    def test_observed_extra_brace_card_and_exercise(self):
        note={'type':'show_text','id':'greeting1','payload':{'title':'Приветствия','text':'Hello — привет.'}}
        raw='<ui>'+json.dumps(note,ensure_ascii=False)+'}</ui>\n\nexercise:choice'
        parser=StreamParser(); events=[]
        for char in raw: events.extend(parser.feed(char))
        events.extend(parser.finish())
        self.assertEqual([x for k,x in events if k=='command'],[note,{'type':'request_exercise','payload':{'kind':'choice'}}])
        self.assertFalse([x for k,x in events if k=='error'])
        with self.assertRaises(ValueError): decode(json.dumps(note)+'}}')
        with self.assertRaises(ValueError): decode(json.dumps({'type':'show_text','payload':{'text':'x'}})+'}')
