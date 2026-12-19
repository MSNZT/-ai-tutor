"""Canonical token context with a stable checkpoint isolated from generation."""
from copy import deepcopy
import os

from ..config import MODELS


def render_prompt(tokenizer, messages, generation=True):
    return list(tokenizer.encode(tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=generation,
        enable_thinking=False), add_special_tokens=False))


def fit_messages(render, system, history, user, budget):
    """Drop whole old turns, never truncate the current request or system prompt."""
    history = list(history)
    if len(history) % 2:
        raise ValueError("History must contain complete turns")
    n = len(history) // 2

    def candidate(turns):
        suffix = history[-2*turns:] if turns else []
        messages = [{"role": "system", "content": system}, *suffix,
                    {"role": "user", "content": user}]
        return messages, render(messages)

    # Grow a recent suffix exponentially, then refine the first overflowing
    # interval. Avoid repeatedly tokenizing dozens of already obsolete turns.
    best = candidate(0)
    if len(best[1]) > budget:
        raise ValueError("System prompt and current request exceed context budget")
    low, high = 0, min(4, n)
    while high > low:
        trial = candidate(high)
        if len(trial[1]) > budget:
            break
        best, low = trial, high
        high = min(n, high*2)
    while high-low > 1:
        mid = (low+high)//2
        trial = candidate(mid)
        if len(trial[1]) <= budget:
            best, low = trial, mid
        else:
            high = mid
    return best


def fit_context(render, system, history, user, budget):
    return fit_messages(render, system, history, user, budget)[1]


def common_prefix_length(left, right):
    for i, (a, b) in enumerate(zip(left, right)):
        if a != b:
            return i
    return min(len(left), len(right))


def reusable_prefix(cached, prompt):
    return bool(cached) and len(cached) < len(prompt) and prompt[:len(cached)] == cached


