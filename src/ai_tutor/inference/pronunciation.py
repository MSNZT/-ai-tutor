"""Experimental, local phone feedback for known short English read-aloud prompts.

CTC phone hypotheses are not calibrated pronunciation scores. Never use these
results to grade the course, vocabulary, accent, stress, or intonation.
"""
from dataclasses import dataclass
from pathlib import Path
import hashlib
import os
import re
import numpy as np

REPO = 'ron-jo/hubert-base-phoneme-en-onnx'
FILENAME = 'hubert_phoneme_int8.onnx'
SHA256 = '87d0debefeef6ebbc2b5e5bcdafeeebf171714c424abe517c66cedac198eba06'
# Source tokenizer: Peacockery/hubert-base-phoneme-en/vocab.json.
PHONES = tuple('AA AE AH AO AW AY B CH D DH EH ER EY F G HH IH IY JH K L M N NG OW OY P R S SH T TH UH UW V W Y Z ZH [UNK] [PAD]'.split())
BLANK = 40
SAMPLE_RATE = 16000
MAX_SECONDS = 8
MAX_FREE_SECONDS = 20

# A small authored bank, stress-less ARPAbet. Some common vowel/reduction
# alternatives are accepted; unmatched realizations remain inconclusive.
REFERENCES = {
    'hello': ('HH AH L OW', 'HH EH L OW'),
    'bye': ('B AY',),
    'thank you': ('TH AE NG K Y UW', 'TH AE NG K Y UH', 'TH AE NG K Y AH'),
    "i'm alex": ('AY M AE L IH K S', 'AY M AE L AH K S', 'AY M AE L EH K S'),
    "what's your name": ('W AH T S Y AO R N EY M', 'W AA T S Y AO R N EY M',
                         'W AH T S Y ER N EY M', 'W AA T S Y ER N EY M',
                         'W AH T S Y AO N EY M', 'W AA T S Y AO N EY M'),
}
# Only explicit pedagogically useful contrasts. No deletion diagnosis.
CUES = {
    ('TH','T'): 'Обрати внимание на первый звук в thank: слегка помести кончик языка между зубами и выдохни без голоса, не превращая звук в t.',
    ('TH','S'): 'Обрати внимание на звук th в thank: кончик языка слегка между зубами, воздух проходит свободно. Это не совсем s.',
    ('TH','F'): 'Для th в thank попробуй направить воздух между языком и зубами, а не между губой и зубами.',
    ('B','P'): 'В слове bye попробуй начать со звонкого b: сомкни губы и произнеси звук с голосом.',
}


def re_english(sample):
    return bool(re.search(r'[A-Za-z]',sample)) and not re.search(r'[А-Яа-яЁё]',sample)


def reference_key(sample):
    return sample.strip().casefold().replace('’', "'").rstrip('!.?').strip()


def model_path(db_path):
    return Path(db_path).parent / 'models' / FILENAME


