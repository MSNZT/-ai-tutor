#!/usr/bin/env python3
"""Model-free course tests with explicit selection and per-test timing."""
import argparse
import json
from pathlib import Path
import re
import sys
from time import monotonic
import unittest

LEVELS=("A0","A1","A2","B1","B2","C1")
# Intentionally small deterministic checks; not a substitute for FULL.
FAST_MODULES=frozenset({
    "test_a0_core_lexicon","test_a0_editorial","test_grading",
    "test_guided_option_order","test_guided_reduction_policy",
    "test_guided_review_schedule","test_guided_form_errors","test_short_transcript",
    "test_course_provider","test_provider_context","test_voice_endpoint",
    "test_render_directions","test_ui_vocabulary","test_protocol_shutdown",
    "test_conversation_pacing","test_tutor_metrics",
})
# These exercise authoring infrastructure / historic revision contracts,
# not the runtime of an individual level. FULL retains every one.
AUTHORING_MODULES=frozenset({
    "test_lexical_autogen","test_lexical_batch","test_lexical_candidates",
    "test_lexical_pilot_batch","test_lexical_pilot_replay",
    "test_corpus_authoring","test_corpus_workspace",
    "test_lexical_breadth_audit","test_contextual_breadth_expansion",
    "test_core_everyday_expansion","test_core_gap_batch",
    "test_foundation_lexical_expansion","test_foundational_expansion",
    "test_large_lexical_expansion","test_productive_depth_expansion",
    "test_system_audit","test_validate",
})


def select_modules(test_dir, mode, level=None):
    """Select by module, keeping shared runtime regressions in level runs."""
    modules=sorted(p.stem for p in Path(test_dir).glob("test_*.py"))
    if mode=="full":
        return modules
    if mode=="fast":
        missing=FAST_MODULES.difference(modules)
        if missing:
            raise ValueError("Missing FAST modules: "+", ".join(sorted(missing)))
        return [name for name in modules if name in FAST_MODULES]
    if mode!="level" or level not in LEVELS:
        raise ValueError("Invalid course test selection")
    keep={level.lower(),"a0"}
    selected=[]
    for name in modules:
        match=re.match(r"test_([abc][012])_",name)
        if match and match.group(1).upper() in LEVELS:
            if match.group(1) in keep:
                selected.append(name)
        elif name not in AUTHORING_MODULES and not name.startswith("test_migration_"):
            selected.append(name)
    if not any(n.startswith("test_"+level.lower()+"_") for n in selected):
        raise ValueError("No tests found for "+level)
    return selected


class TimedResult(unittest.TextTestResult):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.timings=[]
        self.started=None

    def startTest(self,test):
        self.started=monotonic()
        super().startTest(test)

    def stopTest(self,test):
        if self.started is not None:
            self.timings.append({"id":test.id(),"seconds":round(monotonic()-self.started,6)})
        super().stopTest(test)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode",choices=("fast","level","full"),default="full")
    parser.add_argument("--level",choices=LEVELS)
    parser.add_argument("--course-root",type=Path,required=True)
    parser.add_argument("--timings",type=Path,required=True)
    args=parser.parse_args(argv)
    if (args.mode=="level")!=(args.level is not None):
        parser.error("--level is required only with --mode level")
    root=args.course_root.resolve()
    test_dir=root/"tests"
    sys.path[:0]=[str(test_dir),str(root)]
    loader=unittest.TestLoader()
    selected=select_modules(test_dir,args.mode,args.level)
    if not selected:
        parser.error("No course tests found")
    if args.mode=="full":
        suite=loader.discover(str(test_dir))
    else:
        suite=loader.loadTestsFromNames(selected)
    count=suite.countTestCases()
    if not count:
        parser.error("Empty course test suite")
    print(f"Selected {count} test cases; mode={args.mode}; level={args.level}; modules={len(selected)}",flush=True)
    started=monotonic()
    result=unittest.TextTestRunner(verbosity=2,resultclass=TimedResult).run(suite)
    rows=sorted(result.timings,key=lambda r:r["seconds"],reverse=True)
    report={"mode":args.mode,"level":args.level,"selected_modules":selected,
            "omitted_modules":sorted(set(select_modules(test_dir,"full"))-set(selected)),
            "selected_cases":count,"tests_run":result.testsRun,
            "failures":len(result.failures),"errors":len(result.errors),
            "skipped":len(result.skipped),"passed":result.wasSuccessful(),
            "seconds":round(monotonic()-started,3),"timings":rows}
    args.timings.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print("Slowest tests:",flush=True)
    for row in rows[:15]:
        print(f'{row["seconds"]:8.3f}s {row["id"]}',flush=True)
    return 0 if result.wasSuccessful() else 1


if __name__=="__main__":
    raise SystemExit(main())
