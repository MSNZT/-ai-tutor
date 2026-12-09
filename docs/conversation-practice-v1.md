# Conversation Practice Engine V1

Scope: English A0, text desktop, existing Gemma/orchestrator configuration. No new dependencies or SwiftUI changes. This is scaffolded dialogue practice, not unrestricted roleplay or a CEFR assessment.

## Start and use

After the tutor introduces the first lesson, ask naturally to practice conversation, e.g. «Давай разыграем диалог» or «Хочу потренироваться разговаривать по-английски». The existing structured router authorizes a conversation action only when a scenario is available and no exercise is pending. The tutor picks a situation and gives the first line. Respond in the chat. Asking for an explanation or hint stays in the same step; saying you want to skip or finish is interpreted by the model. A separate question on another topic exits the roleplay and goes through the normal chat pipeline. To return to a lesson, say so naturally. The assistant does not start a second course exercise while a dialogue is active. Switching to Free Talk temporarily leaves the roleplay; returning to Study in the same conversation restores it. A new conversation does not carry over an old roleplay.

Five authored scenarios (15 steps): meeting a friend, morning encounter, new colleague, registration, objects in a classroom. Eligibility uses completed prerequisites plus the current introduced lesson (or practice/check stage). Selection prefers untried scenarios, more recently unlocked material and weak production observations among equally eligible candidates. Actual learner answers need not match a reference; known normalized variants need no inference, novel answers or help requests use one structured model call. Invalid output leaves the step unchanged. Feedback and hints are bounded, with an authored sample after repeated difficulty. Only the explicit skip/leave action or an accepted answer advances/ends the practice. Step results are low-stakes practice observations, not proof of mastery. No lesson completion or FSRS credit is written by a roleplay. Future voice integration will use the same scenario state; this version only supports text.

## Storage and privacy

Additive schema v7: `conversation_practice`, a nullable `turns.practice_session_id`, and protection against using these roleplay turns as student facts or ordinary learning-event sources. Scenario state and associated chat turn are saved together. Ordinary model history and memory extraction exclude roleplay turns; the UI still displays them. Existing profiles, progress, vocabulary and historical turns are retained. The introductory lesson no longer appends a duplicate vocabulary list; course vocabulary still enters the existing personal vocabulary store, and the FSRS queue still works. Existing chat messages are not rewritten. If you want to see the revised welcome in an existing profile, start a new conversation.

## Tests

`PYTHONPATH=src python -m unittest discover -s tests -q`

Tests cover exact and alternative answers, retry/help/skip, invalid model output, topic change, restart, pause, mode/profile boundaries, pending exercises, weak-word selection, course progress isolation, real SQLite migration v6→v7 and nonduplicated vocabulary. Fake model and FSRS scheduler used in unit/integration tests. MLX model output quality and SwiftUI runtime require a Mac smoke test. No pronunciation assessment in this stage.
