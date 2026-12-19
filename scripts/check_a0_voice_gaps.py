#!/usr/bin/env python3
"""Replay unresolved A0 imitation WAVs and measure independent phone evidence.

Diagnostic only: no course progress changes, no DeepSeek, no learner DB.
Never replace the ASR string with the expected answer.
"""
import argparse
import hashlib
import io
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import wave
import zipfile
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_voice_io import enable_voice_checkout
from voice_beta_audio import MacStudentVoice,samples
from voice_beta_journal import wav_bytes
from voice_beta_tester import inventory
from course.lesson_planner import spoken_normalize
from course.guided_acoustics import assess,greedy,posteriors,supports,PHONES

# Deliberately different sounds, not merely different spellings. Targets
# are derived from the actual authored inventory and the archive gap list.
CONTROLS={
    "eat":"it","write":"white","sheep":"ship","book":"boot",
    "ship sheep":"sheep ship","teethe":"teeth","come":"comb",
}
# Independent contrasts chosen before any recognition. Homophones are
# neither spelling errors nor negative acoustic controls.
MATRIX_CONTROLS={
    "eat":("it","eight"),
    "write":("white","ride"),
    "sheep":("ship","she"),
    "book":("boot","buck"),
    "ship sheep":("sheep ship","ship ship","sheep sheep"),
    "teethe":("teeth","cheese"),
    "come":("comb","calm"),
}
def comparison_voices(listing,preferred,limit=3):
    installed=[]
    for line in listing.splitlines():
        match=re.match(r"^(.+?)\s+en_[A-Z]{2}\s+#",line)
        if match:
            name=match[1].strip()
            if name not in installed:installed.append(name)
    order=[preferred,"Daniel","Alex","Karen","Samantha","Moira","Tessa","Fiona",*installed]
    return list(dict.fromkeys(name for name in order if name in installed))[:limit]

def matrix_summary(rows):
    groups={}
    for row in rows:
        key=(row["voice"],row["task"],row["render_style"])
        g=groups.setdefault(key,{"voice":key[0],"task":key[1],"render_style":key[2],
                                  "positive":0,"negative":0,"asr_positive":0,
                                  "asr_false_match":0,"phone_positive":0,"phone_false_match":0,
                                  "phone_uncertain":0,"phone_unavailable":0})
        if row["positive"]:
            g["positive"]+=1
            g["asr_positive"]+=int(row["asr_matches_target"])
            g["phone_positive"]+=int(row["phone_status"]=="match")
        else:
            g["negative"]+=1
            g["asr_false_match"]+=int(row["asr_matches_target"])
            g["phone_false_match"]+=int(row["phone_status"]=="match")
        g["phone_uncertain"]+=int(row["phone_status"]=="uncertain")
        g["phone_unavailable"]+=int(row["phone_status"] in ("unsupported","unavailable"))
    return list(groups.values())

