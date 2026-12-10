"""Offline EFLLex candidate queue; no automatic sense assignment or mastery."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import unicodedata

LEVELS = ("A1", "A2", "B1", "B2", "C1")
SOURCE = "https://cental.uclouvain.be/cefrlex/efllex/download/"
LICENSE = "CC-BY-NC-SA-4.0"

def normalise(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())

def build_candidates(source, course_root, level, limit=500):
    if level not in LEVELS or type(limit) is not int or limit <= 0:
        raise ValueError("Invalid candidate level or limit")
    source = Path(source)
    raw = source.read_bytes()
    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(text.splitlines(), delimiter="\t")
    if not reader.fieldnames:
        raise ValueError("Missing TSV header")
    reader.fieldnames = [name.strip().casefold() for name in reader.fieldnames]
    required = {"word", "tag", "total_freq@total"} | {"level_freq@" + l.lower() for l in LEVELS}
    if not required <= set(reader.fieldnames) or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError("Unsupported EFLLex header")
    root = Path(course_root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    # Forms only, not verified sense links. Repeated forms are retained as
    # candidates because a new POS or sense may be useful.
    form_matches = {}
    for entry in manifest["materials"]:
        if entry["kind"] != "lexical_unit":
            continue
        path = (root / entry["path"]).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("Material outside package")
        material = json.loads(path.read_text(encoding="utf-8"))
        for sense in material["senses"]:
            form_matches.setdefault(normalise(sense["expression"]), []).append(sense["id"])
    rows, seen = [], set()
    for line, row in enumerate(reader, 2):
        word, tag = row["word"].strip(), row["tag"].strip()
        if not word or not tag:
            raise ValueError(f"Missing expression or POS at line {line}")
        identity = (normalise(word), tag)
        if identity in seen:
            raise ValueError(f"Duplicate lemma/POS at line {line}")
        seen.add(identity)
        try:
            freq = {l: float(row["level_freq@" + l.lower()]) for l in LEVELS}
            total = float(row["total_freq@total"])
        except (ValueError, TypeError) as exc:
            raise ValueError(f"Invalid frequency at line {line}") from exc
        if any(not math.isfinite(v) or v < 0 for v in [total, *freq.values()]):
            raise ValueError(f"Invalid frequency at line {line}")
        if freq[level] <= 0:
            continue
        rows.append({"expression": word, "source_pos": tag, "frequency": freq,
                     "total_frequency": total, "requested_level": level,
                     "exact_form_candidate_sense_ids": sorted(form_matches.get(identity[0], [])),
                     "status": "needs_sense_theme_level_review"})
    rows.sort(key=lambda r: (-r["frequency"][level], -r["total_frequency"],
                             normalise(r["expression"]), r["source_pos"]))
    return {"schema_version": 1, "source": SOURCE, "attribution": "Luise Dürlich and Thomas François (2018), UCLouvain",
            "license": LICENSE, "input_sha256": hashlib.sha256(raw).hexdigest(),
            "transformation": "Read lemma/POS frequency rows; select positive requested-band frequencies, rank by band then total; exact form candidate links only.",
            "course_version": manifest["version"], "requested_level": level, "eligible_rows": len(rows),
            "candidate_rows": rows[:limit], "warning": "Receptive frequency candidates, not CEFR placement, required curriculum or mastered senses. Noncommercial share-alike source conditions apply."}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tsv", required=True, type=Path)
    parser.add_argument("--level", required=True, choices=LEVELS)
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--output", required=True, type=Path, help="Outside course package; source-derived file")
    args = parser.parse_args()
    if args.output.resolve().is_relative_to(args.root.resolve()):
        parser.error("Keep source-derived candidates outside the original course package")
    result = build_candidates(args.tsv, args.root, args.level, args.limit)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(result['candidate_rows'])} candidate rows; no course changes")

if __name__ == "__main__":
    main()
