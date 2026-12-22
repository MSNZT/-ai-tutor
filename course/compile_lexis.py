"""Reproduce the draft lexical material/scoring files from original authoring records."""
import argparse
import hashlib
import json
from pathlib import Path
import re

if __package__:
    from .lexical_schema import reveals_production_answer
else:
    from lexical_schema import reveals_production_answer

ROOT = Path(__file__).resolve().parent
LEVELS = ("a0", "a1", "a2", "b1", "b2", "c1")
RECEPTIVE = {"en.a2.lexis.03.o03", "en.b1.lexis.03.o02", "en.b2.lexis.03.o02", "en.c1.lexis.03.o02"}
NUMBERS = {"ноль":"0","десять":"10","двадцать":"20","сто":"100"}
PAST = {"go":"went","see":"saw","have":"had","buy":"bought","come":"came"}
INSTRUCTIONS = "Вводи небольшими порциями по знаниям ученика; объясняй значение в контексте, не читай весь список. Не показывай карточки при независимой проверке. Для receptive_first не требуй употребления сленга; оцени понимание и нейтральное перефразирование."
LIMITS = "Начальная тематическая выборка. Не полный словарный запас CEFR; произношение, дополнительные контексты, интервальные варианты и экспертная проверка не готовы."
# The outcome bank is not a lesson. A0 number records support rule-based
# sampling; household vocabulary is split between core and manual extension.
A0_BANK_NOTES = {
    "en.a0.lexis.02.o01": [
        " Числа: отдельно вводи 0–19, десятки 20–90 и 100; остальные 72 числа образуются по правилу «десяток + единица». Используй перемежающиеся примеры, не проходи все комбинации по списку.",
        " 101 запись о числах — банк вариантов для подстановки и проверки, а не 101 новое слово. Сочетания проверяй выборочно на новых числах; не начисляй индивидуальное освоение по изучению правила."
    ],
    "en.a0.lexis.03.o01": [
        " Основной маршрут знакомит с цветами, семьёй и частыми предметами. Основные тематические пакеты закреплены за подходящими уроками, их можно отложить и повторить позже. Остальные пакеты доступны в дополнительной библиотеке. Не назначай весь банк одним уроком.",
        " Productive_target обозначает желаемый тип упражнения для данной карточки, а не обязательный объём одного урока или условие выхода из A0. Расширение словаря не считается пройденным автоматически."
    ]
}

CRITERIA = {
    "recognition": "Проверить смысл выражения в данном контексте, принимать эквивалентные формулировки; не считать доказательством самостоятельного употребления.",
    "production": "Проверить целевое выражение, допустимые формы/сокращения и смысл. При корректном альтернативном выражении без целевого — ungraded для данного sense, не ошибка английского. Не требовать точного совпадения регистра и пунктуации вне задачи.",
    "transfer": "Оцени коммуникативный смысл и уместное самостоятельное употребление слов/выражений. Эталон — пример, не единственный ответ. Засчитывай только реально употреблённые смыслы; одна задача не подтверждает знание всех карточек."
}
def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"

