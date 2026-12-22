"""Formative CTC evidence for explicitly taught English imitation targets.

No transcript-to-pronunciation score, no CEFR/mastery credit. Likelihoods and
phone posterior peaks are uncalibrated model evidence, not percentages of
correct pronunciation. Pure Python: the course does not import the voice app.
"""
from dataclasses import dataclass
import math
import re

# Exact pinned ron-jo/hubert-base-phoneme-en-onnx export. Model card
# lists 39 ARPAbet labels + UNK/PAD/BOS/EOS, PAD blank id 40, and this
# SHA256. The relative BOS/EOS order is immaterial here: both extra IDs
# are non-phone evidence and force uncertainty when decoded. Keep their
# full probability mass; never slice or renormalize them away.
MODEL_SHA256="87d0debefeef6ebbc2b5e5bcdafeeebf171714c424abe517c66cedac198eba06"
PHONES=tuple("AA AE AH AO AW AY B CH D DH EH ER EY F G HH IH IY JH K L M N NG OW OY P R S SH T TH UH UW V W Y Z ZH [UNK] [PAD]".split())+("<special:41>","<special:42>")
BLANK=40
INDEX={p:i for i,p in enumerate(PHONES)}
NEG=-math.inf
# Explicit stressless ARPAbet variants for known A0 prompts. Do not generate
# pronunciations from an unverified STT transcript. Rhotic/non-rhotic variants
# are included where appropriate; unsupported realizations stay uncertain.
REFERENCES={
    "i":("AY",),"hi":("HH AY",),"hello":("HH AH L OW","HH EH L OW"),
    "bye":("B AY",),"goodbye":("G UH D B AY",),
    "yes":("Y EH S",),"no":("N OW",),"okay":("OW K EY",),
    "name":("N EY M",),"come":("K AH M",),"pen":("P EH N",),
    "eat":("IY T",),"write":("R AY T",),
    "book":("B UH K",),"cup":("K AH P",),"door":("D AO R","D AO"),
    "apple":("AE P AH L",),"red":("R EH D",),"blue":("B L UW",),
    "think":("TH IH NG K",),"this":("DH IH S",),
    "teeth":("T IY TH",),"teethe":("T IY DH",),
    "west":("W EH S T",),"vest":("V EH S T",),
    "wine":("W AY N",),"vine":("V AY N",),
    "ship":("SH IH P",),"sheep":("SH IY P",),
    "sit":("S IH T",),"seat":("S IY T",),
    "wet":("W EH T",),"vet":("V EH T",),"bit":("B IH T",),"beat":("B IY T",),
    "live":("L IH V",),"leave":("L IY V",),
    "thank you":("TH AE NG K Y UW","TH AE NG K Y UH","TH AE NG K Y AH"),
    "thanks":("TH AE NG K S",),"sorry":("S AA R IY","S AO R IY"),
    "i am sam":("AY AE M S AE M","AY AH M S AE M"),
    "i'm sam":("AY M S AE M",),"my name is sam":("M AY N EY M IH Z S AE M","M AY N EY M AH Z S AE M"),
    "i read":("AY R IY D",),"i work":("AY W ER K",),
    "i like tea":("AY L AY K T IY",),"i have tea":("AY HH AE V T IY",),
    "i'm fine":("AY M F AY N",),"i'm fine thanks":("AY M F AY N TH AE NG K S",),
    "please repeat":("P L IY Z R IH P IY T","P L IY Z R IY P IY T"),
    "think this":("TH IH NG K DH IH S",),
    "west vest":("W EH S T V EH S T",),"vest west":("V EH S T W EH S T",),
    "ship sheep":("SH IH P SH IY P",),
    "teacher":("T IY CH ER","T IY CH AH"),
    "afternoon":("AE F T ER N UW N","AE F T AH N UW N","AA F T AH N UW N"),
}
# Advice concerns only the observed contrast, not an alleged exact accent.
CUES={
    "TH":"Попробуй слегка поместить кончик языка между зубами и выдохнуть без голоса.",
    "DH":"Попробуй слегка поместить кончик языка между зубами и добавить голос.",
    "W":"Округли губы, не касаясь верхними зубами нижней губы.",
    "V":"Слегка коснись верхними зубами нижней губы и произнеси звук с голосом.",
    "IH":"Попробуй более расслабленный и открытый гласный, как в ship, не просто сокращая звук.",
    "IY":"Попробуй более высокий, передний гласный, как в sheep, не просто растягивая звук.",
    "B":"Сомкни губы и начни звук с голосом.",
}
CONTRASTS={
    "TH":frozenset(("DH","T","S","F")),"DH":frozenset(("TH","D","Z","V")),
    "W":frozenset(("V",)),"V":frozenset(("W",)),
    "IH":frozenset(("IY",)),"IY":frozenset(("IH",)),"B":frozenset(("P",)),
}

@dataclass(frozen=True)
class PhoneSpan:
    phone:str
    first_frame:int
    last_frame:int
    peak:float

@dataclass(frozen=True)
class AcousticResult:
    status:str
    text:str
    expected:tuple=()
    observed:tuple=()
    alignment:tuple=()

def target_key(text):
    return " ".join(re.sub(r"[^a-z' ]"," ",text.casefold().replace("’","'")).split())

def supports(text):
    return isinstance(text,str) and target_key(text) in REFERENCES

