"""Local Russian stress preprocessing for TTS only."""
import logging
import re
import unicodedata
from time import perf_counter

LOG = logging.getLogger(__name__)
VOWELS = 'аеёиоуыэюяАЕЁИОУЫЭЮЯ'
ACUTE = '\u0301'
PLUS = re.compile(r'\+([' + VOWELS + r'])')
MARK = re.compile(r'([' + VOWELS + r'])\u0301')
WORD = re.compile(r'[А-Яа-яЁё\u0301]+')
# Only unambiguous forms: homographs must remain context-dependent.
OVERRIDES = {
    'здороваться': 'здоро́ваться',
    'поздороваться': 'поздоро́ваться',
    'поздоровайся': 'поздоро́вайся',
    'здоровайся': 'здоро́вайся',
    'прощаться': 'проща́ться',
    'попрощаться': 'попроща́ться',
}


def _overrides(text):
    def replace(match):
        word = match.group()
        if ACUTE in word:
            return word
        corrected = OVERRIDES.get(word.lower())
        if corrected is None:
            return word
        if word.isupper():
            return corrected.upper()
        if word[0].isupper():
            return corrected[0].upper() + corrected[1:]
        return corrected
    return WORD.sub(replace,text)


def _same_text(source, result):
    # Allow stress marks and ё recovery, never a lexical rewrite.
    def normalize(text):
        return unicodedata.normalize('NFC',text.replace(ACUTE,'')).replace('ё','е').replace('Ё','Е')
    return normalize(source)==normalize(result)


class RussianStress:
    def __init__(self, *, enabled=True, factory=None):
        self.enabled = enabled
        self.factory = factory
        self.model = None
        self.failed = False
        self.load_ms = 0.
        self.last = {}

    def prepare(self):
        if not self.enabled or self.model is not None or self.failed:
            return
        started = perf_counter()
        try:
            factory = self.factory
            if factory is None:
                from ruaccent import RUAccent
                factory = RUAccent
            model = factory()
            model.load(omograph_model_size='turbo3.1',use_dictionary=False,device='CPU')
            self.model = model
        except Exception as exc:
            self.failed = True
            LOG.warning('RUAccent unavailable; using stress dictionary (%s)',type(exc).__name__)
        finally:
            self.load_ms = round((perf_counter()-started)*1000,2)

    def apply(self, text):
        started = perf_counter()
        if not self.enabled:
            self.last = {'stress_mode':'disabled','stress_ms':0.}
            return text
        self.prepare()
        output = _overrides(text)
        mode = 'dictionary'
        if self.model is not None:
            try:
                # The library uses + before the vowel, whereas Supertonic
                # understands a combining acute accent after the vowel.
                # Preserve manual marks, numeric plus signs, and Latin tokens.
                marked = MARK.sub(r'+\1',output)
                result = self.model.process_all(marked)
                result = PLUS.sub(lambda m:m.group(1)+ACUTE,result)
                # Existing literal plus signs must not be interpreted as stress.
                if _same_text(output,result):
                    output = _overrides(result)
                    mode = 'ruaccent'
                else:
                    LOG.warning('RUAccent changed non-stress text; using dictionary')
            except Exception as exc:
                LOG.warning('RUAccent failed for fragment (%s); using dictionary',type(exc).__name__)
        self.last = {'stress_mode':mode,'stress_ms':round((perf_counter()-started)*1000,2)}
        return output
