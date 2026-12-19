"""Use the active inventory as a shared prefix of two synthetic course revisions."""
import json
import shutil
from string import ascii_lowercase

from lexical_batch import build_stage, plan


def additive_pair(root, old, new, from_version, to_version, changed_outcomes, total):
    shutil.copytree(root, old, ignore=shutil.ignore_patterns("__pycache__", "tests", ".DS_Store"))
    shutil.copytree(old, new)
    phases=json.loads((new/"trajectory.json").read_bytes())["levels"]
    scopes={oid:(level,phase["id"]) for level,rows in phases.items()
            for phase in rows for oid in phase["outcomes"]}
    outcomes=sorted(changed_outcomes)
    packs=[]
    for i in range(total):
        prefix,suffix=divmod(i,len(ascii_lowercase))
        slug=ascii_lowercase[prefix]+ascii_lowercase[suffix]
        word="fixturelex"+slug
        outcome=outcomes[i%len(outcomes)]
        level,phase=scopes[outcome]
        packs.append({"level":level,"phase":phase,"outcome_id":outcome,"slug":slug,
                      "title":"Тестовый набор","scene":"Проверка миграции.",
                      "context":f"Look at the {word}.","question":"What can you see?",
                      "items":[{"expression":word,"pos":"noun","meaning_ru":"тестовый предмет",
                                "example":f"This is a {word}.","cloze":"Here is a ___.",
                                "recall":"I can see the ___."}]})
    batch={"schema_version":1,"id":"migration_fixture","provenance":"original_project_draft",
           "packs":packs}
    planned=plan(new,batch)
    build_stage(new,batch,planned)
    for path,version in ((old,from_version),(new,to_version)):
        manifest=path/"manifest.json"
        data=json.loads(manifest.read_bytes())
        data["version"]=version
        manifest.write_text(json.dumps(data),encoding="utf-8")
    return {item["id"] for pack in planned for item in pack["items"]}
