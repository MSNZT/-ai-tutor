"""Private A0 synthesis plan. Directions are review requirements, not speech.

Supertonic has no supported instruction control in our existing adapter.
Explicitly segment only authored spelling, number and sound sequences.
A different acoustic realization always needs human review.
"""
import json
import re
from pathlib import Path
if __package__:
    from .render_directions import a0_directions
else:
    from render_directions import a0_directions

PATH="authoring/audio_render/a0_supertonic.json"
PRACTICE_KINDS=frozenset(("audio_unit","integrated"))
SCOPES=("practice","diagnostic","recovery","all")

def text_tokens(text):
    # Allow spelling separators and punctuation only; actual spoken words
    # must stay in the same order. No lowercasing of submitted TTS text.
    return re.findall(r"[A-Za-z]+",text.casefold())

def plans(root,queue):
    root=Path(root)
    directions=a0_directions(root,queue)
    data=json.loads((root/PATH).read_bytes())
    if (set(data)!={"schema_version","level","status","segmented_clips"}
            or type(data["schema_version"]) is not int or data["schema_version"]!=1
            or data["level"]!="A0" or data["status"]!="candidate_only"
            or not isinstance(data["segmented_clips"],dict)):
        raise ValueError("Invalid A0 Supertonic plan")
    special=data["segmented_clips"]
    if set(special)-set(directions):
        raise ValueError("Unknown segmented A0 clip")
    result={}
    for job in queue["jobs"]:
        if job["level"]!="A0":
            continue
        cid=job["clip_id"]
        row=directions[cid]
        split=special.get(cid)
        if split is not None:
            if (not isinstance(split,dict) or set(split)!={"source","parts","gap_ms"}
                    or len(job["segments"])!=1 or split["source"]!=job["segments"][0]["text"]
                    or not isinstance(split["parts"],list) or not 2<=len(split["parts"])<=8
                    or any(not isinstance(p,str) or not p.strip() or len(p)>200 for p in split["parts"])
                    or type(split["gap_ms"]) is not int or not 350<=split["gap_ms"]<=1500
                    or text_tokens(split["source"])!=text_tokens(" ".join(split["parts"]))):
                raise ValueError("Stale or changed A0 speech segmentation: "+cid)
        result[cid]={"segments":[{"text":seg["text"],"speaker":seg["speaker"],
                        "parts":list(split["parts"]) if split else [seg["text"]],
                        "part_gap_ms":split["gap_ms"] if split else 0}
                        for seg in job["segments"]],
                    "gap_ms":row.get("gap_ms",350),
                    "instructions":list(row["instructions"])}
    return result

def select_jobs(queue,scope,clip_ids=()):
    if scope not in SCOPES or len(set(clip_ids))!=len(clip_ids):
        raise ValueError("Invalid audio scope or duplicate clip")
    selected=[j for j in queue["jobs"] if j["level"]=="A0"
              and (scope=="all" or
                   (scope=="practice" and j["source_kind"] in PRACTICE_KINDS) or
                   (scope=="diagnostic" and j["source_kind"] not in PRACTICE_KINDS) or
                   (scope=="recovery" and j["source_kind"]=="recovery"))
              and (not clip_ids or j["clip_id"] in clip_ids)]
    if not selected or set(clip_ids)-{j["clip_id"] for j in selected}:
        raise ValueError("No matching A0 clips in selected scope")
    return selected

def render_parts(segment,synthesize,rate):
    """Render one authoritative segment; inject actual PCM gaps, not SSML."""
    chunks=[]
    for part in segment["parts"]:
        data=synthesize(part,segment["speaker"],rate)
        if not isinstance(data,bytes) or not data or len(data)%2:
            raise ValueError("Invalid segment PCM")
        if chunks:
            chunks.append(b"\x00\x00"*(rate*segment["part_gap_ms"]//1000))
        chunks.append(data)
    return b"".join(chunks)

def segment_renderer(job,plan,synthesize):
    """Bind the existing render_candidate callback to the exact selected job.

    A cached candidate bypasses the callback. A new one must consume each
    original segment once, and never send the direction or answer to TTS.
    """
    pending=iter(zip(job["segments"],plan["segments"],plan["instructions"]))
    def render(text,voice,instruction,rate):
        try:
            original,segment,expected_instruction=next(pending)
        except StopIteration as exc:
            raise ValueError("Unexpected extra audio segment") from exc
        if original["text"]!=text or segment["text"]!=text or expected_instruction!=instruction:
            raise ValueError("Synthesis request differs from the private plan")
        return render_parts(segment,lambda part,speaker,target_rate:
                            synthesize(part,voice,target_rate),rate)
    return render
