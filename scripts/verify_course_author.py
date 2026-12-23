#!/usr/bin/env python3
"""Read-only owner-operated scope/reproducibility gate for course authoring.

The checked-out agent must not be trusted to change this file. Run a copy
extracted from the last trusted commit. No learner DB, models, API or tests.
Compilers replay only inside a temporary archive of that trusted commit.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import tempfile

NEXT = "course/NEXT.md"
PRESENTATION = "course/authoring/lessons/step_presentation.json"
GRAMMAR = "course/authoring/grammar/a1.json"
SKILLS = "course/authoring/skills/a1_reading_writing.json"
SCOPES = ("a1-presentation", "a1-editorial-draft", "a1-editorial-applied",
          "lexical-draft", "lexical-applied")
BATCH = re.compile(r"course/authoring/lexis/batches/(a1|a2|b1|b2|c1)_[a-z0-9_]+\.json\Z")


class Rejected(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Rejected(message)


def git(root, *args, **kwargs):
    env = os.environ.copy()
    # Do not let inherited Git environment redirect inspection to another tree.
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
        env.pop(key, None)
    return subprocess.run(
        ["git", "-C", str(root), "--no-pager", "-c", "core.fsmonitor=false",
         "-c", "core.untrackedCache=false", *args],
        check=True, env=env, stderr=subprocess.PIPE,
        **({"stdout": subprocess.PIPE} | kwargs)
    ).stdout


def names(raw):
    return {os.fsdecode(x) for x in raw.split(b"\0") if x}


def revision(root, base):
    require(bool(re.fullmatch(r"[a-fA-F0-9]{7,64}", base)),
            "Укажи доверенный SHA коммита, не HEAD/имя ветки.")
    sha = git(root, "rev-parse", "--verify", base+"^{commit}").decode().strip()
    require(git(root, "rev-parse", "HEAD").decode().strip() == sha,
            "HEAD изменился с доверенной точки. Не проверять новый коммит как доверенный.")
    require(not names(git(root, "diff", "--cached", "--name-only", "-z", "HEAD", "--")),
            "Есть staged-изменения. Проверяй до git add; не изменяй индекс автоматически.")
    flags = git(root, "ls-files", "-v", "-z").split(b"\0")
    require(not any(row and (row[:1].islower() or row[:1] == b"S") for row in flags),
            "Есть assume-unchanged/skip-worktree: Git diff может скрывать изменения.")
    return sha


def paths(root, base):
    return (names(git(root, "diff", "--no-ext-diff", "--no-renames", "--name-only",
                      "-z", base, "--")) |
            names(git(root, "ls-files", "--others", "--exclude-standard", "-z")))


def read_file(root, path):
    f = root / path
    require(f.is_file() and not f.is_symlink() and f.resolve().is_relative_to(root),
            "Отсутствует обычный файл или путь выходит за репозиторий: "+path)
    parent = f.parent
    while parent != root:
        require(not parent.is_symlink(), "Символическая ссылка в пути: "+path)
        parent = parent.parent
    require(stat.S_ISREG(f.stat().st_mode) and not f.stat().st_mode & 0o111,
            "Недопустимый тип/исполняемый файл: "+path)
    return f.read_bytes()


def old_file(root, base, path):
    return git(root, "show", base+":"+path)


def json_obj(raw):
    def pairs(items):
        obj = {}
        for k, v in items:
            require(k not in obj, "Дублирующийся JSON-ключ: "+k)
            obj[k] = v
        return obj
    return json.loads(raw, object_pairs_hook=pairs,
                      parse_constant=lambda value: (_ for _ in ()).throw(
                          Rejected("Недопустимая JSON-константа: "+value)))


def same(a, b):
    # JSON equality distinguishes bool from integer; ignores formatting only.
    return json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(
        b, sort_keys=True, ensure_ascii=False)


def ensure_scope(changed, allowed):
    extra = sorted(changed - allowed)
    require(not extra, "Посторонние изменения: "+", ".join(extra))


def valid_text(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 2000


def presentation(old, new, approved):
    require(set(old) == set(new) == {"schema_version", "steps"}
            and same(old["schema_version"], new["schema_version"]),
            "Изменена схема presentation.")
    a, b = old["steps"], new["steps"]
    require(isinstance(a, dict) and isinstance(b, dict) and set(a) == set(b),
            "Нельзя добавлять/удалять ID шагов.")
    changed = {sid for sid in a if not same(a[sid], b[sid])}
    require(changed and changed == set(approved)
            and all(sid.startswith("a1_") for sid in changed),
            "Набор изменённых A1-шагов не совпадает с явно разрешённым: "
            +", ".join(sorted(changed)))
    for sid in changed:
        before, after = a[sid], b[sid]
        require(isinstance(after, dict) and set(before) <= set(after),
                "Удалено поле presentation: "+sid)
        fields = {k for k in after if k not in before or not same(before[k], after[k])}
        require(fields <= {"instruction", "hint", "retry_explanation"}
                and all(valid_text(after[k]) for k in fields),
                "Изменены скрытый стимул/порядок cue или недопустимое поле: "+sid)
    return sorted(changed)


def editorial(old, new, approved, kind):
    require(set(old) == set(new) and
            same({k:v for k,v in old.items() if k != "records"},
                 {k:v for k,v in new.items() if k != "records"}),
            "Изменена схема исходника.")
    a, b = old["records"], new["records"]
    require(len(a) == len(b), "Нельзя добавлять/удалять записи в редакторском блоке.")
    changed = set()
    for before, after in zip(a, b, strict=True):
        if same(before, after):
            continue
        oid = before["outcome_id"]
        require(oid in approved and oid.startswith("en.a1."),
                "Не разрешена цель: "+oid)
        require(set(before) == set(after), "Изменены поля цели: "+oid)
        fields = {k for k in before if not same(before[k], after[k])}
        allowed = {"rule", "pitfall", "extra_steps"} if kind == GRAMMAR else {"strategy"}
        require(fields <= allowed, "Изменены задания/рубрики/ID: "+oid)
        for k in fields - {"extra_steps"}:
            require(valid_text(after[k]), "Недопустимое объяснение: "+oid)
        if "extra_steps" in fields:
            x, y = before["extra_steps"], after["extra_steps"]
            require(len(x) == len(y), "Изменено число объяснений: "+oid)
            for u, v in zip(x, y, strict=True):
                require(set(u) == set(v) and
                        same({k:z for k,z in u.items() if k != "text"},
                             {k:z for k,z in v.items() if k != "text"})
                        and valid_text(v["text"]),
                        "Изменён контракт объяснения: "+oid)
        changed.add(oid)
    return changed


def snapshot(root, base, temp):
    archive = temp / "course.tar"
    with archive.open("wb") as stream:
        git(root, "archive", "--format=tar", base, "course", stdout=stream)
    with tarfile.open(archive) as tar:
        tar.extractall(temp, filter="data")  # Python 3.12+
    archive.unlink()
    return {str(p.relative_to(temp)): p.read_bytes()
            for p in (temp/"course").rglob("*") if p.is_file()}


def compiler(temp, module, *args):
    env = {k:v for k,v in os.environ.items()
           if not any(w in k.upper() for w in
                      ("API_KEY", "TOKEN", "SECRET", "DEEPSEEK", "PYTHONPATH",
                       "PYTHONHOME", "PYTHONSTARTUP"))}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
    run = subprocess.run([sys.executable, "-m", module, *args], cwd=temp,
                         env=env, capture_output=True, text=True, timeout=600)
    require(run.returncode == 0,
            "Компилятор в доверенной временной копии отказал: "+module+"\n"+
            (run.stderr or run.stdout)[-2000:])
    return run.stdout


def replay(root, base, scope, batch, level, sources):
    """Return exact bytes changed by trusted compilers; no real course writes."""
    with tempfile.TemporaryDirectory(prefix="course-author-verify-") as directory:
        temp = Path(directory)
        before = snapshot(root, base, temp)
        report = {}
        if scope.startswith("lexical"):
            raw = read_file(root, batch)
            obj = json_obj(raw)
            require(isinstance(obj, dict) and isinstance(obj.get("packs"), list)
                    and obj["packs"] and {p.get("level") for p in obj["packs"]} == {level},
                    "Batch не соответствует одному разрешённому уровню.")
            candidate = temp / "new_batch.json"
            candidate.write_bytes(raw)
            output = compiler(temp, "course.lexical_batch", "--batch",
                              str(candidate), "--apply")
            # Trusted compiler may log before printing the final JSON.
            start = output.find("\n{")
            report = json_obj(output if start == -1 else output[start+1:])
            require(report.get("applied") is True
                    and report.get("new_senses", 0) > 0,
                    "Компилятор не применил новый пакет в изоляции.")
            report = {k: report[k] for k in ("new_headwords","new_senses","new_packs")}
        else:
            for path, raw in sources.items():
                (temp/path).write_bytes(raw)
            for path in sources:
                compiler(temp, "course.compile_grammar" if path == GRAMMAR
                         else "course.compile_skills")
        after = {str(p.relative_to(temp)): p.read_bytes()
                 for p in (temp/"course").rglob("*") if p.is_file()}
        require(set(before) <= set(after), "Компилятор удалил исходный файл.")
        expected = {p:raw for p,raw in after.items() if before.get(p) != raw}
        require(expected, "Компилятор не создал ожидаемых изменений.")
        return expected, report


def check_reproduced(root, changed, expected, extra):
    ensure_scope(changed, set(expected) | set(extra))
    require(set(expected) <= changed,
            "Отсутствуют изменения, ожидаемые компилятором: "+
            ", ".join(sorted(set(expected)-changed)))
    for path, raw in expected.items():
        require(read_file(root, path) == raw,
                "Файл отличается от доверенного воспроизведения: "+path)


def verify(root, base, scope, steps=(), outcomes=(), batch=None, level=None):
    root = root.resolve()
    require(Path(git(root, "rev-parse", "--show-toplevel").decode().strip()).resolve()
            == root, "Укажи корень репозитория.")
    base = revision(root, base)
    changed = paths(root, base)
    require(changed - {NEXT}, "Нет содержательного изменения для проверки.")
    # All new/modified paths must be regular files; protected deletions also fail.
    fingerprints = {p:hashlib.sha256(read_file(root,p)).hexdigest() for p in changed}
    result = {"scope":scope, "base":base, "verified_paths":sorted(changed)}
    if scope == "a1-presentation":
        ensure_scope(changed, {PRESENTATION, NEXT})
        require(PRESENTATION in changed and steps, "Укажи явно разрешённые --step ID.")
        result["changed_steps"] = presentation(
            json_obj(old_file(root, base, PRESENTATION)),
            json_obj(read_file(root, PRESENTATION)), steps)
    elif scope.startswith("a1-editorial"):
        require(outcomes, "Укажи явно разрешённые --outcome ID.")
        sources = {p:read_file(root,p) for p in (GRAMMAR,SKILLS) if p in changed}
        require(sources, "Нет изменённого редакторского исходника.")
        found = set()
        for path, raw in sources.items():
            found |= editorial(json_obj(old_file(root,base,path)),json_obj(raw),outcomes,path)
        require(found == set(outcomes), "Изменённые цели не совпадают с разрешённым списком.")
        if scope.endswith("draft"):
            ensure_scope(changed,set(sources)|{NEXT})
        else:
            # Early reject unrelated files before doing expensive replay.
            ensure_scope(changed, set(sources)|{NEXT,"course/manifest.json"}|
                         {p for p in changed if p.startswith(("course/content/a1/grammar/",
                                                               "course/content/a1/reading/",
                                                               "course/content/a1/writing/"))})
        expected, report = replay(root,base,scope,None,None,sources)
        if scope.endswith("applied"):
            check_reproduced(root,changed,expected,{NEXT})
        result["changed_outcomes"] = sorted(found)
        result["expected_compiler_paths"] = sorted(expected)
    else:
        require(batch and BATCH.fullmatch(batch) and level
                and BATCH.fullmatch(batch)[1].upper()==level,
                "Укажи новый --batch и совпадающий --level A1–C1.")
        require(batch in changed, "Новый batch отсутствует в diff.")
        require(not git(root,"ls-tree",base,"--",batch).strip(),
                "Нельзя редактировать или повторно применять существующий batch.")
        if scope=="lexical-draft":
            ensure_scope(changed,{batch,NEXT})
        else:
            l=level.lower()
            early={batch,NEXT,"course/manifest.json",
                   f"course/authoring/lexis/{l}.json",
                   f"course/authoring/lexis/review_{l}.json",
                   f"course/authoring/lessons/{l}_lexical_supplement.json",
                   f"course/content/lexical_review_{l}.json",
                   f"course/scoring/lexical_review_{l}.json",
                   f"course/scoring/lexis/{l}.json"}
            ensure_scope(changed,early|{p for p in changed if p.startswith(f"course/content/{l}/lexis/")})
        expected, report = replay(root,base,scope,batch,level,{})
        if scope=="lexical-applied":
            check_reproduced(root,changed,expected,{batch,NEXT})
        result.update(report)
        result["expected_compiler_paths"] = sorted(expected)
    # Detect a checkout or concurrent write during verification.
    require(revision(root,base)==base and paths(root,base)==changed
            and all(hashlib.sha256(read_file(root,p)).hexdigest()==digest
                    for p,digest in fingerprints.items()),
            "Рабочее состояние изменилось в процессе проверки.")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--base", required=True, help="Last owner-trusted commit SHA")
    parser.add_argument("--scope", required=True, choices=SCOPES)
    parser.add_argument("--step", action="append", default=[])
    parser.add_argument("--outcome", action="append", default=[])
    parser.add_argument("--batch")
    parser.add_argument("--level", choices=("A1","A2","B1","B2","C1"))
    args = parser.parse_args()
    try:
        result = verify(args.root,args.base,args.scope,args.step,args.outcome,
                        args.batch,args.level)
    except (Rejected, OSError, ValueError, TypeError, KeyError, tarfile.TarError, subprocess.SubprocessError) as exc:
        print(json.dumps({"scope_check":"REJECTED","reason":str(exc)},
                         ensure_ascii=False,indent=2))
        return 2
    print(json.dumps({"scope_check":"PASS", "release_ready":False,
                      "tests_run":False, **result}, ensure_ascii=False,indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