def read_pcm(raw):
    with wave.open(io.BytesIO(raw),"rb") as w:
        if (w.getnchannels(),w.getsampwidth(),w.getframerate())!=(1,2,16000):
            raise ValueError("Expected 16 kHz mono PCM16")
        if not 1<=w.getnframes()<=16000*15:
            raise ValueError("Unexpected capture length")
        pcm=w.readframes(w.getnframes())
        if len(pcm)!=w.getnframes()*2:
            raise ValueError("Truncated capture")
        return pcm

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--voice-root",type=Path,required=True)
    parser.add_argument("--archive",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--voice-en")
    parser.add_argument("--compare-voices",action="store_true",help="Independent multi-voice matrix; skip historical replay and do not change course progress")
    args=parser.parse_args()
    if args.output.exists():parser.error("Output must be a new path")
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
    enable_voice_checkout(args.voice_root)
    from ai_tutor.inference.stt import SpeechToText
    from ai_tutor.inference.pronunciation import Pronunciation,model_path,normalize_audio
    from ai_tutor.config import Config
    stt=SpeechToText()
    phone_session=None
    phone_error=None
    try:
        # Config only locates the existing model; the learner DB is not opened.
        path=model_path(Config().db)
        phone_session=Pronunciation._open(path)
    except Exception as exc:
        phone_error=type(exc).__name__+": "+str(exc)[:300]
    steps=inventory()
    results=[]
    def utility(command,*,capture=False,timeout=30):
        result=subprocess.run(command,stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                              stderr=subprocess.PIPE,timeout=timeout,check=True)
        return result.stdout
    with tempfile.TemporaryDirectory(prefix="a0-gap-check-") as tmp, zipfile.ZipFile(args.archive) as source:
        root=Path(tmp)
        summary=json.loads(source.read("summary.json"))
        manifest=json.loads(source.read("manifest.json"))
        gaps=summary["route_coverage"]["diagnostic_model_unverified"]
        if not summary["route_coverage"]["route_accounted"] or not gaps:
            raise ValueError("Expected a complete diagnostic route with unresolved models")
        if manifest["expected_guided_steps"]!=list(steps):
            raise ValueError("Authored inventory differs from the original run")
        voice=MacStudentVoice(root/"cache",utility,args.voice_en or manifest.get("voice_en"),manifest.get("voice_ru"))
        actions=[json.loads(line) for line in source.read("actions.jsonl").splitlines() if line.strip()]
        probes={(r["session"],r["turn"]):r for r in actions if r.get("kind")=="probe"}
        asr={(r["session"],r["turn"]):r for r in actions if r.get("kind")=="asr"}
        names=set(source.namelist())
        def check(task,label,actual,pcm,positive,historical=None,*,voice_name=None,style="original"):
            voice_name=voice_name or voice.english
            step=steps[task]
            expected=step["accept"][0]
            x=samples(pcm)
            start=time.monotonic()
            result=stt.recognize(x,"en")
            recognized=result.text if result else ""
            row={"task":task,"case":label,"intended":actual,"target":expected,
                 "voice":voice_name,"render_style":style,"pcm_sha256":hashlib.sha256(pcm).hexdigest(),
                 "positive":positive,"historical_asr":historical,"asr":recognized,
                 "asr_matches_target":any(spoken_normalize(recognized)==spoken_normalize(v) for v in step["accept"]),
                 "asr_seconds":round(time.monotonic()-start,4)}
            if phone_session is not None and supports(expected):
                start=time.monotonic()
                try:
                    audio=normalize_audio(x)
                    if audio is None:
                        row["phone_status"]="uncertain"
                    else:
                        audio=np.ascontiguousarray(audio,dtype=np.float32)
                        logits=phone_session.run([phone_session.get_outputs()[0].name],
                            {phone_session.get_inputs()[0].name:audio[None,:]})[0]
                        if logits.ndim!=3 or logits.shape[0]!=1 or logits.shape[2]!=len(PHONES):
                            raise ValueError("Unexpected phoneme model output")
                        values=logits[0].tolist()
                        observed,peaks=greedy(posteriors(values))
                        evidence=assess(expected,values)
                        row.update(phone_status=evidence.status,phones=list(observed),
                                   phone_peaks=[round(p,4) for p in peaks],
                                   phone_message=evidence.text)
                except Exception as exc:
                    row.update(phone_status="unavailable",phone_error=type(exc).__name__)
                row["phone_seconds"]=round(time.monotonic()-start,4)
            else:
                row["phone_status"]="unsupported" if not supports(expected) else "unavailable"
            file=f"{len(results)+1:03d}-{task}-{label}.wav"
            (root/file).write_bytes(wav_bytes(pcm))
            row["file"]=file
            results.append(row)
            print(json.dumps(row,ensure_ascii=False),flush=True)
        matrix_voices=[]
        if args.compare_voices:
            listing=utility(["say","-v","?"],capture=True).decode("utf-8",errors="replace")
            matrix_voices=comparison_voices(listing,voice.english)
            if not matrix_voices:raise ValueError("No installed English voices")
            for i,voice_name in enumerate(matrix_voices):
                speaker=MacStudentVoice(root/"cache",utility,voice_name,voice.russian)
                for task in gaps:
                    step=steps.get(task)
                    if not step or step["kind"]!="model":raise ValueError("Unexpected diagnostic step: "+task)
                    expected=step["accept"][0]
                    controls=MATRIX_CONTROLS.get(expected)
                    if not controls:continue
                    for style in ("bare","sentence"):
                        # One fixed synthesis rule for every positive and
                        # negative. Punctuation gives the synthesizer a
                        # complete utterance; no target text is fed to STT.
                        for n,(actual,positive) in enumerate([(expected,True),*((v,False) for v in controls)]):
                            spoken=actual if style=="bare" else actual[0].upper()+actual[1:]+"."
                            check(task,f"matrix-{i}-{style}-{n}",actual,
                                  speaker.render(spoken,"clean",42,variant=0),positive,
                                  voice_name=voice_name,style=style)
        for task in (() if args.compare_voices else gaps):
            step=steps.get(task)
            if not step or step["kind"]!="model":
                raise ValueError("Unexpected diagnostic step: "+task)
            expected=step["accept"][0]
            seen=set()
            for r in reversed(actions):
                if r.get("kind")!="student_audio":continue
                key=(r["session"],r["turn"])
                probe=probes.get(key,{})
                if probe.get("task")!=task or probe.get("condition")!="clean":continue
                actual=probe.get("text","")
                if not actual or not any(spoken_normalize(actual)==spoken_normalize(v) for v in step["accept"]):
                    continue
                name="audio/"+r["file"]
                if name not in names:continue
                raw=source.read(name)
                digest=hashlib.sha256(raw).hexdigest()
                if digest in seen:continue
                seen.add(digest)
                check(task,"historical",actual,read_pcm(raw),True,asr.get(key,{}).get("recognized"))
                if len(seen)>=3:break
            for variant in (0,1):
                check(task,"fresh",expected,voice.render(expected,"clean",42+variant,variant=variant),True)
            wrong=CONTROLS.get(expected)
            if wrong:
                check(task,"negative",wrong,voice.render(wrong,"clean",42),False)
        report={"scope":"diagnostic independent evidence only; not course credit or calibrated pronunciation",
                "source_commit":manifest["commit"],"voice":voice.english,
                "phone_model_error":phone_error,"cases":results,
                "unresolved":gaps,"comparison_voices":matrix_voices,
                "matrix_summary":matrix_summary(results) if args.compare_voices else []}
        (root/"summary.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        with zipfile.ZipFile(args.output,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=3) as out:
            for file in [root/"summary.json",*sorted(root.glob("*.wav"))]:
                out.write(file,file.name)
    print("REPORT:",args.output,flush=True)
    return 0

if __name__=="__main__":
    raise SystemExit(main())
