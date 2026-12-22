#!/usr/bin/env python3
"""Изолированная функциональная проверка Svelte без браузера на Mac."""
import argparse
import json
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

from report_paths import ROOT, new_report_path, resolve_report_path


def playwright_version(frontend):
    installed=frontend/"node_modules"/"@playwright"/"test"/"package.json"
    try:
        version=json.loads(installed.read_text(encoding="utf-8"))["version"]
    except (OSError,ValueError,KeyError,TypeError) as exc:
        raise ValueError("Сначала установи зависимости: cd web-svelte && npm install") from exc
    if not isinstance(version,str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",version):
        raise ValueError("Нужна стабильная версия Playwright.")
    lock=frontend/"package-lock.json"
    if lock.is_file():
        try:
            locked=json.loads(lock.read_text(encoding="utf-8"))["packages"]["node_modules/@playwright/test"]["version"]
        except (OSError,ValueError,KeyError,TypeError) as exc:
            raise ValueError("Некорректный package-lock.json. Сверь зависимости Svelte.") from exc
        if locked!=version:
            raise ValueError("Версии Playwright в node_modules и package-lock.json различаются. Выполни npm ci в web-svelte.")
    return version


def compose_command(frontend,name):
    # Different checkouts must not overwrite each other's Compose image.
    project="ai-tutor-e2e-"+hashlib.sha256(str(frontend.parent.resolve()).encode()).hexdigest()[:12]
    return ["docker","compose","--project-name",project,
            "--file",str(frontend.parent/"compose.yaml"),"--progress","plain",
            "run","--rm","--build","--no-deps","-T","--name",name,"svelte-e2e"]


def run_e2e(frontend,artifacts):
    if not shutil.which("docker"):
        raise ValueError("Docker CLI не найден. Запусти Docker Engine (например, Colima) с Docker Compose v2.")
    version=playwright_version(frontend)
    # A missing daemon, Compose plugin or build failure is a failed E2E.
    artifacts=resolve_report_path(artifacts)
    artifacts.mkdir(parents=True,exist_ok=False)
    print(f"Playwright: {version}; Compose artifacts: {artifacts}",flush=True)
    name="ai-tutor-svelte-e2e-"+uuid.uuid4().hex
    # Colima may not have the buildx/Bake plugin; use the normal Compose builder.
    env={**os.environ,"PLAYWRIGHT_VERSION":version,"E2E_ARTIFACTS":str(artifacts),
         "COMPOSE_BAKE":"false","COMPOSE_DISABLE_ENV_FILE":"1"}
    try:
        result=subprocess.run(compose_command(frontend,name),check=False,env=env)
        return result.returncode
    except BaseException:
        # Never stop other services, projects or remove shared build cache.
        try:
            subprocess.run(["docker","rm","-f",name],check=False,env=env,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except OSError:
            pass
        raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts",type=Path,default=None)
    args=parser.parse_args()
    try:
        return run_e2e(ROOT/"web-svelte",args.artifacts or new_report_path("svelte-e2e",""))
    except (OSError,ValueError) as exc:
        print(f"Не удалось выполнить браузерную проверку в Docker Compose: {exc}",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
