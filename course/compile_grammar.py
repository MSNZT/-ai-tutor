"""Rebuild draft grammar units from authored sources; never change release evidence."""
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"

def task_format(prompt):
    for pattern, kind in (
        (r"^Вставь|^Заполни|^Поставь", "cloze"),
        (r"^Исправь|^Отредактируй", "correction"),
        (r"^Выбери", "selection_text"),
        (r"^Перепиши|^Перефразируй|^Сожми|^Сократи|^Соедини|^Объедини|^Замени", "transformation"),
        (r"^Переведи", "translation"),
        (r"^Собери|^Упорядочь", "reorder_text"),
    ):
        if re.search(pattern, prompt):
            return kind
    return "free_response"

def build(root=ROOT, check=False):
    root = Path(root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if manifest["status"] != "draft":
        raise ValueError("Authoring compiler only supports draft packages")
    outcomes = json.loads((root / "outcomes.json").read_text(encoding="utf-8"))
    target = {o["id"]: o for o in outcomes["outcomes"] if o["domain"] == "grammar"}
    indexed = {m["id"]: m for m in manifest["materials"] if m["kind"] == "grammar_unit"}
    expected_keys = {x["level"]: x for x in manifest["scoring_keys"]}
    found = set()
    changed = []
    def emit(path, content, entry):
        raw = dump(content).encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        if entry["sha256"] != digest or not (root / path).is_file() or (root / path).read_bytes() != raw:
            changed.append(path)
            if not check:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_bytes(raw)
                entry["sha256"] = digest
    for level in ("a0", "a1", "a2", "b1", "b2", "c1"):
        source = json.loads((root / f"authoring/grammar/{level}.json").read_text(encoding="utf-8"))
        keys = []
        for record in source["records"]:
            oid = record["outcome_id"]
            if oid not in target or oid in found or target[oid]["level"] != source["level"]:
                raise ValueError(f"Unknown, duplicate or wrong-level outcome: {oid}")
            found.add(oid)
            iid = f"material.{oid}.unit"
            entry = indexed[iid]
            if entry["review_status"] != "draft" or entry["revision"] != 1:
                raise ValueError("Do not overwrite reviewed or revised material")
            tasks = []
            for t in record["tasks"]:
                phase = t["phase"]
                tid = f"task.{oid}.{phase}"
                keys.append({"task_id":tid,"material_id":iid,"revision":1,"scoring_mode":"rubric_reference","reference_answers":[t["reference"]],"criterion":"Оцени соответствие видимому условию и целевой грамматической конструкции. Принимай грамматически и семантически допустимые варианты; не требуй точного совпадения с примером. Если условие не позволяет однозначно судить о навыке, результат ungraded. Не оценивай произношение по тексту." + (" " + t["criterion"] if t.get("criterion") else ""),"outcome_id":oid})
                tasks.append({"id":tid,"phase":phase,"format":task_format(t["prompt"]),"modality":"text","prompt":t["prompt"],"assistance":"allowed_recorded" if phase=="controlled" else "none","evidence_candidate":{"controlled":"controlled_production","contrast":"novel_transfer","transfer":"novel_transfer","application":"novel_transfer","retention":"delayed_recall"}[phase]})
            payload = {"schema_version":1,"id":iid,"revision":1,"kind":"grammar_unit","level":source["level"],"language":"en","instruction_language":"ru","objective_ids":[oid],"prerequisites":[],"title":record["title"],"instructions":"Объясни правило и пример. Уточни понимание при необходимости. Контролируемое задание — с обратной связью; для переноса не показывай правило и ключ. Задание retention выдавай позже, не сразу после обучения.","steps":[{"type":"meaning","text":record["rule"]},*record.get("extra_steps", []),{"type":"example","examples":[record["example"], *record.get("extra_examples", [])]},{"type":"pitfall","text":record["pitfall"]}],"tasks":tasks,"provenance":{"type":"original_draft","source":f"authoring/grammar/{level}.json"},"review_status":"draft","limits":"Первичная письменная практика; не полная проверка всех поднавыков. Рецептивные, устные и дополнительные независимые варианты, проверка преподавателем и калибровка остаются открытыми."}
            emit(entry["path"], payload, entry)
        key_entry = expected_keys[source["level"]]
        emit(key_entry["path"], {"schema_version":1,"level":source["level"],"keys":keys}, key_entry)
    if found != set(target) or set(indexed) != {f"material.{oid}.unit" for oid in found}:
        raise ValueError("Grammar authoring coverage mismatch")
    if changed and check:
        raise ValueError("Generated artifacts differ: " + ", ".join(changed))
    if changed:
        (root / "manifest.json").write_text(dump(manifest), encoding="utf-8")
    print(f"Grammar compiler: {len(found)} outcomes, {len(changed)} changed files")
if __name__ == "__main__":
    build(check="--check" in sys.argv)
