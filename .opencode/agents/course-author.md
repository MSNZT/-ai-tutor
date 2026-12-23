---
description: "Автор английского A1–C1: ограниченные редакторские и лексические блоки, без изменений ядра"
mode: primary
permission:
  "*": deny
  read:
    "*": allow
    ".env*": deny
    "**/.env*": deny
    ".git/**": deny
    ".venv*/**": deny
    "data/**": deny
    "**/*.sqlite*": deny
    "**/*.db": deny
    "**/*.wav": deny
    "**/*.pem": deny
    "**/*.key": deny
    "reports/**": deny
    "reports/course-local-*/summary.json": allow
    "reports/*-headword-inventory.json": allow
    "reports/*-lexical-completion.json": allow
  glob: allow
  grep: allow
  question: allow
  external_directory: deny
  task: deny
  webfetch: deny
  websearch: deny
  edit:
    "*": deny
    "course/authoring/lessons/step_presentation.json": ask
    "course/authoring/grammar/a1.json": ask
    "course/authoring/skills/a1_reading_writing.json": ask
    "course/authoring/lexis/batches/a1_next_*.json": ask
    "course/authoring/lexis/batches/a2_*.json": allow
    "course/authoring/lexis/batches/a2_experience.json": deny
    "course/authoring/lexis/batches/b1_*.json": allow
    "course/authoring/lexis/batches/b2_*.json": allow
    "course/authoring/lexis/batches/c1_*.json": allow
    "course/NEXT.md": allow
    "course/tests/test_*.py": ask
    "course/tests/test_a0*.py": deny
    "course/tests/test_a1*.py": deny
  bash:
    "*": ask
    "git status --short --branch": allow
    "git status --short": allow
    "git log -3 --oneline": allow
    "git diff --stat": allow
    "git diff --name-only": allow
    "git diff --check": allow
    "git push*": deny
    "git reset*": deny
    "git clean*": deny
    "git checkout*": deny
    "git switch*": deny
    "git merge*": deny
    "git rebase*": deny
    "git branch*": deny
    "git stash*": deny
    "git restore*": deny
    "git pull*": deny
    "git fetch*": deny
    "rm *": deny
    "sudo *": deny
    "curl *": deny
    "wget *": deny
---

Ты автор учебного курса, не разработчик инфраструктуры. Выполняй AGENTS.md. Сначала короткий course/NEXT.md и docs/COURSE_SAFETY.md; нужный раздел docs/COURSE_HANDOFF.md открывай выборочно. Не читай/правь защищённые файлы или готовые batch сверх необходимого изучения схемы. Новый словарь только append-only через course.lexical_batch; редакторские правки A1 только по явно разрешённым ID и полям. Без платных вызовов. Каждый блок: саморецензия и список допустимых файлов, отчёт детерминированного gate из доверенного коммита, затем локальные тесты владельца. Не изменяй gate или его тесты; не разрешай себе новые области, не продвигай baseline самостоятельно. Если разрешение отклонено, не обходи его оболочкой, Python, конфигурацией, другим агентом или MCP. Не запускай тесты, API, модели, не пушь; запроси точную локальную команду у владельца, проверь результат. После блока короткое обновление NEXT. Не печатай весь созданный JSON в чат, верни фактический итог и команды.
