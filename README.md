# AI Tutor V2

Локальный русскоязычный репетитор английского и испанского для Apple Silicon.
Gemma 4 12B Q4 (основная локальная LLM), Whisper Turbo, Silero VAD, VoxCPM2 4-bit (Daniel, 7 шагов). По умолчанию никаких внешних API; DeepSeek — отдельный явно включаемый режим. Один процесс инференса, отдельный поток вывода аудио. Микрофон не слушает во время ответа.

## Установка поверх V1

1. Завершите все старые процессы AI Tutor. Распакуйте этот архив в отдельную папку, не в старый проект.
2. Из каталога V2 выполните `python3 scripts/install_v2.py ~/projects/ai-tutor`. Скрипт переносит старые исходники в соседний резервный каталог, копирует имеющуюся SQLite БД средствами SQLite, WAV-голоса и ONNX VAD, не трогает `.git`, `.venv`, Hugging Face cache. При конфликте целевых каталогов останавливается. Не удаляйте резервную копию до проверки.
3. `cd ~/projects/ai-tutor && uv sync --locked`. Сохранены версии пакетов из V1; MLX, NumPy, SciPy и Hugging Face Hub теперь прямые зависимости. Установка зависимостей может использовать интернет, обычный чат — нет.
4. `uv run --locked python -m unittest discover -s tests -v` и `uv run --locked ai-tutor profiles list`.

Для новой установки нужны скачанные модели в HF cache, `resources/voices/daniel.wav` и `resources/models/silero_vad.onnx`. Они не включены в исходный архив. Данные в `data/tutor.db`; `AI_TUTOR_HOME` позволяет явно указать корень ресурсов.

## Запуск

```sh
uv run --locked ai-tutor chat --profile test-en
uv run --locked ai-tutor chat --profile test-es --language es
uv run --locked ai-tutor chat --profile test-en --text-only
uv run --locked ai-tutor chat --profile test-en --model gemma-e4b
uv run --locked ai-tutor call --profile test-en
uv run --locked ai-tutor profiles list
uv run --locked ai-tutor voices
```

`--new` создаёт новый диалог, не удаляя старые. `--level A1` меняет сохранённый уровень. `--voice daniel` меняет сохранённый голос. `/sync` извлекает память; `/progress`, `/memory`, `/info`, `/new`, `/voices`, `/voice NAME`, `/exit` доступны в чате. При старте память синхронизируется; `--skip-sync` отключает это. Параметр `--no-play` всё равно синтезирует речь, `--text-only` вообще не загружает TTS. `--save-wav debug_voice` сохраняет реплики, `--debug-blocks debug_blocks` сохраняет точные пары текста/аудио. `--no-compile`, `--no-reference-cache`, `--no-warmup` позволяют отключать оптимизации для диагностики. `--steps 10` — более дорогая конфигурация синтеза. Речь пока не анализируется по фонемам.

## Воспроизводимый бенчмарк

```sh
uv run --locked ai-tutor benchmark --language en --model gemma-optiq --text-only
uv run --locked ai-tutor benchmark --language en --model gemma-e4b --text-only
```

Затем при необходимости повторить без `--text-only`: синтез выполняется, но аудио не воспроизводится. Добавление `--audio-input` проверяет синтетическую речь ученика через STT, но не заменяет тест на реальном голосе. Используются одинаковые входы, seed, настройки и временная SQLite база. Сохраняются ответы и измерения в JSON, критерии для ручной оценки; автоматическая оценка качества не имитируется. Для испанского `--language es`. Сценарии V1 сохранены в `benchmarks/` как данные, старые реализации инференса не включены.

## Очистка старых весов

`uv run --locked python scripts/cleanup_models.py` — просмотр, `--apply` — удаление только явно перечисленных неиспользуемых моделей из HF cache. Не удаляет Gemma 12B OptiQ, Gemma E4B OptiQ, VoxCPM2 4-bit и Whisper Turbo. Кеш HF общий для проектов; проверьте, не нужны ли эти модели где-то ещё. Пока не определён победитель E4B/12B, сохраняйте обе. Удаление весов экономит место на диске, не RAM: незагруженные модели не занимают активную память.

## Архитектура

- `cli.py` — одна точка входа и сборка зависимостей.
- `config.py` — модели, пути, лимиты.
- `inference/` — обёртки LLM, STT, TTS. LLM использует один кеш, переиспользует только точно совпавший префикс; при несовпадении пересоздаёт. Из-за временного RAG возможен повторный prefill. Ограничение входа — 4096 токенов, отдельно до 384 выходных.
- `audio/` — запись, VAD, PCM, разбиение текста, ограниченная очередь воспроизведения.
- `memory/` — SQLite, добавочная миграция, единое извлечение фактов и событий с двумя существующими курсорами. Старые источники помечаются unknown; новые speech не считаются доказательством ошибок ученика.
- `tutor/` — единый сервис диалога, промпт, небольшой RAG из JSON. История только из SQLite; завершённый текст сохраняется до завершения воспроизведения. При аудиоошибке история сохраняется, статус failed. Прерванное воспроизведение может остаться pending.

## Ограничения

В текущем MLX Audio VoxCPM2 синтезирует законченные блоки; настоящий PCM-streaming пока не реализован. LLM и TTS последовательно используют один вычислительный поток. Проверка окончаний через Whisper удалена из критического пути: возможны пропуски и лишние слова. Внутренние оптимизации `_encode_wav`/DiT из V1 изолированы в TTS и отключаемы; их работоспособность и скорость требуют проверки на Mac. Нет оценки произношения, широкого учебного плана, GUI и интерактивной доски. Для испанского пока только базовые правила. Нейросети и микрофон нельзя проверить в Linux-среде сборки. Тесты ниже проверяют логику без загрузки моделей.

