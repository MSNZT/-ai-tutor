# Generative UI Protocol v1 (experimental)

The local model chooses whether to show a visual aid. It emits ordinary speech with optional `<ui>JSON</ui>` commands. Python validates the allowlisted data and sends events to the renderer. The model never sends executable Swift/HTML, file/network operations, or progress updates. No additional inference model or dependency is required.

## Run the console demo

```sh
uv run --no-sync ai-tutor chat --profile 'English' --mode study --text-only --board
```

Use your actual profile name (`ai-tutor profiles list`). Board output is opt-in. With `--board`, max generated tokens defaults to 768 (previously 384); override with `--max-tokens`. Context size is unchanged. The additional schema and commands consume prompt/output tokens; quality and latency must be measured on the Mac. `/board` prints a snapshot. `/mode free` clears the study board and uses separate history. `/new` clears it too. Existing exercise and lesson commands remain available. On a pending exercise, plain text in board-enabled chat is treated as an answer; use `/cancel-exercise` if you want to ask an unrelated question.

For example, ask: `Объясни to be и покажи таблицу с примерами.` In practice/check, ask: `Дай интерактивное задание с вариантами ответа.` If the current phase is intro, `/advance` enters practice. The model can request a scored exercise in study practice/check, not in free talk. The separate Exercise Engine extraction runs only after the conversational stream closes. It validates/persists the exercise and emits a public event without answer keys. It appends the task prompt to the conversational response and synthesizes it if TTS is enabled. Options are shown, not automatically read aloud. A correct answer/hint/cancel emits another event. The latest result for the current topic is available in the next conversational reference; no additional automatic spoken feedback turn is generated yet.

`ai-tutor call --profile 'English' --board` enables visual commands during voice calls, but automatic scored exercise creation is disabled in this CLI call loop until voice/UI input routing is implemented. No changes to VAD or TTS model.

## Model command format

```text
<ui>{"type":"show_correction","id":"agree1","payload":{"original":"I am agree","corrected":"I agree","explanation":"Agree is already a verb."}}</ui>
Agree — самостоятельный глагол, поэтому am здесь не нужно.
```

Every rendered card has a unique ID (ASCII letter followed by up to 39 letters, digits, `_` or `-`). Model-supplied card IDs are optional. Missing or already occupied IDs are assigned fresh `card_N` identifiers by the board. Explicit invalid IDs remain errors. A duplicate never overwrites an existing card; highlights reference actual rendered IDs, not ambiguous duplicate model IDs. These commands are data, not Markdown, and should appear just before the corresponding explanation. All payload fields are required.

