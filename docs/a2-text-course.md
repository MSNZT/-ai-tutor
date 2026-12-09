# English A2: authored text course V1

Additive update to the A1 text course. It retains all previous A0/A1 block, goal, task and dialogue IDs, bank version, model defaults and database schema. Install over the latest A1 update while the desktop is closed. No dependencies or SwiftUI changes.

## Coverage and behavior

The existing curriculum contains 42 A2 blocks, of which 40 can be taught in text (22 grammar and 18 communication, reading, writing and review blocks). The bank contains 83 objectives and 332 task variants: 166 multiple-choice and 166 open responses. The shortest no-error route requires 249 correct answers: 83 recognition and 166 production responses. Each goal has explicit task wording, reference answers and a hint. Exercises include tense contrasts, obligations and suggestions, conditional sentences, travel and services, problems and requests, interpreting written instructions and composing short booking emails. The text assessment cannot certify actual listening or speaking ability.

72 distinct A2 lexical (expression, translation) pairs are taught in the communication/literacy lessons, with 144 explicit task-to-vocabulary mappings. The existing acquisition and FSRS machinery is reused; prior vocabulary identity is preserved. Recognition and production remain distinct, and showing a word does not establish mastery. Seven additional bounded dialogues cover hotel booking, airport problems, restaurant orders, returns, neighbors, technical support and changing plans. They are eligible according to the existing completed/introduction policy and integrated into the daily plan. Dialogue answers are not written as personal facts or certified as long-term mastery.

The `AUTHORED_LEVELS` constant now includes A2; dialogue loading iterates the authored levels instead of hard-coding A1. `en.a2.t16` (connected speech/weak forms) and `en.a2.t17` (telephone listening) are deferred rather than completed. All seven A0–A2 audio blocks remain outstanding for a fresh A0 profile. A profile placed at A2 skips A0/A1 for navigation only, not as evidence of knowledge. The course can advance to B1, which remains the existing topic map and generated practice, not an authored bank.

Edit `scripts/build_a2_bank.py` to maintain the authored material and run `python scripts/build_a2_bank.py` to regenerate the two A2 lesson/vocabulary JSON resources; no model/network is needed. The dialogue bank is separately maintained JSON.

## Verification

`PYTHONPATH=src python -m unittest discover -s tests -q` — 261 tests pass in Linux. New integration tests validate exact resource coverage, prompts and multiple-choice keys; walk all 40 blocks and submit 249 reference answers through the desktop bridge and SQLite; verify vocabulary persistence, restart, placement and B1 transition; run an A2 hotel dialogue through the daily plan; and exercise an alternative open email answer via a simulated semantic grader, ensuring hinted answers do not satisfy independent evidence. Existing A0/A1 test expectations were extended only for the two newly deferred audio blocks.

These are software tests with reference answers and model/FSRS doubles. Real Gemma responses for the new open tasks, actual long-term learning outcomes, audio, extended authentic reading/writing assessments and independent teacher review remain unverified. Existing SQLite ResourceWarnings and deliberate invalid memory sync fixture messages persist. The 72-entry glossary is an initial targeted bank, not a complete A2 vocabulary inventory. No new benchmark is required for installation.
