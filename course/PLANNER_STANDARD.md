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
include the prerequisite digest. Runtime checks the profile's contiguous scheduled prefix and complete
prerequisite routes. Deferred practice is tracked separately from completion. On startup the native beta selects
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

## Hybrid execution and scalable authoring

The planner owns the curriculum order and progress state. The provider does
not choose the next lesson, invent required topics, write progress, or
award a CEFR level. Use a typed strategy appropriate to the educational
goal:

- Exact models and explicit form drills check deterministic transcript
  equivalence; contextual responses also allow documented grammatical
  alternatives. Compositional cardinal steps derive acceptable phrases
  from the previously modeled components, rather than memorizing 101
  complete utterances.
- Typed board steps: study acknowledgement, written/read choice, listening
  choice, writing and spelling dictation. Board responses do not time out
  into voice responses. Hidden TTS cues are not sent to the visible
  transcript or help provider. Alphabet/number prerequisites are checked.
  TTS listening remains formative until the actual audio is reviewed.
- Conversation steps reference existing course skill-case IDs and rubrics;
  only formative tasks are eligible, never independent transfer or exams.
  A0 uses familiar fixed cues, open learner answers, and authored closing
  replies. Later levels may use the existing bounded role generator with
  dynamic replies; no higher-level route is registered yet. The role and
  rubric judge are distinct calls. Only confirmed learner turns and
  verbatim evidence quotes may support the formative judgement. Task
  fulfilment, not exact phrasing or a role's finish flag, determines
  completion. Failures or uncertainty leave the scenario pending. It
  restarts on resume; intermediate conversation history is not persisted.
  No acoustic/fluency rating or independent evidence is inferred.
- ASR recovery: an automatically accepted but nonmatching transcript is
  offered for actual transcript review before correction. Discarding does
  not count as a learner error. No expected-answer substitution or
  phonetic fuzzy acceptance; meaning-changing minimal pairs must remain
  distinct. Reviewed-transcript HuBERT feedback remains advisory; actual
  microphone/model validation and acoustic scoring are separate work.
  Unreviewed auto transcripts do not generate visible phoneme advice.

Registry schema 3 allows an extension after an unchanged base route.
Recipe schema 4 compiles a finite set of reusable templates (numbers,
alphabet, form reading) from the existing package materials, plus explicit
authored lessons for specialized cases. The extension digest pins both
recipe bytes and expanded output. Base steps keep their original hashes;
extension steps have the new digest. Changes to a used extension require
explicit migration; a future multi-segment append-only history is not yet
implemented. The recipe compiler is independent of LLM, voice and UI.

## Chronology versus exercise inventory

The ordered trajectory allocates all 371 outcomes to 24 thematic phases.
It is the syllabus, not a requirement to exhaust every exercise. Within
a phase, guided routes define the actual teaching order; earlier language
can recur in a later topic. New material must be introduced before
production. Learning a phrase as a whole before explaining its grammar
is intentional for A0, not permission to assume general grammar knowledge.

The practice catalogue, independent diagnostic items, and guided routes
have distinct roles. Bank exercises belong to outcomes/materials but
mapping an entire outcome does not unlock every lexical sense or every
exercise for a beginner. Explicitly link appropriate existing cases and
rubrics, or compile safe templates from already taught content. Do not
use unseen independent assessment tasks in teaching. Choose representative
exercises and additional variants by the learner's needs; retention reviews
are separate from introduction of new topics. Do not promote CEFR from
guided completion or require every bank item merely because it exists.

Run `python3 course/curriculum_audit.py` for a read-only JSON inventory
of every phase: outcome allocation, mapped/unmapped guided outcomes,
guided lessons/steps, unique bank tasks, lexical review tasks and explicit
case links. It also compares atom-level recommended and hard prerequisite
edges to the thematic order. Current draft policy has 243 recommended
outcome edges, 35 reverse-order warnings, and zero declared hard edges.
These are review candidates, not 35 proven pedagogical errors: e.g.
knowing past-tense did is not a mandatory prerequisite for going to.
Do not globally sort the trajectory by IDs or convert all recommendations
into gates. Review and resolve actual dependencies before broad rollout;
a future explicit hard-prerequisite policy needs enforcement and tests.

