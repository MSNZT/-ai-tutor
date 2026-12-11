# Guided lesson planner — replacement architecture

The old lesson algorithm selected cards by counts of introduced outcomes and
a text/oral ratio. That is not a teaching sequence. It is removed; the
desktop beta uses only explicitly authored guided routes. The separate
exercise queue is for deliberate practice-bank access and spaced review,
not for discovering what to teach next.

## Curriculum hierarchy

- Existing versioned course: 371 outcomes, learning material, independent
  practice, reviewed audio and diagnostic/scoring contracts. Preserve IDs.
- Thematic trajectory: 24 phases across A0–C1.
- Guided route registry: explicitly selects a level/phase, ordered lessons
  and step prerequisites. Every lesson references existing outcomes and
  gives an understandable learner-facing goal. Route identity and content
  hash pin the guided record. A missing route is not permission to fall
  back to random tasks.
- Lesson execution: greet/preview, present meaning and model, obtain an
  actual learner reply, resolve clarification, provide feedback, progress
  only from a confirmed usable response, summarize and preview next topic.
- Guided observations never become independent diagnostic, writing or
  acoustic evidence. Course package and existing practice history remain
  separate from client/session UI.

## A0 rules

1. Do not assume knowledge of pronouns, verbs, grammatical terminology,
   instruction vocabulary or English letters. Start with one clear model
   and an instruction in the learner's known language.
2. Model a phrase in a meaningful context before requesting its recall or
   personal variation. The loader rejects an unmodeled accepted phrase.
3. Teach grammar from familiar examples before novel sentence building.
   Require a task to specify what to say/do, what language, and the context.
4. Keep questions inside the current step, distinguish STT uncertainty
   from learner error, allow a different supported response; never use the
   target as a transcript or score pronunciation from text alone.
5. Provide one useful correction rather than repeated unexplained demands.
   Save the pending step on repeated uncertainty or user pause/finish.
6. Reuse an expression in a new situation, not identical rote repetition
   without purpose. Keep guided rehearsal separate from later retrieval
   and genuinely independent transfer.

## Phase progression and conversation

Registry schema 2 requires each non-initial phase to identify the immediately
preceding authored route in its level. No holes or implicit transitions
between CEFR levels. The first-route digest is unchanged; later route hashes
include the prerequisite digest. Runtime checks the profile's contiguous
completed prefix for every prerequisite. On startup the native beta selects
the first incomplete authored A0 phase, using the same profile and DB. An
unwritten phase is not filled by the exercise queue. Completing a guided
route is not independent evidence or level certification.

Schema 2 A0 routes require each dialogue cue, response and authored tutor
reply to be a previously modeled expression. A personal name slot references
a full previously modeled example; name-slot syntax is formative, not name
verification. Replies occur after the learner's confirmed response, so a
question addressed to the tutor receives an answer. Ordinary recall and
contextual responses accept deterministic unambiguous full/contraction
equivalences; modeled repetition and explicit strict-form drills do not.
Cardinal ASR digits 0–100 normalize to words in speech responses only.
There is no fuzzy correction toward the expected response.

Recovery stays on the current step. Replay repeats the current cue without
revealing a new answer. Genuine meaning/grammar questions get a bounded
provider explanation and then the original task; explicit difficulty uses
a complete taught scaffold. Unconfirmed samples cannot count as questions,
answers or progress. Mixed nonanswers have a bounded turn budget. Pending
steps remain resumable. Dialogue replies and the session closing message
are not graded evidence.

## Current implementation and limits

| Guided phase | Lessons | Steps | Mapped outcomes / phase outcomes |
| --- | ---: | ---: | ---: |
| A0 01 foundation | 8 | 62 | 9 / 10 |
| A0 02 personal information | 10 | 79 | 11 / 21 |

A0 phase 02 includes questions about names, be negation and short answers,
country versus current location, professions, numbers 0–10 and a few ages,
and a supported final exchange. Nine authored tutor replies close learner
questions. The mapping is only an inventory of guided exposure, not evidence
that the outcomes are comprehensively taught or independently mastered.
Phase 01 content and hash remain unchanged.

Remaining: letters, full cardinal range 0–100, new listening and spelling
tasks with appropriate audio, form reading and writing, phonetic feedback,
independent pragmatic transfer and retention. A0 phases 03–04 and A1–C1
have no authored guided route yet. The runtime still uses bounded ordered
guided steps; open-ended roleplay, adaptive branching and spaced transfer
need their own explicit contracts before enabling higher levels. Do not
silently use the exercise bank to fill this gap.

The old practice/diagnostic records remain available. Native beta uses the
guided profile, with a separate ordered progress table in the same DB.
No automatic promotion or destructive migration. Manual submission and
short-STT transcript review do not prove acoustic correctness. Actual
Mac microphone, TTS, UI and learner validation remain required.
