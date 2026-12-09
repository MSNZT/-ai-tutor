# Native desktop preview (macOS 13+)

Install this patch over the spaced repetition stage, from the project root.
The existing `.venv`, profiles, database and downloaded models are reused.
The Swift Package has no dependencies, no WebView and no network server.

```bash
bash scripts/desktop.sh
```

The first invocation builds the SwiftUI application using the installed Apple Swift toolchain (Xcode or Command Line Tools). Select an existing profile or create one. One window uses one Python worker. Quit and reopen the app to change profiles. Do not run a second tutoring process for the same profile at the same time.

- Ordinary messages go in the conversation field. Even with an open exercise they are not graded as answers.
- Answer an exercise by clicking an option or using its separate answer field. Hint and skip apply only to the current exercise ID. Pending exercises are restored on launch and when returning to study mode.
- “Задание по уроку” generates an adaptive course exercise. “Практиковать эти слова” on a vocabulary card creates independent practice from that specific card without LLM generation. “Повторить слова” uses the existing FSRS queue.
- Ordinary conversation can also request vocabulary practice. The model now has a dedicated `exercise:words` command; the app validates that a vocabulary card exists. The card button remains deterministic if the model misinterprets a request.
- Study and free conversation retain separate history. Notes may be cleared without cancelling a pending exercise. “Новая беседа” preserves the profile and pending task.

The worker uses a prefixed JSON-lines pipe (stdin/stdout); library logs go to stderr. Only explicit exercise actions with current conversation and exercise IDs can grade or cancel a task. No private answer key is exposed before grading. The existing CLI remains unchanged as a debugging tool.

Preview limitations: text only; no microphone, playback, native audio-call controls, full vocabulary list, course map, profile switching within one session or dedicated controls for matching/reordering yet. UI renders the supported visual card payloads as text and tables. Model intent selection and educational quality still need evaluation. The existing `llguidance` and `fsrs` installations are reused; `AI_TUTOR_GUIDED=1` is the default for this launcher. No schema migration.

Verified on Linux: Python unit/integration suite, JSON transport profile-list smoke test, Swift syntax parse and Swift Package manifest. The actual macOS SwiftUI build and real-model UI behavior need testing on the user's Mac.

### macOS 27 SDK / Command Line Tools

Some standalone Command Line Tools releases do not include the SwiftUIMacros plugin required by the macOS 27 SDK's `@State` macro. The desktop view keeps its editable drafts in the existing `@StateObject` / `ObservableObject` using `@Published` instead, so it does not explicitly use the `@State` macro. No database or backend changes are required.

If another SDK macro issue occurs and the older SDK is installed, an alternative is to launch with `SDKROOT=/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk bash scripts/desktop.sh`. Check the SDK directory exists before using this workaround. A full Xcode toolchain is another alternative.

### Vocabulary practice and beginner task instructions

Clicking “Практиковать эти слова” once starts a session over the distinct unambiguous forms in that card. Each answer or skip advances to the next word. The source card is hidden until the session ends; feedback and progress are displayed separately. “Завершить тренировку” cancels only the current pending task and ends the session. Answers already saved remain in the personal vocabulary. The session queue itself is in-memory; after a restart the existing individual pending exercise is restored, not the whole queue. No course progress is awarded for these exercises. The conversation-triggered single exercise still works as before.

Exercise generation now explicitly includes the current course block level and requests Russian instructions and hints at A0–A2, leaving tested material in the target language. In the desktop client a wholly non-Cyrillic beginner prompt is rejected and retried before persistence; this is a basic guard, not a full language detector. A previously saved exercise is unchanged; skip it if necessary.

The chat view parses inline Markdown with whitespace preservation. Verified on Linux with the Python test suite and Swift syntax parse, not a complete SwiftUI compilation.

### Проверка качества генерируемых заданий с вариантами

Desktop включает `review_generated_choices`: после проверки структуры и языка
условия движок отдельно просит ту же локальную LLM решить задание только по
видимому условию и вариантам, не передавая эталон, критерий и подсказку.
Неоднозначные задания, несовпадение ответа или некорректный результат проверки
приводят к повторной генерации (не более двух попыток). Задание сохраняется
только после проверки; если обе попытки неудачны, учебное состояние не меняется.
Для A0–A2 явно запрещено переводить исходную реплику, на которую нужно ответить;
ссылки вида «на это приветствие» без иностранного текста отклоняются до вызова
проверяющей модели. Это эвристика, а не полноценное доказательство корректности.
Проверка добавляет один структурированный запрос к той же модели на каждое
формально валидное сгенерированное choice-задание. Простая практика слов и FSRS
не используют этот дополнительный запрос. Существующие незавершённые задания
не перепроверяются автоматически — их можно пропустить. Смысловая проверка
реальной Qwen и влияние на задержку требуют тестирования на Mac.
