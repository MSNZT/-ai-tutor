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

## Current implementation and limits

A0 phase 01 foundation route: 8 short lessons, 62 ordered steps; model,
recall, contextual response and personal name slot. The loader checks
route identity, mapped outcomes and known-response prerequisites.
This is a guided foundation, NOT completion of all 10 phase outcomes:
formal reviewed listening, broader vocabulary, grammar contrasts,
independent writing/reading and acoustic assessment need curated routes
and appropriate evidence. A0 phases 02–04 and A1–C1 are not yet authored
as guided routes. Do not silently use the exercise bank to fill this gap.
Before extending a route, author and validate its vocabulary and model
prerequisites, meaningful interactions, clarification and remedial paths,
spaced transfer, and explicit capability requirements. For later levels
support adaptive lesson branches with a bounded known-language envelope,
not fixed repetition-only dialogues. Confirm real learner usability before
declaring any level finished.

The old practice/diagnostic records remain available. Native beta uses a
new guided profile, with a separate ordered progress table in the same DB.
No automatic promotion or destructive migration. Manual submission and
short-STT transcript review do not prove acoustic correctness.