class LLM:
    def __init__(self, config):
        import optiq  # registers OptiQ weights with MLX LM
        import mlx.core as mx
        from mlx_lm import load, stream_generate
        from mlx_lm.models.cache import ArraysCache, make_prompt_cache
        from mlx_lm.sample_utils import make_sampler, make_logits_processors

        self.config = config
        self.mx = mx
        self.model, self.tokenizer = load(MODELS[config.model])
        self.generate_tokens = stream_generate
        self.make_cache = make_prompt_cache
        self.arrays_cache_type = ArraysCache
        self.sampler = make_sampler(temp=0.3, top_p=0.8, top_k=20)
        self.greedy = make_sampler(temp=0.0)
        vocab = self.tokenizer.get_vocab()
        eos = set(self.tokenizer.eos_token_ids)
        bias = {vocab[x]: float("-inf") for x in ("<image|>", "<audio|>", "<video|>") if x in vocab and vocab[x] not in eos}
        self.processors = make_logits_processors(logit_bias=bias)
        self.reset()

    def reset(self):
        self.cache = None
        self.cached = []
        self._checkpoint_tokens = 0
        self.last_reused = 0
        self.last_prompt_tokens = 0
        self.last_finish_reason = None

    def render(self, messages, generation=True):
        return render_prompt(self.tokenizer, messages, generation)

    def _prefill(self, tokens):
        for start in range(0, len(tokens), 512):
            batch = tokens[start:start + 512]
            self.model(self.mx.array([batch]), cache=self.cache)
            self.mx.eval([layer.state for layer in self.cache])

    def _is_recurrent(self, layer):
        return isinstance(layer, getattr(self, "arrays_cache_type", ()))

    def _supports_checkpoint(self):
        return bool(self.cache) and all(
            self._is_recurrent(layer) or isinstance(getattr(layer, "offset", None), int)
            for layer in self.cache
        )

    def _valid_checkpoint(self):
        if not self._supports_checkpoint() or self._checkpoint_tokens != len(self.cached):
            return False
        for layer in self.cache:
            if self._is_recurrent(layer):
                # ArraysCache has no token offset. Verify initialized state and
                # track the processed prefix ourselves. Never trim this state.
                slots = layer.cache
                if not slots or (self.cached and any(x is None for x in slots)):
                    return False
            elif layer.offset != len(self.cached):
                return False
        return True

    def _uncached_stream(self, prompt):
        self.cache = None
        self.cached = []
        self._checkpoint_tokens = 0
        self.last_reused = 0
        for chunk in self.generate_tokens(self.model, self.tokenizer,
                prompt=prompt, max_tokens=self.config.max_tokens,
                sampler=self.sampler, logits_processors=self.processors):
            self.last_finish_reason = getattr(chunk, "finish_reason", None)
            if chunk.text:
                yield chunk.text

    def stream(self, system, history, user, reference=""):
        self.last_finish_reason = None
        enriched = user
        if reference:
            enriched += "\n\n[Reference material: use only if relevant]\n" + reference + "\n[/Reference material]"
        messages, prompt = fit_messages(self.render, system, history, enriched, self.config.context_tokens)
        self.last_prompt_tokens = len(prompt)

        if os.environ.get("AI_TUTOR_DISABLE_PREFIX_CACHE") == "1":
            yield from self._uncached_stream(prompt)
            return

        canonical = [*messages[:-1], {"role": "user", "content": user}]
        stable = self.render(canonical, generation=False)
        stable_length = min(common_prefix_length(stable, prompt), len(prompt) - 1)
        # Limit only the retained checkpoint, never the actual prompt. The
        # remaining suffix is processed by generation exactly as before.
        cap = getattr(self.config, "prefix_cache_tokens", None)
        if cap is not None:
            stable_length = min(stable_length, cap)
        if stable_length <= 0:
            yield from self._uncached_stream(prompt)
            return
        stable = prompt[:stable_length]

        if (self.cache is None or not self._valid_checkpoint()
                or len(self.cached) > len(stable)
                or stable[:len(self.cached)] != self.cached):
            self.cache = self.make_cache(self.model)
            self.cached = []
            self._checkpoint_tokens = 0
        if not self._supports_checkpoint():
            yield from self._uncached_stream(prompt)
            return
        self.last_reused = len(self.cached)

        try:
            self._prefill(stable[self.last_reused:])
            self._checkpoint_tokens += len(stable) - self.last_reused
            self.cached = stable
            if not self._valid_checkpoint():
                raise RuntimeError("Unexpected cache offsets after prefill")
            # Never mutate the canonical checkpoint with temporary RAG or generation markers.
            working = deepcopy(self.cache)
            for chunk in self.generate_tokens(self.model, self.tokenizer,
                    prompt=prompt[stable_length:], prompt_cache=working,
                    max_tokens=self.config.max_tokens, sampler=self.sampler,
                    logits_processors=self.processors):
                self.last_finish_reason = getattr(chunk, "finish_reason", None)
                if chunk.text:
                    yield chunk.text
            if not self._valid_checkpoint():
                raise RuntimeError("Generation modified the stable checkpoint")
        except BaseException:
            self.cache = None
            self.cached = []
            self._checkpoint_tokens = 0
            raise

    def extract_structured(self, system, user, schema):
        """Opt-in constrained generation for exercise data, not for chat/memory."""
        if os.environ.get("AI_TUTOR_GUIDED") != "1":
            return self.extract(system, user)
        return self._extract(system, user, schema=schema)

    def extract(self, system, user):
        return self._extract(system, user)

    def _extract(self, system, user, schema=None):
        tokens = fit_context(self.render, system, [], user, self.config.context_tokens)
        self.last_prompt_tokens = len(tokens)
        self.last_reused = 0
        self.last_finish_reason = None
        # No conversation cache mutation. One extraction call per memory batch.
        processors = list(self.processors)
        if schema is not None:
            from .guided import make_json_mask
            processors.append(make_json_mask(self, schema, len(tokens)))
        parts = []
        reason = None
        for chunk in self.generate_tokens(self.model, self.tokenizer, prompt=tokens,
                max_tokens=1024, sampler=self.greedy, logits_processors=processors):
            parts.append(chunk.text or "")
            reason = chunk.finish_reason
        self.last_finish_reason = reason
        if reason != "stop":
            raise ValueError(f"Structured extraction did not finish normally (finish_reason={reason!r})")
        return "".join(parts)
