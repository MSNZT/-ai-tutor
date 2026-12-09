# Lesson Engine and future SwiftUI boundary

## Current implementation
- SQLite migration v4: `lesson_progress` and immutable `conversations.mode` (`study`, `free`). Existing conversations migrate as study because old data has no mode marker. Back up `data/tutor.db` first.
- `LessonEngine.status()` and `map()` return JSON-serializable course status. For all profiles, new course progress begins at A0 independently of declared proficiency. Course percent is completed blocks / all blocks, not certified CEFR attainment. Completion is manual during this stage, and requires a review note; an actual exercise evaluator is not yet implemented.
- `Tutor` injects only the current block, stage, grammar references and up to five linked Learning Lexicon entries (if built). Free mode uses a separate conversation, no scheduled lesson, and reads existing profile memory. Free turns cannot be sources of general memory facts/learning events, and are not processed by Memory.sync. New free conversation does not carry over earlier free transcripts automatically. Switching back resumes the latest study conversation and course stage.
- Qwen3.5 9B 4-bit is the default LLM. Free start defaults to 8192 input tokens (configurable); study 4096. Switching modes within the same process does not change the loaded context budget. Actual token fitting trims old turns; 128 free vs 32 study history turns is a fetch cap, not guaranteed model context. No new summarization.
- `SessionControls` is synchronous and must be called on a serialized worker. `receive()` in confirm mode stores a draft; `send()` returns the draft for inference, `discard()` drops it. Pausing gates new input. CLI text pause/resume and voice confirmation pause are implemented; stopping a live microphone, interrupting playback and asynchronous event handling are not implemented. No barge-in.
- `PersonalVocabulary.list(state=...,kind=...,level=...)` uses `unassessed`, `in_progress`, `demonstrated`. The latter means latest recognition AND production correct, not permanent mastery. A later error returns an item to in_progress. Durable mastery is deferred to spaced repetition.

## Commands
```sh
ai-tutor profiles create --name English --language en --level A0
ai-tutor course status --profile English
ai-tutor course map --profile English
ai-tutor chat --profile English --text-only --mode study
# /lesson, /advance (intro -> practice -> check), /complete REVIEW_NOTE (manual completion), /mode free, /mode study, /pause, /resume
ai-tutor chat --profile English --text-only --mode free --context-tokens 8192
ai-tutor call --profile English --mode study --input-mode confirm
# Enter = send, r = discard & record again, p = pause at confirmation, q = quit
python scripts/personal_vocabulary.py --profile English list --state in_progress --kind collocation
```

## Future SwiftUI integration (design, not implemented)
One persistent Python inference worker; SwiftUI sends typed commands and receives state snapshots/events through a local IPC transport to be selected later. SwiftUI does not write SQLite concurrently or own MLX. Profile selection is by local unique name; language is fixed per profile. No online account. CLI profile switch is a new invocation with --profile, not live hot switching. A future profile switch must finish/cancel safely, discard or explicitly resolve drafts, select conversation and voice, reset model cache, and never leak profile data. Persist profile preferences later (voice, tempo, correction density, input mode, preferred context budget, target language variety).

Suggested events: session_state (idle/listening/transcribing/awaiting_confirmation/generating/speaking/paused/error), transcript_draft, assistant_text_delta, lesson_status, vocabulary_changed. Commands: start/resume/pause, send/discard draft, select mode/profile, request progress/map/vocabulary. Pause design: stop capture/discard partial recording, preserve completed draft, defer pause during playback to a safe boundary or explicitly pause player once supported. No new model request while paused. Do not promise this behavior before audio/worker integration.

Optional course map uses current/available/locked/completed statuses; no Duolingo-like gamification requirement. Show course completion by level separately from vocabulary knowledge. Personal vocabulary views distinguish words/phrases/sentences, evidence and review status; later add SRS due dates and Anki export.
