"""Opt-in JSON Schema token masking for private, single-sequence MLX requests.

The chat stream and its canonical KV cache do not use this processor. The
optional LLGuidance runtime and tokenizer are local; no network calls here.
"""


def schema_object(properties):
    return {'type': 'object', 'properties': properties,
            'required': list(properties), 'additionalProperties': False}


def exercise_schema(kind, kinds):
    def text(n):
        return {'type': 'string', 'minLength': 1, 'maxLength': n}
    def array(lo=0, hi=12):
        return {'type': 'array', 'minItems': lo, 'maxItems': hi, 'items': text(500)}
    common = {'prompt': text(2000), 'hint': text(500), 'criterion': text(800)}
    if kind == 'choice':
        return schema_object({'prompt': common['prompt'], 'options': array(2, 6),
                              'correct_index': {'type': 'integer', 'minimum': 0, 'maximum': 5},
                              'hint': common['hint'], 'criterion': common['criterion']})
    return schema_object({'kind': {'type': 'string', 'enum': [kind] if kind else list(kinds)},
                          'prompt': common['prompt'], 'items': array(), 'options': array(),
                          'answers': array(1), 'hint': common['hint'], 'criterion': common['criterion']})


def choice_review_schema():
    return schema_object({'verdict': {'type': 'string', 'enum': ['clear', 'ambiguous', 'invalid']},
                          'answer_index': {'type': 'integer', 'minimum': -1, 'maximum': 5},
                          'reason': {'type': 'string', 'minLength': 1, 'maxLength': 500}})


def grade_schema(results):
    return schema_object({'result': {'type': 'string', 'enum': list(results)},
                          'feedback': {'type': 'string', 'minLength': 1, 'maxLength': 1000},
                          'evidence': {'type': 'string', 'minLength': 1, 'maxLength': 2000}})


class JSONMask:
    """One matcher per request. MLX-LM passes accumulated token IDs to the callback.

    It may compute one token ahead, including after EOS; that callback must be
    harmless. The first call sees the input prompt, not generated JSON.
    """
    def __init__(self, mx, matcher, eos_ids, vocab_size, prompt_length):
        self.mx = mx
        self.matcher = matcher
        self.eos_ids = frozenset(eos_ids)
        self.eos = min(self.eos_ids)
        self.vocab_size = vocab_size
        self.seen = prompt_length
        self.ended = False
        self.first = True
        if not 0 <= self.eos < vocab_size:
            raise ValueError('Guided EOS is outside the tokenizer vocabulary')
        self._check()

    def _check(self):
        if self.matcher.is_error():
            raise ValueError('LLGuidance: '+self.matcher.get_error())

    def __call__(self, tokens, logits):
        import numpy as np
        n = tokens.shape[-1]
        if self.first:
            if n != self.seen:
                raise ValueError(f'Unexpected guided prompt length: {n} != {self.seen}')
            self.first = False
        elif n != self.seen + 1:
            raise ValueError('Unexpected guided generation token sequence')
        else:
            token = int(tokens.reshape(-1)[-1].item())
            self.seen = n
            if token in self.eos_ids:
                if not self.ended and not self.matcher.is_accepting():
                    raise ValueError('EOS before complete structured response')
                self.ended = True
            elif self.ended or not self.matcher.consume_token(token):
                self._check()
                raise ValueError('Invalid token in guided response')
        self._check()
        width = logits.shape[-1]
        if self.ended or self.matcher.is_accepting():
            # Stop as soon as the complete object is valid; no trailing prose.
            if self.eos >= width:
                raise ValueError('Guided EOS is outside model logits')
            allowed = np.zeros(width, dtype=np.bool_)
            allowed[self.eos] = True
            self.ended = True
        else:
            packed = self.matcher.compute_bitmask()
            self._check()
            bits = np.unpackbits(np.frombuffer(packed, dtype=np.uint8), bitorder='little')
            allowed = np.zeros(width, dtype=np.bool_)
            size = min(width, self.vocab_size, len(bits))
            allowed[:size] = bits[:size] != 0
            # A padded model vocabulary can be larger than the tokenizer.
            for i in self.eos_ids:
                if i < width:
                    allowed[i] = False
            if not allowed.any():
                raise ValueError('LLGuidance has no allowed next token')
        return self.mx.where(self.mx.array(allowed), logits, float('-inf'))


def make_json_mask(llm, schema, prompt_length):
    try:
        from llguidance import LLMatcher
        from llguidance.hf import from_tokenizer
    except ImportError as exc:
        raise ValueError('Guided generation requires llguidance; run uv pip install llguidance==1.9.1') from exc
    try:
        eos_ids = sorted(llm.tokenizer.eos_token_ids)
        if not eos_ids:
            raise ValueError('Tokenizer has no EOS token')
        if getattr(llm, '_guided_tokenizer', None) is None:
            llm._guided_tokenizer = from_tokenizer(llm.tokenizer._tokenizer, eos_token=eos_ids)
        tok = llm._guided_tokenizer
        matcher = LLMatcher(tok, LLMatcher.grammar_from_json_schema(schema))
        return JSONMask(llm.mx, matcher, eos_ids, tok.vocab_size, prompt_length)
    except (ValueError, RuntimeError, TypeError, AttributeError) as exc:
        raise ValueError(f'Guided initialization failed: {exc}') from exc
