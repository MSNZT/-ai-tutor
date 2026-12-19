"""Маска декодирования Qwen3-ASR для парного аудита и выборочного повтора.

Веса и tokenizer не изменяются; ограничиваются только logits. Ни один
метод не принимает текст задания, эталон, hotwords или историю диалога.
"""
from contextlib import contextmanager
import inspect
import unicodedata

# Правило языка и правило письменности раздельны. Добавление языка
# с латиницей не требует второй модели или расширения маски письменности.
SCRIPTS = {
    "English": "LATIN", "Russian": "CYRILLIC", "Spanish": "LATIN",
    "German": "LATIN", "French": "LATIN", "Italian": "LATIN",
    "Portuguese": "LATIN",
}
DEFAULT_LANGUAGES = ("English", "Russian")
END = "<asr_text>"


def supported_text_piece(piece, scripts):
    """Консервативная маска полных Unicode-токенов, не языковой словарь.

    Отдельные неполные UTF-8 токены декодируются как U+FFFD: запрещаем
    их, вместо того чтобы незаметно пропустить фрагменты чужих букв.
    Это может ухудшить редкие кириллические имена; проверяется отдельно.
    """
    if not piece or "\ufffd" in piece:
        return False
    for char in piece:
        cat = unicodedata.category(char)
        name = unicodedata.name(char, "")
        if char in "\t\n\r ":
            continue
        if cat.startswith("L"):
            if not any(name.startswith(s + " ") for s in scripts):
                return False
        elif cat.startswith("M"):
            if not name.startswith("COMBINING "):
                return False
        elif cat.startswith("P") or cat == "Nd" or cat == "Zs":
            continue
        elif (char.isascii() and cat.startswith("S")) or cat in ("Sc", "Sm"):
            continue
        else:
            return False
    return True


class MaskSpec:
    """Неизменяемые правила одной языковой пары, построенные из tokenizer."""
    def __init__(self, tokenizer, eos_ids, languages=DEFAULT_LANGUAGES):
        self.languages = tuple(languages)
        if (not self.languages or len(set(self.languages)) != len(self.languages)
                or any(lang not in SCRIPTS for lang in self.languages)):
            raise ValueError("Неподдерживаемый языковой профиль")
        self.scripts = frozenset(SCRIPTS[lang] for lang in self.languages)
        self.eos = frozenset(map(int, eos_ids))
        if not self.eos:
            raise ValueError("EOS не найден")
        self.header = {}
        self.complete = {}
        for label in (*self.languages, "None"):
            text = f"language {label}{END}"
            ids = tuple(tokenizer.encode(text, add_special_tokens=False))
            if not ids or tokenizer.decode(list(ids), skip_special_tokens=False,
                                           clean_up_tokenization_spaces=False) != text:
                raise ValueError("Непроверенный формат заголовка ASR")
            if self.eos.intersection(ids):
                raise ValueError("EOS внутри заголовка")
            for i, token in enumerate(ids):
                self.header.setdefault(ids[:i], set()).add(token)
            self.complete[ids] = label
        if set(self.complete).intersection(self.header):
            raise ValueError("Неоднозначный префикс заголовка")
        # Никаких предположений о номерах токенов. Исключаем added/special
        # токены из текста (включая asr_text); разрешаем EOS отдельно.
        special = set(tokenizer.all_special_ids) | set(tokenizer.get_added_vocab().values())
        vocab_ids = sorted(set(tokenizer.get_vocab().values()) - special)
        self.body = set(self.eos)
        # batch_decode быстрее одиночных вызовов через Python.
        for start in range(0, len(vocab_ids), 2048):
            ids = vocab_ids[start:start+2048]
            decoded = tokenizer.batch_decode([[x] for x in ids], skip_special_tokens=False,
                                             clean_up_tokenization_spaces=False)
            if len(decoded) != len(ids):
                raise ValueError("Несовместимый tokenizer")
            self.body.update(i for i, p in zip(ids, decoded)
                             if supported_text_piece(p, self.scripts))
        if not self.body - self.eos:
            raise ValueError("Пустая маска текста")