## Bounded deferred practice

An unresolved practice response can be postponed only with explicit
learner consent, only when another unattempted step remains in the same
lesson. Model and study steps cannot be deferred. The planner records a
separate durable deferred row with route/step identity and the correct
route digest; it does not credit completion. The union of completed and
deferred steps must be a contiguous prefix. Only the first unfinished
lesson may contain unresolved work. Complete the remaining steps of that
lesson, then retry deferred items in original order. Do not defer them
again in the recovery tail, do not unlock a later lesson or phase, and
do not synthesize mastery evidence. A failed tail remains resumable.
Resume/profile deletion and route hash integrity apply to both states.
The desktop displays deferred count separately and offers an explicit
recovery choice after a failed eligible practice step.

This is deliberately a conservative first form of branching, not full
dependency-aware advancement across lessons. Longer-term remediation
and spaced retrieval should use an explicit prerequisite graph and
persisted observations rather than skip required introductions.

## Current implementation and limits

| Guided phase | Lessons | Steps | Mapped outcomes / phase outcomes |
| --- | ---: | ---: | ---: |
| A0 01 foundation | 8 | 62 | 9 / 10 |
| A0 02 personal information | 27 | 178 | 19 / 21 |

A0 phase 02 base: 10 lessons, 79 steps, 11/21 mapped outcomes.
Extension: 17 lessons, 99 steps; 11 lessons / 75 steps generated from
reusable recipes and 6 authored lessons / 24 steps. The number source
contains all 101 cardinals and the alphabet source all 26 letters; guided
examples and compositional practice do not claim independent mastery of
each. Added hidden TTS listening, spelling dictation, reading forms,
writing fictional personal details, passing facts to another person, and
three open-response A0 conversation cases. Both original route files
remain unchanged.

The two unmapped phase-02 outcomes concern phonology (letter names in a
familiar name and sound/spelling correspondence). Phase-01 listening
coverage remains incomplete. Synthetic audio, transcript matches, reading
a teaching card, model-rubric success, and guided progress are not
independent listening, writing, acoustic or CEFR evidence. The 19 mapped
outcomes are an inventory, not a coverage or mastery percentage.

Remaining before broader release: real audio review, reliable pronunciation
feedback with acoustic/phoneme boundaries, model calibration on valid
alternatives and adversarial/wrong answers, cross-lesson prerequisite-aware
branching beyond the bounded deferred queue, delayed retention and independent
transfer. A0 phases 03–04 and A1–C1 lack authored guided routes. Do not
fill missing routes with random cards. For higher levels reuse course
cases, teaching templates, bounded role generation and rubrics, not
exhaustive scripted turns. Confirm real learner usability.

Native beta selects the first incomplete authored A0 phase in the same
profile and DB. The old practice/diagnostic records remain available. No
automatic promotion or destructive migration. Actual Mac microphone, TTS,
Swift build and learner validation remain required.


## Exact lexical exposure alignment (initial C03/P01 work)

The optional `authoring/lessons/alignment.json` sidecar binds explicitly
authored model steps to specific course sense IDs. The validator requires
a scoped lexical sense, exact cue and instruction, and matching expression.
The learner snapshot projects only typed speech/model observations; legacy
completion rows have no inferred exposure. No bank attempt, independent
mastery or acoustic evidence is produced. Multiple-response retrieval,
grammar subskills, all other teaching steps, and safe exercise eligibility
still need explicit contracts. The release-evidence subject includes the
alignment bytes. See SYSTEM_AUDIT and CODEX_HANDOFF for closure criteria.
