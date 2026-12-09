# Quality baseline and architecture decisions (v1)

## Why this stage exists

The tutor has functioning Python subsystems, but passing unit tests is not equivalent to good tutoring. Real inference logs already demonstrate malformed commands, unnecessary lesson exercises, repeated content, incorrect evaluation and inappropriate language choice. Do not count those issues as solved merely because a parser accepts another malformed string.

This change freezes the current application behavior. It adds evaluation files only: no modifications to SwiftUI, Python production modules, database schema, models or dependencies.

## Findings from source inspection (course-offer-fix baseline)

| Area | Concrete observation | Proposed boundary / acceptance test |
|---|---|---|
| Profile and course level | `LessonEngine.current()` calls `curriculum.next_block` with the completed set but no initial level. `Tutor.refresh_prompt()` overwrites the profile level with the current block level in Study. A fresh B1 profile can start at A0. | Distinguish declared/assessed starting level from the current learning objective. A B1 profile must not be silently treated as A0. Preserve prerequisites without claiming untested mastery. |
| Orchestration | `Tutor.respond()` handles memory, course context, retrieval, model stream, board parsing, exercise requests, persistence and audio. `DesktopSession` adds its own interaction state. | Define explicit interaction states and action contracts shared by text/voice/desktop. Ordinary chat, exercise answers, practice and course assessment must remain distinct. |
| Context | Course references, adaptive status and course lexical candidates are attached to every Study message. Instructions say to ignore the course when irrelevant, but the model must resolve competing context. | Resolve conversational intent and retrieve material for that intent. Course state is metadata, not an instruction to redirect. Test cross-topic questions. |
| Tools | Chat still combines natural text with inline `<ui>` data; constrained decoding covers separate extraction calls only. Parser handles a number of malformed variants. | Treat tool calls as validated data, not spoken text. Evaluate action correctness as well as schema validity. Keep streaming latency and existing KV cache measurable. |
| Exercise quality | `ExerciseEngine` validates shape; desktop checks presence of Cyrillic and reviews generated choice using the same model with a separate prompt. This is not an independent oracle. | Objective items from trusted material/templates where possible; varied pedagogically meaningful tasks; clear instructions; explicit rubric; no penalty for ambiguous items. Benchmark free grading separately. |
| Free talk memory | `recall()` is lexical and injects previous student statements, not teacher responses. | Measure factual recall, no invented details and profile/mode isolation. Semantic memory comes later if evaluation justifies it. |
| Testing | Existing `benchmarks/eval_cases.py`, `eval_holdout.py`, and CLI benchmark cover earlier model-level scenarios; unit tests exercise many invariants with mock models. | Keep these. Add end-to-end text regression cases using the desktop Python action protocol and actual local model. Never use a mocked pass as evidence of real model quality. |

## Run once

Apply this archive over the `course-offer-fix` baseline. Close the running desktop app first, so it is not holding a second model in memory. In project root:

```bash
uv run --no-sync python scripts/evaluate_tutor.py --model qwen35-9b --output reports/qwen-baseline.json
```

Run an already installed alternative only if desired (in a separate invocation, not concurrently):

```bash
uv run --no-sync python scripts/evaluate_tutor.py --model gemma-optiq --output reports/gemma-baseline.json
```

The evaluator forces HF and Transformers offline, enables existing guided generation, uses desktop's 768 generated-token limit and existing 4096 context budget, loads one model, and reuses the actual `DesktopSession` action handlers and `Tutor` with a temporary SQLite database per scenario. It does not open `data/tutor.db`. Dictionary and learning lexicon are used read-only if present; metadata records whether they were present. Existing dependencies `fsrs` and `llguidance` are required. No package is downloaded by the evaluator. `--list` lists scenario IDs; repeat `--case ID` for selected regression tests. An existing output file is not overwritten. Report is written atomically after each case, so an interrupted run remains inspectable (`complete: false`). Exit 1 means at least one automated check failed; it is a useful result, not necessarily a failure of the runner.

## What the report means

13 dialogue scenarios (20 learner messages, plus explicit exercise/new actions) and 7 semantic grading cases. Cases cover English and Spanish, A0, B1 and B2, Study and Free Talk, mixed speech, teaching, register, memory, UI actions, pending state, grading. The suite includes earlier observed failures and some deliberately varied cases; it is a regression/development set, not a held-out test of general proficiency.

Each dialogue step reports the input, visible reply, board events, pending exercise, timings, model context/token reuse and raw model/extraction traces. Grade cases call the production grading prompt and schema directly, not the database submission/retry path. The report contains fixed synthetic learner data, not personal chats.

Automatic checks measure request completion, nonempty reply, terminal state, protocol leakage, required components, unrelated course offers, relevant practice type, pending exercise preservation, Free Talk state isolation, selected course start level and expected grading labels. A Cyrillic presence test is just a minimal localization signal, not proof of good instructions. A successfully emitted card is not proof of correct content. Automatic checks are not a language proficiency score.

For semantic review, read the rubric next to each reply/card. Score each criterion `pass`, `fail`, or `uncertain` (uncertain is not pass). For comparative evaluation, review the same cases across models, preferably without model names, and preserve the original outputs. Keep conversational naturalness, correctness, level fit and action reliability as separate measures. Do not average away serious errors. Use the same code, suite, resources and seeds. Compare warm-turn TTFT, wall time including extraction, and peak MLX bytes; report these separately from quality. Fixed seeds improve comparability but do not guarantee bit-identical GPU outputs. For model selection use additional unseen cases and multiple seeds; one run is a baseline only.

## Order of the next engineering work

1. Establish baseline and classify failures by subsystem, not by screenshot.
2. Define stable conversation/action contracts, level semantics and context selection. Refactor one boundary at a time; require all deterministic invariants to pass before shipping.
3. Evaluate exercise content and grading independently of chat. Build verified exercise templates/content for objective beginner tasks, with contextual model tasks for open-ended practice. Prevent ambiguous assessment from changing progress.
4. Compare model and prompt candidates on identical scenarios and a held-out set. Consider QLoRA only for a demonstrated persistent model-level limitation that survives architecture/prompt improvements. No fine-tuning on the validation examples.
5. Re-run the regression suite after meaningful changes. Finish vocabulary progression/repetition and Anki, then integrate and optimize voice. Leave SwiftUI visual work frozen until the core is stable.

Release criteria (proposed, not achieved): zero invariant failures; no wrong grade on the fixed regression items; no serious semantic errors in beginner instructions/feedback; no forced course redirection; usable natural dialogue in both languages; no material latency/memory regression against the chosen baseline. Set numerical latency budget from real Mac measurements rather than inventing it. Use git commits/tags to track tested revisions; avoid overlapping hotfix archives. Existing user's database stays intact.

## Limits

This version adds measurement, not a new conversation implementation. It intentionally reports existing failures. It does not run STT/TTS, test actual native SwiftUI rendering, verify all curriculum levels, or certify FSRS/CEFR competence. In a Linux environment, only the evaluator's unit/integration behavior with test fixtures can be verified; real MLX inference requires the Mac.
