#!/usr/bin/env python3
"""Изолированная функциональная проверка Svelte без браузера на Mac."""
import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

from report_paths import ROOT, new_report_path, resolve_report_path


def playwright_version(frontend):
    installed=frontend/"node_modules"/"@playwright"/"test"/"package.json"
    try:
        version=json.loads(installed.read_text(encoding="utf-8"))["version"]
    except (OSError,ValueError,KeyError,TypeError) as exc:
        raise ValueError("Сначала установи зависимости: cd web-svelte && npm install") from exc
    if not isinstance(version,str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",version):
        raise ValueError("Нужна стабильная версия Playwright с соответствующим Docker-образом.")
    lock=frontend/"package-lock.json"
    if lock.is_file():
        try:
            locked=json.loads(lock.read_text(encoding="utf-8"))["packages"]["node_modules/@playwright/test"]["version"]
        except (OSError,ValueError,KeyError,TypeError) as exc:
            raise ValueError("Некорректный package-lock.json. Сверь зависимости Svelte.") from exc
        if locked!=version:
            raise ValueError("Версии Playwright в node_modules и package-lock.json различаются. Выполни npm ci в web-svelte.")
    return version


def build_command(frontend,version,iid):
    return ["docker","build","--file",str(frontend/"Dockerfile.e2e"),
            "--build-arg",f"PLAYWRIGHT_VERSION={version}",
            "--tag",f"ai-tutor-svelte-e2e:{version}",
            "--iidfile",str(iid),str(frontend)]


def run_command(image,artifacts,name):
    return ["docker","run","--rm","--init","--network","none","--shm-size","1g",
            "--name",name,"--mount",f"type=bind,source={artifacts},target=/reports",image]


def run_e2e(frontend,artifacts):
    if not shutil.which("docker"):
        raise ValueError("Docker CLI не найден. Установи и запусти Docker Desktop или совместимый Docker Engine.")
    version=playwright_version(frontend)
    # A missing daemon or image/build failure is a real failed E2E, not a skip.
    artifacts=resolve_report_path(artifacts)
    if "," in str(artifacts):
        raise ValueError("Путь к отчёту Docker не должен содержать запятую.")
    artifacts.mkdir(parents=True,exist_ok=False)
    print(f"Playwright: {version}; Docker artifacts: {artifacts}",flush=True)
    name="ai-tutor-svelte-e2e-"+uuid.uuid4().hex
    with tempfile.TemporaryDirectory(prefix="ai-tutor-e2e-image-") as directory:
        iid=Path(directory)/"image-id"
        result=subprocess.run(build_command(frontend,version,iid),check=False)
        if result.returncode:
            return result.returncode
        image=iid.read_text(encoding="utf-8").strip()
        if not re.fullmatch(r"sha256:[a-f0-9]{64}",image):
            raise ValueError("Docker не вернул идентификатор собранного образа.")
        try:
            result=subprocess.run(run_command(image,artifacts,name),check=False)
            return result.returncode
        except BaseException:
            # Remove only this invocation's container on a normal interrupt.
            # The image's bounded CMD also covers an uncatchable outer kill.
            subprocess.run(["docker","rm","-f",name],check=False,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            raise


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts",type=Path,default=None)
    args=parser.parse_args()
    try:
        return run_e2e(ROOT/"web-svelte",args.artifacts or new_report_path("svelte-e2e",""))
    except (OSError,ValueError) as exc:
        print(f"Не удалось выполнить браузерную проверку в Docker: {exc}",file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())
