# Native personal beta

From the repository on main:

    git pull --ff-only origin main
    bash scripts/course_desktop.sh

The launcher uses ../ai-tutor-voice (or AI_TUTOR_VOICE_ROOT if provided).
If absent, it creates a detached worktree from voice-first/phase-1 and installs
that branch's dependencies. Existing worktrees, V1 data, and models are not
overwritten. It copies VAD and optional HuBERT only when the target is missing.
Cached Whisper/SuperTonic models and microphone access are required. If the
DeepSeek key is not exported, the launcher prompts privately once; choose
Gemma in the window if not using a key. The key stays in process environment.
No terminal input during the actual lesson. Ask a clarification using the board's voice-question button; during an oral task a Russian utterance is treated as a request for clarification and not graded as English. Silence offers retry of the same turn without restarting the dialogue. Assisted responses remain assisted. This routing is a simple Cyrillic heuristic, not validated intent detection.

The separate SwiftUI product AITutorCourseBeta starts the real V2 planner in
a local Python subprocess. No HTTP server. The first beta is A0 phase 01.
Use Start / Continue, allow the microphone, and wait for Listening before
speaking. The system uses half duplex; automatic submission is for confident
recognition only, otherwise edit/confirm or discard in the window. Teaching
and choice tasks still use explicit on-screen controls. Dictation is offered
for free-text grammar/lexis drills as assisted evidence, not writing credit.
The Pause action cooperatively interrupts the current audio operation and
resumes the saved attempt from the start; it does not persist in-progress
dialogue turns. Finish closes the session without deleting its DB.
Provider switching is available at interactive boundaries, not in mid-request.
The app shows current tutor turns, recognized text, task/stimulus, feedback,
errors, and an optional phoneme hint; no automatic acoustic grade.
The journal button opens the folder with the local metadata-only report.
Practice listening is blocked unless reviewed clips are installed under
data/course-beta-audio45/reviewed.json. The two practice clips are separate
from diagnostic recordings. Follow BETA.md to prepare them.

Independent SQLite: data/course-beta-desktop-45.sqlite.
Reports: data/desktop-beta-*.jsonl (private metadata, no audio/text/keys).
No migration from console pilot or V1 is performed. No exam or validated
proficiency is implied. Local device and real provider test required.

## Hands-free beta update

The desktop beta automatically listens after explanations and practice prompts. Say `понятно` or simply wait through the no-speech window to continue; an explanation is not proof of mastery. Ask a question aloud; in oral practice Russian clarifications and explicit English help markers keep the current task. For choice tasks say the answer or its number, for eligible grammar/lexis tasks dictate the answer (assisted evidence). Actual writing remains typed. On silence in a text task the fallback controls appear briefly, then the microphone reopens; the controls are not prerequisites. Automatic mode retries uncertain recognition instead of requiring a confirmation click. Optional manual confirmation is still available. Before starting select 1.5, 2.5 (default) or 4 seconds of end-of-turn silence. The beta recorder uses existing Silero VAD with a separate bounded 60-second capture; a cut-off at the limit is not submitted. During tutor output, processing, and manual confirmation the microphone is not open: half-duplex, not barge-in. Device validation remains required.

Voice selection of a displayed answer is not automatically assisted; clarification and dictation in place of writing are treated separately.

## Next product requirements (planned)
Manual voice send becomes the default, with a remappable keyboard shortcut and separate optional transcript review. A mobile browser client on the same Wi-Fi will use the running Mac as compute host. See [PRODUCT_BACKLOG.md](PRODUCT_BACKLOG.md). These changes are not present in the current beta.

## Guided A0 foundation route
Guided planner rewrite: the native beta no longer uses the old target-rotation lesson loop. New versioned authored A0 foundation route has eight coherent mini-lessons, ordered model/repeat -> retrieval/interaction, explicit instructions and agenda, persisted ordered guided observations. No unintroduced target phrases in recall, no isolated I requirement, no silent advancement on STT failure, no mastery claim. Short utterances use English fallback when auto-language recognition is not English and require actual transcript confirmation; no target substitution. New beta profile personal-guided-v1 starts from the beginning without deleting the old personal-pilot profile. Only first-phase foundation lessons authored; remaining course outcomes and formal practice/diagnostics stay intact, not automatically inserted into guided lessons. Manual send and LAN client remain separate P0/P1 backlog.

Native manual recording: explicit send is default; microphone starts automatically after tutor, capture ID binds submission, no silence-triggered send. 60-second hard limit discards unsent audio. Manual recording does not use VAD onset/minimum duration as gate; soft edge trimming preserves internal pauses and short words. Persisted Space/Enter/Cmd+Enter choices, local key monitor ignores text focus/repeats, send button and optional auto-VAD mode. Short-word transcript review remains separate; Enter confirms actual text. New guided route progress displayed independently of formal course evidence. Model-free tests added; actual microphone, latency and Swift build still need validation. Arbitrary custom shortcut, LAN browser and full course route work remain pending.