def verify_model(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            digest.update(chunk)
    if digest.hexdigest() != SHA256:
        raise ValueError('Unexpected pronunciation model checksum')


def normalize_audio(audio, *, max_seconds=MAX_SECONDS):
    x = np.asarray(audio, dtype=np.float32)
    if x.ndim != 1 or not SAMPLE_RATE * .25 <= x.size <= SAMPLE_RATE * max_seconds:
        return None
    if not np.isfinite(x).all() or np.max(np.abs(x)) > 1.01:
        return None
    if np.mean(np.abs(x) >= .99) > .02:
        return None
    x = x - x.mean()
    rms = float(np.sqrt(np.mean(x*x)))
    if rms < .003:
        return None
    return x / np.sqrt(rms*rms + 1e-7)


@dataclass(frozen=True)
class Phone:
    token: str
    confidence: float


@dataclass(frozen=True)
class Feedback:
    status: str
    text: str
    observed: tuple[str, ...] = ()


def decode(logits):
    x = np.asarray(logits, dtype=np.float32)
    if x.ndim != 3 or x.shape[0] != 1 or x.shape[2] != len(PHONES) or not 1 <= x.shape[1] <= 1100 or not np.isfinite(x).all():
        raise ValueError('Unexpected phone logits')
    x=x[0]
    best=x.argmax(axis=1)
    # Softmax works for logits and already log-normalized posteriors.
    shifted=x-x.max(axis=1,keepdims=True)
    peak=1/np.exp(shifted).sum(axis=1)
    output=[]; last=-1
    for token,p in zip(best,peak):
        token=int(token); p=float(p)
        if token!=last:
            if token!=BLANK:output.append(Phone(PHONES[token],p))
        elif token!=BLANK and p>output[-1].confidence:
            output[-1]=Phone(PHONES[token],p)
        last=token
    return tuple(output)


def feedback(sample, phones):
    key=reference_key(sample)
    refs=[tuple(s.split()) for s in REFERENCES.get(key,())]
    observed=tuple(p.token for p in phones)
    uncertain=Feedback('uncertain','По этой записи я не могу уверенно оценить отдельные звуки. Продолжим.',observed)
    if not refs or not phones or any(p.token=='[UNK]' or not .60<=p.confidence<=1 for p in phones):
        return uncertain
    if observed in refs:
        return Feedback('match','Распознанная последовательность звуков близка к образцу.',observed)
    # No generic edit-distance penalty. Diagnose only a single unambiguous
    # substitution in an otherwise matching sequence, with a known cue.
    alternatives=set()
    for ref in refs:
        if len(ref)!=len(observed):continue
        diff=[i for i,(a,b) in enumerate(zip(ref,observed)) if a!=b]
        if len(diff)==1:
            i=diff[0];alternatives.add((i,ref[i],observed[i]))
    if len(alternatives)==1:
        i,a,b=alternatives.pop()
        if (a,b) in CUES and phones[i].confidence>=.85:
            return Feedback('cue','Возможно, здесь стоит немного поработать над звуком. '+CUES[a,b],observed)
    return uncertain


class Pronunciation:
    def __init__(self,path, *, session_factory=None):
        self.path=Path(path);self.session=None;self.failed=False
        self.session_factory=session_factory or self._open

    @staticmethod
    def _open(path):
        import onnxruntime as ort
        verify_model(path)
        options=ort.SessionOptions()
        options.intra_op_num_threads=2;options.inter_op_num_threads=1
        options.execution_mode=ort.ExecutionMode.ORT_SEQUENTIAL
        options.enable_cpu_mem_arena=False
        options.enable_mem_pattern=False
        return ort.InferenceSession(str(path),sess_options=options,providers=['CPUExecutionProvider'])

    def available(self,sample):
        return (os.environ.get('AI_TUTOR_PRONUNCIATION','1')!='0' and not self.failed
                and self.path.is_file() and reference_key(sample) in REFERENCES)

    def assess(self,sample,audio):
        if not self.available(sample):return None
        x=normalize_audio(audio)
        if x is None:return Feedback('uncertain','Запись недостаточно ясная для анализа звуков. Продолжим.')
        try:
            if self.session is None:self.session=self.session_factory(self.path)
            inputs=self.session.get_inputs();outputs=self.session.get_outputs()
            if len(inputs)!=1 or len(outputs)!=1:raise ValueError('Unexpected phone model interface')
            logits=self.session.run([outputs[0].name],{inputs[0].name:x[None,:]})[0]
            return feedback(sample,decode(logits))
        except Exception as exc:
            # Never block the course or pretend that STT is acoustic evidence.
            self.failed=True;self.session=None
            print('Pronunciation model unavailable: '+type(exc).__name__,flush=True)
            return Feedback('unavailable','Анализ звуков пока недоступен. Продолжим занятие.')

    def assess_transcript(self, sample, audio):
        """Compare a recognized English utterance to dictionary phones.

        The transcript is a hypothesis, not a known intended phrase. For
        spontaneous speech do not diagnose substitutions or award scores:
        coarticulation, accent variants and recognition errors can explain
        differences. This method has no effect on course evidence.
        """
        from .phone_references import reference_sequences
        if os.environ.get('AI_TUTOR_PRONUNCIATION','1')=='0' or self.failed or not self.path.is_file():
            return Feedback('unavailable','Акустическая модель недоступна.')
        if not re_english(sample):
            return Feedback('not_english','Анализ звуков доступен для английской речи.')
        refs=tuple(tuple(s.split()) for s in REFERENCES.get(reference_key(sample),()))
        if not refs:
            refs=reference_sequences(sample)
        refs=tuple(r for r in refs if all(p in PHONES[:39] for p in r))
        if not refs:
            return Feedback('uncertain','Не удалось подобрать надёжный фонемный образец для этой реплики.')
        x=normalize_audio(audio,max_seconds=MAX_FREE_SECONDS)
        if x is None:
            return Feedback('uncertain','Запись недостаточно ясная для анализа звуков.')
        try:
            if self.session is None:
                self.session=self.session_factory(self.path)
            inputs=self.session.get_inputs();outputs=self.session.get_outputs()
            if len(inputs)!=1 or len(outputs)!=1:
                raise ValueError('Unexpected phone model interface')
            phones=decode(self.session.run([outputs[0].name],{inputs[0].name:x[None,:]})[0])
            observed=tuple(p.token for p in phones)
            if phones and all(.60<=p.confidence<=1 and p.token!='[UNK]' for p in phones) and observed in refs:
                return Feedback('match','Распознанные звуки согласуются с английским текстом реплики. Это не оценка акцента.',observed)
            return Feedback('uncertain','Фонемы не удалось уверенно сопоставить с текстом. Это не обязательно ошибка произношения.',observed)
        except Exception as exc:
            self.failed=True;self.session=None
            print('Pronunciation model unavailable: '+type(exc).__name__,flush=True)
            return Feedback('unavailable','Анализ звуков пока недоступен.')

    def release(self):
        self.session=None
