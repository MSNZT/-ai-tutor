# Voice daily learning V1

Install over voice-dialogue-v1. Select the voice session option on opening an
English A0 profile, or use «Голосовое занятие» in study mode. To keep the old
single-block behavior, use «Отдельный урок». The bridge selects the new flow
with `daily_voice: true` on `open` (with `voice: true`) or `voice_start`.

## Flow and authority

- The existing SQLite daily plan owns its date, bounded review queue (up to
  five previously assessed due cards), course target, attached roleplay and
  summary. No reviews are announced when the queue is empty. A pre-existing
  pending daily review or course task takes priority over a new task.
- Voice recall uses the existing translation exercise and FSRS grading. The
  student can ask questions or request hints. «Пропустим повторение» or the
  defer button cancels the current recall and defers the remaining queue,
  without marking the recalls correct or changing their due dates.
- The current A0 voice lesson keeps its existing explanation, optional
  imitation sample, practice and independent-check flow. At course completion
  control returns to the daily plan, rather than automatically opening the
  next course block. If an eligible completed-material dialogue exists, it
  starts automatically. Otherwise the daily summary states that none exists.
- The dialogue uses the same stored scenario and reply engine as text. Exact
  answers and Russian control phrases bypass the LLM; a novel response uses
  the roleplay classifier once. A question explicitly routed as a question
  cannot advance a step; requesting help marks it assisted. Voice exchanges
  keep their source (speech or edited text) and practice-session isolation.
  The existing roleplay engine records practice, not mastery or FSRS evidence.
- At the end, the persisted daily summary is spoken and voice stops. A second
  daily session is not generated on the same day. Additional single-block
  lessons remain possible. Stopping voice leaves pending tasks and attached
  dialogue state intact. At a calendar change, a graded task is saved before
  stopping; a previously attached unfinished dialogue can be resumed on its
  original plan, which is completed without creating a second plan for that day.
- The selected LLM provider is unchanged. No extra model loads; no full-history
  prompt or extra roleplay classifier. All new state uses existing tables.

## Validation and known limits

327 Python tests passed in four disjoint groups (49 voice/daily/dialogue, 37
course/acquisition, 162 core and other regression tests, 79 remaining tests).
Eleven new tests cover full flow, empty review queue, skip, clarification,
restart, text/voice handoff, midnight, semantic dialogue, and provider error.
Swift frontend syntax parse passed. Actual macOS SwiftUI build, real audio,
MLX, live DeepSeek and actual FSRS behavior have not been tested in this
Linux environment. Existing SQLite resource warnings remain. Model-based
interpretation can still be wrong; a voice transcript is not phonetic evidence.

The pilot is A0 course only. The first two lessons have authored echo samples;
others use existing A0 voice explanation/task logic. Roleplays are bounded
scenarios, not fully dynamic conversation. The audio-only curriculum blocks
remain deferred. Long silence requires manual restart of listening. There is
no new pronunciation grading or voice memory/latency benchmark. Voice playback
of persisted daily/roleplay messages is not tracked separately in their audio
status fields; a playback error stops voice but does not roll back a committed
answer or summary. A skipped or finished daily plan does not imply mastery.
