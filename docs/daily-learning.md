# Daily Learning V1

Desktop-only coordination for English profiles, enabled by default when initiative,
orchestrator, authored acquisition, and conversation practice are enabled. Spanish
and the legacy CLI are unchanged. `AI_TUTOR_DAILY=0 bash scripts/desktop.sh` restores
lesson-by-lesson initiative. No SwiftUI changes, no new dependencies.

## Policy

- One plan per profile and local calendar date. At first idle study lifecycle
  boundary, snapshot at most five FSRS cards that are due and have observations.
  The existing FSRS ordering prioritizes older reviewed cards. Unassessed cards
  are not automatically inserted into the daily review phase. Manual review remains
  available. Queue is closed once the course phase begins.
- Existing pending exercise, pause, draft, or active roleplay takes precedence.
  The first review and subsequent reviews open automatically on the existing board.
  Every planned review is attempted at most once that day. Cancelling one review
  defers the remainder of this automatic batch. It does not change the FSRS due
  schedule or create a success observation. A card no longer due or archived is
  also not counted as answered. A wrong or assisted answer does not count as
  independent correct. Manual reviews outside the plan are not counted in it.
- The current course block is the single daily target, not a time limit. Existing
  lesson engine controls mastery and transitions. For A0–A1 authored lessons the
  existing initiative explains the lesson. Outside the authored bank, existing
  course behavior remains in use. No deadline forces a completion.
- After target completion, start one eligible scenario requiring completed blocks
  only. Persist the dialogue ID atomically with its creation. Roleplay stays separate
  from mastery and vocabulary ratings. If no eligible scenario exists, finish
  without inventing a dialogue. Leaving the dialogue ends that part of the plan;
  starting a new study conversation stops the daily dialogue in the old one.
- The daily summary records answered and independent correct review counts; it
  explicitly reports unfulfilled planned cards and stopped/unavailable dialogue.
  The learner can continue manually after the summary. No automatic next lesson on
  the same day. A later day builds a fresh plan from the actual current course block.
- Open, resume, return to study, exercise terminal actions and dialogue completion
  are the coordination boundaries. Ordinary chat is not interrupted by new tasks.
  No background scheduler; a new day is evaluated at the next boundary.

## Persistence and testing

Additive SQLite migration v8 adds `daily_sessions`. Review exercise payloads
contain a `daily_day` marker. Attempt counts are reconstructed from actual exercise
rows, never guessed from text. `daily` in the desktop snapshot exposes phase,
review counts, course completion and roleplay state; current SwiftUI displays
assistant messages and existing exercise cards without a new panel. Start/finish
messages commit with their flags; automatic roleplay introduction has no fictitious
learner turn. Back up `data/tutor.db` while the application is closed.

Tests use the real SQLite and desktop transport with model and FSRS doubles;
verify restart, rollover, bounded review, skip/hint/wrong response, completed-course
eligibility, dialogue completion, free mode, migration, and profile isolation.
Real MLX inference, real FSRS scheduling and native Mac rendering are not tested
in the Linux build. No actual learner retention or proficiency is established.
