# English A0 pedagogy pilot v1

## Scope and design decision

The English real-model Orchestrator V1 report passed all 11 existing cases and all 109 automatic checks (baseline: 7/11 cases and 100/109 checks). This confirms protocol reliability on this suite, not pedagogical correctness. The model still stated that `be` is used only with adjectives, overstated the restriction of `wanna` to speech, omitted translations on the requested comparison card, and gave mechanical feedback. The mean wall time of the 13 text-message turns increased from 5.45 to 6.80 s. The next step is a small end-to-end teaching pilot, rather than automatically generating the rest of the course or fitting individual failed replies.

The pilot is opt-in and covers only the first two existing English A0 blocks, `en.greetings` and `en.introductions`. There are six learning objectives and 24 authored task variants: two recognition variants and two independent written-production prompts per objective. Spanish and other English blocks keep the old implementation. The course map remains unchanged.

- An explicit course explanation selected by the orchestrator uses the authored material rather than asking the LLM to invent rules. Normal chat, questions about other topics, and visual requests remain generative. A learner may ask a question without advancing the course. The initial explanation is not proof of knowledge; pressing the exercise button directly is allowed as diagnostic practice.
- Practice requires one independently correct recognition task for **each** objective. Check requires independently correct production in two distinct scenarios for **each** objective. There are 18 successful answers on a no-error path through the two blocks; a repeated prompt does not count twice. Multiple choice by itself cannot complete a lesson. After an incorrect, partial, ungraded, hinted or cancelled task, the evidence for that objective in the current phase is reopened and the least recently attempted eligible prompt is selected. Other objectives are unaffected. This is immediate text-based evidence, not proof of long-term retention or CEFR mastery.
- The task bank uses the existing exercise schema and course transaction. Known answers are checked without model inference (case/punctuation tolerant for this pilot); open answers not in the reference examples are still assessed by the existing semantic grader. The grader remains fallible. Exact grading feedback uses the authored objective explanation. Choices are shuffled; no answer keys are sent to the desktop before grading. No new SQLite tables, dependencies, models or SwiftUI changes.
- Evidence is derived from persistent, profile-scoped exercise records with bank version, goal and task IDs. Prior unrelated generated exercises, vocabulary practice, and free talk do not satisfy pilot objectives. Existing completed blocks are not retroactively changed; existing phase is preserved. Use a fresh test profile for an end-to-end trial and keep the experiment enabled until the trial is complete. Manual phase advancement cannot bypass an active pilot in the app; the normal course transitions occur transactionally on answers.
- This bank is project-authored, not independently reviewed by a qualified English teacher. Later expansion must include content review, more diverse contexts, error-specific teaching, delayed retrieval (FSRS), listening and speaking evidence, and separate held-out assessment. The small pilot has finite variants and cannot establish generalization or durable learning.

## Run real-model acceptance on Mac

Apply this patch over `ai-tutor-orchestrator-v1.zip`. Keep the old reports unchanged. Close the app and run:

```sh
uv run --no-sync python scripts/evaluate_tutor.py --suite pedagogy --pedagogy --orchestrator --language en --model qwen35-9b --output reports/qwen-pedagogy-v1.json
```

The separate suite contains a 45-step scripted desktop-bridge scenario, including two authored explanations, 18 successful objective checks, a wrong recognition answer, an assisted answer that does not count, retries, and an unlisted valid English response. Four additional independent semantic-grading cases check valid alternative phrases and wrong responses. Requests use the existing bridge, real temporary SQLite profiles, and exact student-answer strings defined in the suite, not live extraction of reference answers from the engine. Expected grades, task IDs as visible prompts, phase transitions, and model-call budgets are checked. The suite deliberately exercises the real model's routing and semantic grading but does not measure a real human's learning gains. The original 20-case baseline suite remains unchanged and is still the default.

Optional isolated app trial:

```sh
AI_TUTOR_ORCHESTRATOR=1 AI_TUTOR_PEDAGOGY=1 bash scripts/desktop.sh
```

Create a separate English A0 profile; ask to begin the current lesson and click the existing lesson exercise button to practice. Do not mix flags during a pilot profile trial. Other profiles and the normal default launch remain unchanged.

## Verification and next gate

The local Python suite includes tests for full two-unit progression, failure/hint handling, exact and semantic grading paths, profile isolation, restart/pending restoration, old and unscored task isolation, manual bypass protection, and the scripted desktop scenario with a fixture classifier/grader. Real MLX behavior and latency must still be verified on Mac. Existing SQLite resource warnings in the broader suite are not resolved here.

Before expanding the bank, inspect the real report. The next decisions are based on correctness of grading, routing and response language, and on the model's actual teaching accuracy on held-out English questions. Do not use the current 109/109 structural result as a language-quality score. Keep the UI frozen and compare candidate local models on identical cases before considering QLoRA.
