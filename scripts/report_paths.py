"""Единая политика локальных отчётов; исходники и курс не засоряются."""
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports"


def new_report_path(prefix, suffix):
    return REPORTS / f"{prefix}-{datetime.now():%Y%m%d-%H%M%S-%f}{suffix}"


def resolve_report_path(path):
    """Разрешаем reports/ и явно заданный внешний путь, но не исходники."""
    target = Path(path).expanduser().resolve()
    if target.is_relative_to(ROOT) and not target.is_relative_to(REPORTS):
        raise ValueError("Внутри проекта отчёты разрешены только в reports/")
    return target