def build(root=ROOT, check=False):
    root = Path(root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if manifest["status"] != "draft":
        raise ValueError("Authoring compiler only supports draft packages")
    outcomes = json.loads((root / "outcomes.json").read_text(encoding="utf-8"))["outcomes"]
    expected = {o["id"] for o in outcomes if o["domain"] == "lexis"}
    index = {x["id"]: x for x in manifest["materials"] if x["kind"] == "lexical_unit"}
    key_index = {x["level"]: x for x in manifest["lexical_scoring"]}
    seen, changes = set(), []
    def emit(entry, data):
        path = (root / entry["path"]).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("Path outside package")
        raw = dump(data).encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        if entry["sha256"] != digest or not path.is_file() or path.read_bytes() != raw:
            changes.append(entry["path"])
            if not check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
                entry["sha256"] = digest
    for level in LEVELS:
        source_path = f"authoring/lexis/{level}.json"
        source = json.loads((root / source_path).read_text(encoding="utf-8"))
        keys = []
        for record in source["records"]:
            oid = record["outcome_id"]
            if oid not in expected or oid in seen or record["level"] != level.upper() or source["level"] != level.upper():
                raise ValueError(f"Unknown, duplicate or wrong-level lexical outcome: {oid}")
            seen.add(oid)
            iid = f"material.{oid}.unit"
            entry = index[iid]
            if entry["review_status"] != "draft" or entry["revision"] != 1:
                raise ValueError("Do not overwrite reviewed or revised lexical units")
            senses, tasks = [], []
            def task(sid, phase, prompt, answer, evidence):
                tid = f"task.{sid}.{phase}" if sid else f"task.{oid}.lexical_transfer"
                if phase=="production" and reveals_production_answer(prompt,answer):
                    raise ValueError(f"Production prompt reveals the answer: {tid}")
                tasks.append({"id":tid,"sense_id":sid,"phase":phase,"modality":"text","prompt":prompt,"assistance":"none","evidence_candidate":evidence})
                keys.append({"task_id":tid,"material_id":iid,"revision":1,"outcome_id":oid,"sense_id":sid,"reference":answer,"criterion":CRITERIA[phase]})
            for i, sense in enumerate(record["senses"], 1):
                sid = f"sense.{oid}.{i:03d}"
                expression, meaning, pos = sense["expression"], sense["meaning_ru"], sense["pos"]
                register = "informal" if re.search("сарказм|грубоват|очень неформальн|неформальн|разговорн", meaning) else "formal" if "формальн" in meaning else "neutral_or_context_dependent"
                region = "both_or_variant" if "BrE" in meaning and "AmE" in meaning else "British" if "BrE" in meaning else "American" if "AmE" in meaning else "unspecified"
                mode = sense.get("learning_target", "receptive_first" if oid in RECEPTIVE else "productive_target")
                if mode not in ("receptive_first", "productive_target"):
                    raise ValueError(f"Unknown lexical learning target: {sid}")
                if pos == "number":
                    register = "neutral_or_context_dependent"
                senses.append({"id":sid,"expression":expression,"meaning_ru":meaning,"pos":pos,"example":sense["example"],"register":register,"region":region,"learning_target":mode,"pronunciation_status":"not_reviewed","provenance":"original_project_draft"})
                prompt = f"Какое число обозначает слово «{expression}»? Напиши цифрами." if pos == "number" else f"В контексте «{sense['example']}» объясни по-русски значение выражения «{expression}»."
                answer = NUMBERS.get(meaning, meaning) if pos == "number" else meaning
                task(sid,"recognition",prompt,answer,"recognition")
                if mode == "productive_target":
                    answer = sense.get("production_reference")
                    if answer is None:
                        answer = PAST[expression] if "(past)" in sense["cloze"] else expression
                    if not isinstance(answer, str) or not answer.strip() or "___" not in sense["cloze"]:
                        raise ValueError(f"Invalid production reference: {sid}")
                    cue = sense.get("production_cue_ru", meaning)
                    task(sid,"production",f"Заполни пропуск по смыслу ({cue}). {sense['cloze']}",answer,"controlled_production")
            task(None,"transfer",record["transfer_prompt"],record["transfer_reference"],"novel_transfer")
            instruction_note, limit_note = A0_BANK_NOTES.get(oid, ("", ""))
            payload = {"schema_version":1,"id":iid,"revision":1,"kind":"lexical_unit","level":source["level"],"language":"en","instruction_language":"ru","objective_ids":[oid],"prerequisites":[],"title":record["title"],"instructions":INSTRUCTIONS + instruction_note,"senses":senses,"tasks":tasks,"provenance":{"type":"original_draft","source":source_path},"review_status":"draft","limits":LIMITS + limit_note}
            if "alphabet_reference" in record:
                payload["alphabet_reference"] = record["alphabet_reference"]
                payload["alphabet_note"] = record["alphabet_note"]
            emit(entry, payload)
        emit(key_index[level.upper()], {"schema_version":1,"level":level.upper(),"keys":keys})
    if seen != expected or set(index) != {f"material.{oid}.unit" for oid in seen}:
        raise ValueError("Lexical source coverage mismatch")
    if changes and check:
        raise ValueError("Generated lexical artifacts differ: " + ", ".join(changes))
    if changes:
        (root / "manifest.json").write_text(dump(manifest), encoding="utf-8")
    print(f"Lexical compiler: {len(seen)} outcomes, {len(changes)} changed files")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()
    build(args.root, args.check)
