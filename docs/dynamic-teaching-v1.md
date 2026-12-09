# Dynamic Teaching V1

Install on top of Voice Daily Learning V1. No DB migration, dependency or
model download. Local Gemma remains default; DeepSeek uses the same provider
interface and existing session budget. This is a bounded first adaptation,
not a free-form lesson planner.

## Teaching

- Successful independent attempts follow the existing path without extra LLM calls.
- An incorrect, partial or assisted scored course response can trigger an ungraded
  repair before the next task. Ungraded responses are not treated as proven mistakes.
- First repair uses authored rule or completed-task cue; avoid repeating the entire
  rule when already included in feedback. After at least two consecutive difficulties
  in the same objective and phase, try one model explanation per objective/phase per
  voice session. Limit inspection to the most recent four answered attempts and send
  at most two short problem descriptions. A provider failure or malformed/overlong
  output falls back to authored material, without retry or grade rollback.
- The current exercise has already been graded; model output is advisory plain text
  (board commands ignored), never an instruction to advance the course. The next
  task is selected by existing pedagogy. Repairs are saved as assistant-only events,
  not personal facts or FSRS evidence. The board displays the repair while it is
  spoken, then clears for the next task. Clarification receives the most recent
  repair when the next task is in the same objective/phase. This context is in-memory
  and resets when a voice session restarts; history itself is preserved.
- Review and roleplay policies unchanged. Voice still A0 only. Generated explanation
  quality and naturalness not independently verified. No phonetic scoring.

## Speech rate

Desktop profile opening and sidebar have a slider from 0.8 to 1.3, step 0.05,
reset 1×. Preference is app-wide, not per profile, stored in UserDefaults.
The client sends it with the next voice request. In-flight requests may speak
several utterances, so a change applies after that step, not mid-utterance.
`voice_start`, `open` and subsequent `voice_*` messages accept `speech_rate`.
The backend rejects non-finite/out-of-range/non-numeric values. Default 1.0
bypasses DSP and preserves current audio, which already uses a relaxed TTS style.
Other rates use a CPU WSOLA-style 40 ms overlap-add with bounded 10 ms search,
processing one generated audio chunk at a time; original sample rate preserved.
Very short chunks (<40 ms) bypass transformation. No extra inference model or
additional GPU memory for tempo. There is CPU work and temporary chunk-sized
memory; no guarantee of artifact-free speech. CLI playback is unchanged.
Fast native speech also involves reductions, linking and rhythm; changing playback
speed alone does not reproduce those. Listening curricula still need authentic
examples and separate evaluation.

## Verification

- Full Python discovery: 333 tests passed before the final clarification-context
  addition; final targeted regression: 40 tests passed (7 new tests, 33 existing).
- Synthetic 220 Hz audio: output duration matches requested factor for ordinary
  chunks; peak frequency within 2 Hz at tested speeds. Silence, short buffers,
  default passthrough, invalid rate, playback integration, bridge updates tested.
- Voice bridge: repeated mistakes, one bounded inference, provider failure,
  preserved grades and pending task, follow-up questions tested with doubles.
- Swift syntax parsed, not built or run on macOS. No actual Gemma, DeepSeek,
  VoxCPM2, microphone or FSRS scheduler measurements. Known SQLite warnings remain.
