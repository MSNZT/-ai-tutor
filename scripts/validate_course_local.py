#!/usr/bin/env python3
"""Local, model-free equivalent of the course CI. No Actions or learner DB.

Run with an installed Python environment containing fsrs==6.3.0.
Reports are placed in a new directory; all test databases are temporary.
A failed check does not hide the results of other independent checks.
"""
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
from time import monotonic
from report_paths import REPORTS, resolve_report_path

ROOT=Path(__file__).resolve().parents[1]
PY=sys.executable


class Validation:
    def __init__(self,report,mode="full",level=None,timeout_seconds=1800):
        self.report=report
        self.mode=mode
        self.level=level
        self.timeout_seconds=timeout_seconds
        self.results=[]
        self.environment={**os.environ,"HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1",
                          "PYTHONDONTWRITEBYTECODE":"1"}
        # Offline checks do not need a cloud credential.
        self.environment.pop("DEEPSEEK_API_KEY",None)

    def add(self,name,status,**fields):
        row={"name":name,"status":status,**fields}
        self.results.append(row)
        print(f"[{status.upper()}] {name}",flush=True)
        return status=="passed"

    def run(self,name,command,*,cwd=ROOT,extra_env=None,expected_failure=False,expected_marker=None):
        log=self.report/(name+".log")
        start=monotonic()
        print(f"[RUN] {name}",flush=True)
        try:
            with log.open("w",encoding="utf-8") as output:
                process=subprocess.Popen([str(x) for x in command],cwd=cwd,
                    env={**self.environment,**(extra_env or {}),"PYTHONUNBUFFERED":"1"},
                    stdout=output,stderr=subprocess.STDOUT,
                    start_new_session=(os.name=="posix"))
                try:
                    while True:
                        remaining=self.timeout_seconds-(monotonic()-start)
                        if remaining<=0:
                            self.stop_process(process)
                            return self.add(name,"failed",reason="stage_timeout",
                                seconds=round(monotonic()-start,3),log=log.name)
                        try:
                            code=process.wait(timeout=min(10,remaining))
                            break
                        except subprocess.TimeoutExpired:
                            last=self.log_tail(log)
                            print(f"[ACTIVE] {name} {monotonic()-start:.0f}s | {last}",flush=True)
                except BaseException:
                    self.stop_process(process)
                    raise
            # A signal or a missing executable is never a successful negative gate.
            if expected_failure:
                output=log.read_text(encoding="utf-8",errors="replace")
                passed=(code==1 and "Traceback (most recent call last)" not in output
                        and (expected_marker is None or expected_marker in output))
            else:
                passed=code==0
            return self.add(name,"passed" if passed else "failed",
                exit_code=code,expected_failure=expected_failure,
                seconds=round(monotonic()-start,3),log=log.name)
        except OSError as exc:
            with log.open("a",encoding="utf-8") as output:
                output.write(str(exc)+"\n")
            return self.add(name,"failed",seconds=round(monotonic()-start,3),log=log.name)

    @staticmethod
    def log_tail(log):
        with log.open("rb") as stream:
            stream.seek(max(0,log.stat().st_size-8192))
            lines=stream.read().decode("utf-8",errors="replace").splitlines()
        return next((line[-240:] for line in reversed(lines) if line.strip()),"no output yet")

    @staticmethod
    def stop_process(process):
        if process.poll() is not None:
            return
        try:
            if os.name=="posix":
                os.killpg(process.pid,signal.SIGKILL)
            else:
                process.kill()
        except ProcessLookupError:
            pass
        process.wait()

    def excluded(self,name,reason="Outside selected validation mode"):
        self.add(name,"not_applicable",reason=reason)

    def python(self,name,*args,**kwargs):
        return self.run(name,[PY,*args],**kwargs)

    def svelte_e2e(self,backend="docker"):
        if backend=="docker":
            passed=self.python("svelte_e2e",ROOT/"scripts/svelte_e2e_docker.py",
                               "--artifacts",self.report/"svelte-e2e-artifacts")
        elif backend=="local":
            passed=self.run("svelte_e2e",["npm","run","test:e2e"],cwd=ROOT/"web-svelte")
        else:
            raise ValueError("Unknown Svelte E2E backend")
        self.results[-1]["backend"]=backend
        return passed

    def swift_check(self,include=False):
        if include:
            return self.run("swift_beta",["swift","build","--package-path","desktop","--product","AITutorCourseBeta","-c","release"])
        self.add("swift_beta","not_applicable",reason="Mobile web is the required product client")

    def summary(self):
        failed=[r["name"] for r in self.results if r["status"]=="failed"]
        skipped=[r["name"] for r in self.results if r["status"]=="skipped"]
        report={"schema_version":1,"scope":"model_free_local_validation_not_proficiency",
                "python":sys.version.split()[0],"passed":not failed and not skipped,
                "mode":self.mode,"level":self.level,
                "full_validation_passed":self.mode=="full" and not failed and not skipped,
                "failed":failed,"skipped":skipped,"not_applicable":[r["name"] for r in self.results if r["status"]=="not_applicable"],
                "product_client":"mobile_web","checks":self.results,
                "live_models_tested":False,"microphone_tested":False}
        try:
            report["commit"]=subprocess.check_output(
                ["git","rev-parse","HEAD"],cwd=ROOT,text=True,stderr=subprocess.DEVNULL).strip()
            report["dirty_worktree"]=bool(subprocess.check_output(
                ["git","status","--porcelain"],cwd=ROOT,text=True,stderr=subprocess.DEVNULL).strip())
        except (OSError,subprocess.CalledProcessError):
            report["commit"]=None
        (self.report/"summary.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        print("Reports:",self.report,flush=True)
        if self.mode!="full":
            print("Selected scope only; FULL validation has not been run.",flush=True)
        return 1 if failed else 2 if skipped else 0


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir",type=Path,help="Каталог нового отчёта (по умолчанию reports/)")
    scope=parser.add_mutually_exclusive_group()
    scope.add_argument("--fast",action="store_true",help="Small offline regression set")
    scope.add_argument("--level",choices=("A0","A1","A2","B1","B2","C1"),
                       help="Selected level plus A0 and shared runtime regressions")
    scope.add_argument("--full",action="store_true",help="Complete offline validation (default)")
    parser.add_argument("--e2e-backend",choices=("docker","local"),default="docker",
                        help="Браузерный E2E полного прогона: Docker (по умолчанию) или установленные локально браузеры")
    parser.add_argument("--timeout-seconds",type=float,default=1800,
                        help="Maximum duration of each stage, including the test suite")
    swift=parser.add_mutually_exclusive_group()
    swift.add_argument("--include-swift",action="store_true",help="Also build the historical native client (optional)")
    swift.add_argument("--skip-swift",action="store_true",help="Compatibility alias; Swift is not required by default")
    args=parser.parse_args()
    if not 0<args.timeout_seconds<float("inf"):
        parser.error("--timeout-seconds must be positive and finite")
    mode="fast" if args.fast else "level" if args.level else "full"
    try:
        parent=resolve_report_path(args.report_dir or REPORTS)
    except ValueError as exc:
        parser.error(str(exc))
    parent.mkdir(parents=True,exist_ok=True)
    report=Path(tempfile.mkdtemp(prefix="course-local-",dir=parent))
    v=Validation(report,mode,args.level,args.timeout_seconds)
    print(f"Validation mode: {mode}; level: {args.level}; reports: {report}",flush=True)
    try:
        version=importlib.metadata.version("fsrs")
    except importlib.metadata.PackageNotFoundError:
        version=None
    v.add("fsrs_dependency","passed" if version=="6.3.0" else "failed",installed=version,required="6.3.0")
    with tempfile.TemporaryDirectory(prefix="course-validation-") as directory:
        work=Path(directory)
        isolated=work/"standalone-course"
        shutil.copytree(ROOT/"course",isolated,ignore=shutil.ignore_patterns("__pycache__",".DS_Store"))
        v.environment["PYTHONPYCACHEPREFIX"]=str(work/"pycache")
        v.python("entrypoint_compile","-m","py_compile",
                 *["scripts/"+p for p in ("run_course_pilot.py","course_provider.py","course_voice_io.py",
                 "evaluate_course_grading.py","course_desktop_bridge.py","course_recorder.py","tts_audition.py",
                 "course_lan.py","course_remote_audio.py","course_ui.py")])
        v.python("tts_voice_inventory","scripts/tts_audition.py","--list")
        # The bridge is shared with LAN; do not remove its tests with Swift.
        v.python("desktop_help","scripts/course_desktop_bridge.py","--help")
        v.python("lan_help","scripts/course_lan.py","--help")
        if mode=="full" or args.include_swift:
            v.run("desktop_shell",["bash","-n","scripts/course_desktop.sh"])
        else:
            v.excluded("desktop_shell","Historical native launcher")
        v.run("lan_shell",["bash","-n","scripts/course_lan.sh"])
        # Единственный web-клиент: проверяем актуальный Svelte, не удалённый JS UI.
        v.run("svelte_check",["npm","run","check"],cwd=ROOT/"web-svelte")
        v.run("svelte_unit",["npm","test"],cwd=ROOT/"web-svelte")
        v.run("svelte_build",["npm","run","build"],cwd=ROOT/"web-svelte")
        if mode=="full":
            v.svelte_e2e(args.e2e_backend)
        else:
            v.excluded("svelte_e2e")
        v.python("runtime_tests","-m","unittest","discover","-s","scripts/tests","-v")
        # These deliberately adversarial probes are not part of test_*
        # discovery. Run against the checkout because they import the LAN
        # adapter as well as the standalone course. All learner DBs are temporary.
        if mode!="fast":
            v.python("a0_negative_runtime","course/tests/beta_breaker_runtime.py")
        else:
            v.excluded("a0_negative_runtime")
        db=work/"unused-pilot.sqlite"
        audio=work/"unused-audio"
        v.python("pilot_preflight","scripts/run_course_pilot.py","--db",db,"--provider","deepseek","--preflight")
        v.python("phase_preflight","scripts/run_course_pilot.py","--db",db,"--provider","deepseek","--phase","a0.phase.01","--preflight")
        v.python("audio_inventory","scripts/render_course_audio.py","--output",audio,"--practice-phase","a0.phase.01","--list")
        # These preflights must not create learner data or actual audio.
        v.add("preflight_no_writes","passed" if not db.exists() and not audio.exists() else "failed")
        try:
            pilot=json.loads((report/"pilot_preflight.log").read_text(encoding="utf-8"))
            phase=json.loads((report/"phase_preflight.log").read_text(encoding="utf-8"))
            valid=(pilot["level"]=="A0" and len(pilot["phases"])==4 and not pilot["production_ready"]
                   and len(phase["phases"])==1 and phase["practice_audio"] and not phase["live_devices_tested"])
        except (OSError,ValueError,TypeError,KeyError):
            valid=False
        v.add("preflight_contract","passed" if valid else "failed")
        for compiler in ("grammar","lexis","skills","audio","assessment","checkpoints"):
            v.python("compile_"+compiler,"compile_"+compiler+".py","--check",cwd=isolated)
        valid=v.python("validate_course","validate.py",cwd=isolated)
        test_args=["--mode",mode,"--course-root",isolated,
                   "--timings",report/"course-test-timings.json"]
        if args.level:
            test_args.extend(["--level",args.level])
        v.python("course_unit_tests",ROOT/"scripts/course_test_runner.py",*test_args,cwd=isolated)
        if mode=="full":
            v.python("integrated_audit","system_audit.py",cwd=isolated)
        else:
            v.excluded("integrated_audit")
        v.python("coverage","reader.py","--allow-draft","coverage",cwd=isolated)
        try:
            coverage=json.loads((report/"coverage.log").read_text(encoding="utf-8"))
            coverage_ok=len(coverage["levels"])==6
        except (OSError,ValueError,TypeError,KeyError):
            coverage_ok=False
        v.add("coverage_contract","passed" if coverage_ok else "failed")
        if mode!="full":
            v.excluded("release_gate")
            v.excluded("integrated_release_gate")
        elif valid:
            released=json.loads((isolated/"manifest.json").read_text(encoding="utf-8"))["status"]=="released"
            v.python("release_gate","validate.py","--release",cwd=isolated,expected_failure=not released,
                     expected_marker="manifest not released" if not released else None)
            v.python("integrated_release_gate","system_audit.py","--require-ready","--summary",
                     cwd=isolated,expected_failure=not released,
                     expected_marker='"release_ready": false' if not released else None)
        else:
            v.add("release_gate","skipped",reason="Draft validation failed")
            v.add("integrated_release_gate","skipped",reason="Draft validation failed")
        if mode!="fast":
            v.python("guided_tutor_routing","guided_tutor_benchmark.py","--output",report/"guided-tutor-routing.json",cwd=isolated)
            v.python("a0_desktop_e2e","tests/a0_desktop_e2e.py",cwd=isolated,
                     extra_env={"A0_E2E_REPORT":str(report/"a0-e2e.json")})
            v.python("a0_diagnostic_e2e","tests/a0_diagnostic_e2e.py",cwd=isolated,
                     extra_env={"A0_DIAGNOSTIC_E2E_REPORT":str(report/"a0-diagnostic-e2e.json")})
        else:
            for name in ("guided_tutor_routing","a0_desktop_e2e","a0_diagnostic_e2e"):
                v.excluded(name)
        v.swift_check(include=args.include_swift)
    return v.summary()


if __name__=="__main__":
    raise SystemExit(main())