| Type | Payload fields |
|---|---|
| show_text | title, text |
| show_grammar | title, rule, examples[] |
| show_examples | title, examples[] |
| show_vocabulary | title, entries[][] (term, meaning) |
| show_flashcard | front, back |
| show_table | title, headers[], rows[][] |
| show_correction | original, corrected, explanation |
| show_comparison | title, entries[][] (item, explanation) |
| show_timeline | title, past, present, future, example |
| show_pronunciation | text, ipa, note (no assessment of student audio) |
| show_dialogue | title, lines[][] (speaker, speech) |
| highlight | id (existing card) |
| clear_board | empty object |
| request_exercise | kind (one of Exercise Engine's 11 kinds) |

Non-card commands have no outer ID. Flashcard reveal is a future local renderer action, not a scored exercise. Exercise widgets map the existing `kind`, `prompt`, `items`, `options` fields to native components (choice, blank, match, reorder, free text, etc.). No model-generated SwiftUI.

## Renderer contract

`Tutor(..., board_enabled=True, board_sink=callback, board_exercises=True)`; callbacks receive dictionaries synchronously on the Python inference thread. They must be fast, nonblocking and non-reentrant; enqueue to the Swift main actor via a future bridge. Use `Tutor.board_snapshot()` to recover state (in-memory cards plus persistent pending exercise). All mutating Tutor calls should run serially on one worker. Renderer failures do not abort the conversation.

Example event:

```json
{"version":1,"seq":3,"conversation_id":42,"turn_index":2,"type":"show_correction","payload":{"id":"agree1","original":"I am agree","corrected":"I agree","explanation":"Agree is a verb."},"audio_offset_s":0.0}
```

`seq` increases within one Tutor instance; `turn_index` identifies the turn within the conversation, `null` for standalone UI actions. Card events flatten `id` into payload; snapshots contain the original card command envelope. The event audio offset is **relative to generated PCM for the current turn**, not wall time or actual hardware playback time. Speech already buffered before a valid command is flushed to synthesis first. The renderer can show immediately (console demo), or later schedule the event against a playback clock. There is not yet a playback-clock bridge, exact word highlighting, SwiftUI process transport, persistence of visual cards, or asynchronous pause/resume. Audio-less/error events have a null offset. Flushes can introduce unnatural pauses, which should be measured during voice optimization.

UI answer/hint/cancel: `Tutor.submit_board_action(conversation_id, exercise_id, action, value='')`. Choice uses number or exact option text; matching uses `1=B, 2=A`; reorder sends a joined string; other types use text. The core rejects stale exercise/conversation IDs, free mode, paused sessions, actions during active generation, and duplicate submission. `exercise_result` contains grading feedback and reference answers **after** submission. The model cannot mark topics complete through board commands.

## Validation and limitations

The parser handles arbitrary token boundaries, reserved exact `<ui>` delimiters, and quoted JSON strings; incomplete/malformed framed commands are suppressed from speech/history. It caps a command at 4096 characters, cards at 24, and valid commands at six per turn. Invalid card fields, unknown command types and duplicate JSON keys are rejected. Missing and colliding card IDs are resolved by the board before emitting a renderer event. Except for the bounded exercise control-line recovery described below, unframed model text is still ordinary speech: a model ignoring the protocol and emitting bare JSON cannot be reliably distinguished from a student's discussion of JSON. Validation ensures structure, not factual accuracy. Only generated conversational text is saved to normal history; board contents are ephemeral. Scored exercises remain in SQLite. No schema migration.

Test with `uv run --no-sync python -m unittest discover -s tests -v`. Unit tests simulate LLM and audio; real Qwen3.5 compliance, latency, UI rendering and actual audio synchronization remain untested. The visual widgets in the ChatGPT conversation are illustrative, not the native app.

## Debugging on the real model

Use `--board --board-debug` to print the raw generated text after the turn. Board counts and rejection reasons are printed whenever board mode is enabled. Raw output is opt-in and may contain private conversation content; it is not saved separately. Zero events and zero errors can mean the model did not emit a command; zero events with errors means a command was rejected. The prompt now requires a visual when explicitly requested and includes a validated table example. It does not force token-level grammar or retry failed visual requests.

### Table normalization

For `show_table` only, a single overlong inner row containing strings is split into consecutive rows of the header width if the cell count divides exactly and the result fits the existing eight-row/six-column bounds. This recovers a known Qwen formatting mistake without guessing or dropping cells. Ragged multi-row tables, non-string cells and non-divisible counts remain invalid. Canonical rectangular rows are unchanged. Normalized commands go through the same validation and renderer contract; raw debug output remains unchanged. This is structural recovery, not validation of the educational content.

### Question priority

Scheduled lesson content is background rather than an instruction to redirect explicit student questions. Direct query matches fill the grammar retrieval budget first; scheduled cards fill unused slots. A comparison can therefore retrieve two relevant rules even during an unrelated A0 lesson. This changes neither lesson state nor the grading rules. Model compliance still requires real inference testing.

### Exercise command and generation diagnostics

The model may use `<ui>exercise:choice</ui>` (or another supported kind). The parser maps it to the existing request_exercise envelope. Legacy JSON remains accepted; exactly one extra trailing brace on an otherwise valid request_exercise object is recoverable. Other malformed JSON is still rejected. The renderer event and gating rules are unchanged.

Explicit choice generation requests use a compact private schema with `prompt`, `options`, zero-based `correct_index`, `hint`, and `criterion`. The engine converts this to the existing exercise format and validates it; the legacy full schema also remains accepted. Two failed attempts now report specific causes. With `--board-debug`, rejected exercise output is printed as `[EXERCISE RAW - PRIVATE]` (may contain the answer key; do not treat as student-facing content). If extraction fails before returning text, raw is null and the error reports the finish reason where available. No exercise or progress is saved on failed generation.

Exercises are still scoped to the current course block and practice/check phase. The compact command does not yet support arbitrary off-course practice or guaranteed visual responses. No constrained decoding or new dependencies.

### Explicit practice on the visible vocabulary card

In study/chat mode with the board enabled, a narrow explicit Russian request such as
`Дай интерактивное упражнение на эти слова.` uses the most recently displayed
`show_vocabulary` card in the current board. The app creates one multiple-choice
translation task directly, with shuffled options and a private key, without a new
LLM inference. Repeated requests prefer a word not recently tested. Parenthetical
register notes are ignored when excluding duplicate distractor meanings. Cards
without at least two distinct meanings are rejected rather than inventing options.
The translations are taken from the visible card, not independently verified.

These open-book exercises have `practice_only: true` and are stored with
`phase: practice`, including when the current lesson is at intro/check. They do
not contribute evidence toward course completion. The current lesson phase is
not changed. `exercise` and `exercise_result` remain server events, not model
commands. Other model-initiated exercises continue to use `<ui>exercise:choice</ui>`
and the existing LLM-based generator; arbitrary-topic routing and constrained
decoding remain unimplemented. This is intentionally a bounded fast path, not a
general natural-language intent classifier. The board is not persisted across
restarts; redisplay the vocabulary before asking for practice.


### Compact exercise control-line recovery

A complete standalone line exactly equal to `exercise:auto` or `exercise:<supported kind>` is also accepted when the model omits the `<ui>` wrapper. The parser holds only possible control prefixes at line start, including across token chunks, and converts a complete line into the same validated request_exercise command. Ordinary prose, inline mentions, unknown kinds, and fenced backtick code examples remain text. The usual mode, pending-exercise, phase, command-count and duplicate-request gates still apply. The recovered command is not spoken or saved as assistant text; raw debug output is unchanged. This is a bounded recovery rule, not constrained decoding or a guarantee of tool use by the model.

### End-of-stream diagnostics

A complete, schema-valid visual card can be recovered when only its closing `</ui>` tag is missing or partial. Incomplete JSON and unterminated actions are rejected; command text is never spoken. `LLM finish` reports the generation finish reason when MLX provides it (`stop`, `length`, etc.). To inspect raw model output in desktop mode, start `AI_TUTOR_BOARD_DEBUG=1 bash scripts/desktop.sh`. Debug output may contain private conversation text; keep it local unless needed for troubleshooting.
