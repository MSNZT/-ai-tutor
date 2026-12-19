#!/usr/bin/env python3
"""Real macOS synthetic spelling and Whisper check; no DeepSeek, no learner DB."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import zipfile
import tempfile
import wave
import io

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from course_voice_io import enable_voice_checkout
from voice_beta_audio import MacStudentVoice,samples
from voice_beta_journal import sync_bytes,sync_json,wav_bytes
from course.short_transcript import spelling_candidate
from course.lesson_planner import spoken_normalize

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--voice-root",type=Path,required=True)
    parser.add_argument("--previous-archive",type=Path)
    parser.add_argument("--previous-check",type=Path,help="Replay every exact WAV from the last spelling check")
    parser.add_argument("--output",type=Path,required=True)
    a=parser.parse_args()
    if a.output.exists():parser.error("Output must be a new ZIP path")
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
    enable_voice_checkout(a.voice_root)
    from ai_tutor.inference.stt import SpeechToText
    stt=SpeechToText()
    def utility(command,*,capture=False,timeout=30):
        result=subprocess.run(command,stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                              stderr=subprocess.PIPE,timeout=timeout,check=True)
        return result.stdout
    def measure(stage,operation):return operation()
    results=[]
    with tempfile.TemporaryDirectory(prefix="spelling-check-") as folder:
        root=Path(folder)
        voice=MacStudentVoice(root/"cache",utility)
        def run(label,expected,pcm,required):
            audio=samples(pcm)
            start=time.monotonic()
            original=stt.recognize(audio,"en")
            recovered=spelling_candidate(stt,audio,original,measure)
            text=recovered.text if recovered else ""
            match=spoken_normalize(text)==expected
            row={"case":label,"intended":expected,"original":original.text if original else "",
                 "recognized":text,"matches_intent":match,"required":required,
                 "seconds":round(time.monotonic()-start,3),
                 "segmented":bool(recovered and (recovered.diagnostics or {}).get("spelling_segments")),
                 "isolated_transcripts":(recovered.diagnostics or {}).get("isolated_transcripts",[]) if recovered else []}
            results.append(row)
            sync_bytes(root/(label+".wav"),wav_bytes(pcm))
            print(json.dumps(row,ensure_ascii=False),flush=True)
        if a.previous_archive:
            with zipfile.ZipFile(a.previous_archive) as z:
                name="audio/student-042-00254.wav"
                if name in z.namelist():
                    with wave.open(io.BytesIO(z.read(name)),"rb") as w:
                        if (w.getnchannels(),w.getsampwidth(),w.getframerate())!=(1,2,16000):
                            raise ValueError("Unexpected previous WAV format")
                        run("old-sam","s a m",w.readframes(w.getnframes()),False)
        if a.previous_check:
            with zipfile.ZipFile(a.previous_check) as z:
                previous=json.loads(z.read("summary.json"))
                for row in previous["cases"]:
                    label=row["case"]
                    if not label or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in label):
                        raise ValueError("Unexpected case identifier")
                    with wave.open(io.BytesIO(z.read(label+".wav")),"rb") as w:
                        if (w.getnchannels(),w.getsampwidth(),w.getframerate())!=(1,2,16000):
                            raise ValueError("Unexpected previous WAV format")
                        run("replay-"+label,row["intended"],w.readframes(w.getnframes()),False)
        cases=(("sam","s a m"),("sim","s i m"),("sbm","s b m"),("sm","s m"),
               ("alex","a l e x"),("ilex","i l e x"),("emily","e m i l y"))
        for style in ("literal","names"):
            for label,expected in cases:
                run(style+"-"+label,expected,voice.render(expected,"clean",42,
                    spelling=True,variant=0,letter_style=style),style=="literal")
        # No per-answer selection of the synthesis style or recognition result.
        # The default style must independently distinguish A/I and negative
        # controls; the alternate and historical WAVs are diagnostic evidence.
        required=[r for r in results if r["required"]]
        passed=bool(required) and all(r["matches_intent"] for r in required)
        sync_json(root/"summary.json",{"passed":passed,"voice":voice.english,"cases":results,
                  "scope":"Real acoustic replay, no tutor grading or human pronunciation evidence"})
        a.output.parent.mkdir(parents=True,exist_ok=True)
        with zipfile.ZipFile(a.output,"x",compression=zipfile.ZIP_DEFLATED) as z:
            for file in [root/"summary.json",*sorted(root.glob("*.wav"))]:z.write(file,file.name)
    print("REPORT:",a.output,flush=True)
    return 0 if passed else 1

if __name__=="__main__":
    raise SystemExit(main())