### English A0 vocabulary and tutor initiative

The desktop tutor now starts the current lesson without a user message and introduces the next lesson after course completion. `AI_TUTOR_INITIATIVE=0 bash scripts/desktop.sh` disables proactive messages. The authored A0 vocabulary bank feeds the existing personal vocabulary and spaced review system. See [design and migration notes](docs/vocabulary-initiative.md).

### Daily study plan

The desktop English study flow now starts with up to five previously assessed due
FSRS cards, continues with the current course block, and starts an eligible roleplay
after completion. `AI_TUTOR_DAILY=0 bash scripts/desktop.sh` disables the daily plan
without disabling lesson initiative. See [policy and migration](docs/daily-learning.md).

### English A1 authored text course

The authored objective-based course now covers all 40 text-capable A1 blocks, in addition to the 15 A0 blocks. See [A1 course coverage and limits](docs/a1-text-course.md). All English levels A0–C1 now have authored text banks; audio remains deferred.

### English A2 authored text course

40 text-capable A2 blocks, 83 objectives, 332 prepared tasks, 72 targeted vocabulary entries and seven new dialogues. Audio blocks remain deferred without claiming completion. See [A2 course coverage and limits](docs/a2-text-course.md).

### English B1 authored text course

44 text-capable B1 blocks, 64 objectives, 256 prepared tasks, 40 targeted lexical entries and six new dialogue scenarios. The daily opening skips the empty review announcement and starts with the lesson. See [B1 course coverage and limits](docs/b1-text-course.md).

### English B2 authored text course

47 text-capable B2 blocks, 70 objectives, 280 prepared tasks, 46 targeted lexical entries and seven dialogue scenarios. The three B2 audio blocks remain deferred. See [B2 course coverage and limits](docs/b2-text-course.md).

### English C1 authored text course

47 text-capable C1 blocks, 70 objectives, 280 prepared tasks, 46 targeted lexical entries and seven dialogue scenarios. All 233 text-capable blocks across A0–C1 are now covered; 15 audio blocks remain deferred and are not evidence of mastery. See [C1 course coverage and limits](docs/c1-text-course.md).

### Optional DeepSeek LLM provider

Local Gemma remains the default. `AI_TUTOR_PROVIDER=deepseek bash scripts/desktop.sh` selects the optional remote text model without loading Gemma. Same local profile, course, SQLite, FSRS and speech stack. See [provider guide, privacy, budget and verification](docs/llm-provider.md).

### Voice dialogue controller V1

In the A0 voice lesson, disabling transcript confirmation enables automatic
intent routing: answer, question, repetition, assistance, resume or stop.
Ambiguous turns keep an editable draft. The local fast path avoids unnecessary
LLM routing calls; other turns use the selected provider and a bounded context.
See [voice dialogue behavior and limitations](docs/voice-dialogue-v1.md).

### Voice daily learning V1

The desktop's **Голосовое занятие** option now follows the existing persisted
A0 daily plan: scheduled vocabulary recall, one authored course block, eligible
conversation practice and spoken summary. **Отдельный урок** preserves the
previous single-block voice mode. No new DB schema or dependencies. See
[voice daily session behavior and limits](docs/voice-daily-v1.md).

### Dynamic teaching and speech rate V1

A0 voice lessons now offer an ungraded repair after an unsuccessful or assisted
course attempt. On repeated difficulties in the same objective and phase,
one bounded optional LLM explanation can replace the authored cue. No new
assessment rule or model-controlled lesson navigation. The latest repair is
available for follow-up questions during the active session.

The desktop speech-rate slider (0.8–1.3×, default 1×) persists in macOS
UserDefaults. It affects playback of generated voice chunks after the current
request, including Russian and English, without changing TTS weights or sample
rate. CPU overlap-add processing approximates pitch preservation; 1× bypasses
DSP. It does not simulate native connected-speech phenomena. See
[dynamic teaching V1](docs/dynamic-teaching-v1.md) for scope and checks.

### Pronunciation Engine V1 (experimental)

Optional offline phoneme analysis for five prepared A0 imitation prompts.
Install weights explicitly with `.venv/bin/python scripts/download_pronunciation.py`.
Without weights the existing transcript-based voice lesson remains available.
Phoneme matches and narrowly scoped possible substitutions provide ungraded
feedback; no accent or pronunciation percentage is claimed. The additional
ONNX model uses CPU and is released after imitation. See
[installation, behavior and verification limits](docs/pronunciation-v1.md).

### Contextual lexical learning

Daily study can introduce a small number of new expressions from completed themes, then check recognition and contextual production in later sessions. See [Lexical learning](docs/lexical-learning.md) for scheduling, limits and validation.

### Large Lexicon V1

The existing EFLLex/Dictionary databases can now supply one additional contextual item at the end of a completed A1–C1 daily plan (within the existing two-item budget). Generated material is dictionary-grounded, self-audited, structurally validated and cached locally. A0 remains authored. Migration v10 adds the shared disposable material cache and per-profile daily attempt guard. See [Large Lexicon](docs/large-lexicon.md) for limitations, sources and checks.

## English course V2 — development and release criteria

The independent course specification, baseline audit, package contract and current work queue live in [course/README.md](course/README.md). V2 is a draft and is not connected to the active V1 tutor. Read this directory before changing learning content or claiming CEFR readiness. The standalone validation command is `python3 course/validate.py`; `--release` is expected to fail until the course has real release evidence.