def eligible_sample(target,sample):
    """Confirmed exact imitation, not a written turn or ASR recovered guess.

    Explicit transcript review is not an acoustic prerequisite. Exact
    automatic transcripts can yield transient formative feedback, never a
    persisted contrast observation without explicit review.
    """
    if (not supports(target) or not isinstance(sample,dict)
            or sample.get("confirmed") is not True
            or type(sample.get("transcript_reviewed")) is not bool
            or sample.get("input_mode") in ("written","question")
            or not isinstance(sample.get("text"),str)
            or not isinstance(sample.get("wav"),bytes)
            or not sample["wav"]):
        return False
    if sample.get("stt_mask_recovered") and not sample["transcript_reviewed"]:
        return False
    return target_key(sample["text"])==target_key(target)

def logsum(values):
    # The forward pass supplies generators: consume exactly once, then reuse.
    values=tuple(values)
    top=max(values,default=NEG)
    if top==NEG:
        return NEG
    return top+math.log(sum(math.exp(v-top) for v in values))

def posteriors(logits):
    """Bounded [frames, vocabulary] log-softmax; reject bad model output."""
    if not 1<=len(logits)<=500:
        raise ValueError("Invalid frame count")
    result=[]
    for row in logits:
        if len(row)!=len(PHONES) or not all(math.isfinite(x) for x in row):
            raise ValueError("Invalid phone logits")
        peak=max(row)
        norm=math.log(sum(math.exp(x-peak) for x in row))
        result.append(tuple(float(x-peak-norm) for x in row))
    return result

def greedy(logp):
    tokens=[]
    peaks=[]
    last=BLANK
    for row in logp:
        k=max(range(len(row)),key=row.__getitem__)
        if k!=last and k!=BLANK:
            tokens.append(PHONES[k]);peaks.append(math.exp(row[k]))
        elif k==last and k!=BLANK:
            peaks[-1]=max(peaks[-1],math.exp(row[k]))
        last=k
    return tuple(tokens),tuple(peaks)

def align(logp,phones):
    """CTC forward likelihood plus Viterbi frame spans for a fixed sequence.

    Blank states separate repeated phones; a skip across equal neighboring
    labels is forbidden. Span boundaries are model frames, not calibrated
    acoustic timestamps. Returns (-inf, ()) when no valid path exists.
    """
    if not phones or any(p not in INDEX or INDEX[p]>=39 for p in phones):
        return NEG,()
    labels=[BLANK]
    for p in phones:
        labels.extend((INDEX[p],BLANK))
    n=len(labels)
    forward=[NEG]*n
    best=[NEG]*n
    forward[0]=best[0]=0.0
    history=[]
    for row in logp:
        f=[NEG]*n;v=[NEG]*n;back=[-1]*n
        for j,k in enumerate(labels):
            prev=[j]
            if j:prev.append(j-1)
            if j>=2 and k!=BLANK and k!=labels[j-2]:prev.append(j-2)
            f[j]=logsum(forward[i] for i in prev)+row[k]
            i=max(prev,key=best.__getitem__)
            if best[i]!=NEG:
                v[j]=best[i]+row[k];back[j]=i
        forward,best=f,v
        history.append(back)
    end=max((n-1,n-2),key=best.__getitem__)
    likelihood=logsum(forward[-2:])
    if best[end]==NEG:return NEG,()
    states=[]
    for back in reversed(history):
        states.append(end)
        end=back[end]
    states.reverse()
    spans=[]
    for j in range(1,n,2):
        frames=[i for i,state in enumerate(states) if state==j]
        if not frames:return NEG,()
        spans.append(PhoneSpan(PHONES[labels[j]],frames[0],frames[-1],
                               max(math.exp(logp[i][labels[j]]) for i in frames)))
    return likelihood,tuple(spans)

def assess(target,logits):
    """Only high-support single contrast cues; no insertion/deletion diagnosis."""
    if not supports(target):
        return AcousticResult("unsupported","Для этой фразы пока нет проверенного фонемного образца.")
    unknown=AcousticResult("uncertain","По записи не удалось уверенно оценить звуки. Это не означает ошибку произношения.")
    try:
        logp=posteriors(logits)
        observed,peaks=greedy(logp)
        if not observed or len(observed)>48 or any(p not in INDEX or INDEX[p]>=39 for p in observed) or min(peaks)<.65:
            return unknown
        refs=tuple(tuple(s.split()) for s in REFERENCES[target_key(target)])
        if observed in refs:
            _,spans=align(logp,observed)
            if spans and min(s.peak for s in spans)>=.65:
                return AcousticResult("match","Звуки согласуются с образцом. Это предварительная акустическая проверка.",observed,observed,spans)
            return unknown
        candidates=[]
        for ref in refs:
            if len(ref)!=len(observed):continue
            diff=[i for i,(a,b) in enumerate(zip(ref,observed)) if a!=b]
            if len(diff)!=1:continue
            i=diff[0]
            if observed[i] in CONTRASTS.get(ref[i],()) and peaks[i]>=.85:
                candidates.append((ref,i))
        # Never choose between competing explanations of the same recording.
        if len({(i,ref[i],observed[i]) for ref,i in candidates})!=1:
            return unknown
        score,observed_spans=align(logp,observed)
        expected_score,ref,spans=max(((p,r,s) for r in refs for p,s in (align(logp,r),)),key=lambda x:x[0])
        if not observed_spans or not spans or score-expected_score<2.0:
            return unknown
        if not any(r==ref for r,_ in candidates):
            return unknown
        i=next(i for r,i in candidates if r==ref)
        if min(s.peak for s in observed_spans)<.65 or observed_spans[i].peak<.85:
            return unknown
        return AcousticResult("cue","Возможно, звук отличается от образца. "+CUES[ref[i]],ref,observed,observed_spans)
    except (TypeError,ValueError,OverflowError,IndexError):
        return unknown