class MaskSampler:
    """Новый объект состояния на чанк, кеш булевых масок общий для профиля.

    Автомат ограничивает только метаданные языка, сохраняя None и EOS.
    После заголовка header-only возвращает исходный greedy sampler.
    """
    def __init__(self, mx, spec, *, script_mask, cache):
        self.mx, self.spec, self.script_mask, self.cache = mx, spec, script_mask, cache
        self.prefix = ()
        self.stage = "header"
        self.header_changed = 0

    def _restricted(self, logits, ids, key):
        import numpy as np
        n = logits.shape[-1]
        cache_key = (n, key)
        if cache_key not in self.cache:
            if not ids or min(ids) < 0 or max(ids) >= n:
                raise ValueError("Маска не соответствует размеру словаря модели")
            allowed = np.zeros(n, dtype=bool)
            allowed[list(ids)] = True
            self.cache[cache_key] = self.mx.array(allowed)
        # Отрицательная бесконечность запрещает выбор, не меняет веса.
        return self.mx.argmax(self.mx.where(self.cache[cache_key], logits, -float("inf")), axis=-1)

    def __call__(self, logits):
        if self.stage == "body":
            if self.script_mask:
                return self._restricted(logits, self.spec.body, "body")
            return self.mx.argmax(logits, axis=-1)
        if self.stage == "end":
            return self._restricted(logits, self.spec.eos, "end")
        choices = self.spec.header[self.prefix] | self.spec.eos
        token = self._restricted(logits, choices, self.prefix)
        value = int(token.item())  # Только несколько токенов заголовка; не каждое слово.
        raw = int(self.mx.argmax(logits, axis=-1).item())
        self.header_changed += int(value != raw)
        if value in self.spec.eos:
            self.stage = "end"
        else:
            self.prefix += (value,)
            if self.prefix in self.spec.complete:
                self.stage = "end" if self.spec.complete[self.prefix] == "None" else "body"
        return token


def resolve_sampler_hook(model):
    """Находим фактического владельца метода, включая обёртку MLX Model.

    В mlx-audio 0.6.12 load_model возвращает Model с делегированием
    через __getattr__ к Qwen3ASRModel. Патчить класс Model бессмысленно:
    generate() выполняется на внутреннем экземпляре.
    """
    method = getattr(model, "stream_generate", None)
    target = getattr(method, "__self__", None)
    if target is None:
        raise RuntimeError(f"Не найден связанный stream_generate у {type(model).__name__}")
    cls = type(target)
    original = getattr(cls, "stream_generate", None)
    if original is None:
        raise RuntimeError(f"Не найден метод stream_generate у {cls.__name__}")
    sig = inspect.signature(original)
    if "sampler" not in sig.parameters:
        raise RuntimeError(f"{cls.__name__}.stream_generate не принимает sampler")
    return target, cls, original, sig


@contextmanager
def install_sampler(model, mx, spec, mode, cache):
    """Только для однопоточного стенда, без правки site-packages.

    Используем штатный generate(), включая его padding/chunking/parsing.
    Низкоуровневый hook должен действительно вызываться; иначе тест
    останавливается, вместо того чтобы тихо измерять нейтральный ASR.
    """
    if mode not in ("header", "header-script"):
        raise ValueError("Неизвестный режим маски")
    target, cls, original, sig = resolve_sampler_hook(model)
    owned = "stream_generate" in cls.__dict__
    samplers = []
    def wrap(instance, *args, **kwargs):
        if instance is not target:
            return original(instance, *args, **kwargs)
        bound = sig.bind(instance, *args, **kwargs)
        sampler = MaskSampler(mx, spec, script_mask=mode == "header-script", cache=cache)
        samplers.append(sampler)
        bound.arguments["sampler"] = sampler
        return original(*bound.args, **bound.kwargs)
    cls.stream_generate = wrap
    try:
        yield samplers
        if not samplers or not all(s.stage != "header" for s in samplers):
            raise RuntimeError("Hook декодирования не использован; результат недействителен")
    finally:
        if owned:
            cls.stream_generate = original
        else:
            del cls.stream_generate
