# Core refactor — placement and context boundaries

Baseline: suite v1, Qwen3.5-9B-4bit, seed 42. The supplied Mac report has 14/20 passing scenarios, 155/170 automatic checks, 7/7 expected grades. Six failures of `no_board_errors`, six of `requested_component`, two of `practice_not_course`, one of `selected_course_start_level`. Semantic review remains separate; e.g. `Yo me gusta el rock` and unsupported personal memory about a phone. Do not treat successful JSON or unit tests as pedagogical correctness.

## Decisions and contracts

- Selected profile level is a course placement floor, not verified mastery. `LessonEngine.current()` can bypass prerequisites below the floor, without creating completion records. Actual completion/history remain intact. Course map exposes `placement_skipped`; existing percentage counts verified completion over all 248 blocks, not placement. Study effective level follows the active block; Free Talk uses selected profile level. No migration. If an exercise from an earlier level is pending after a placement change, cancel it explicitly; it must not be graded as the new block.
- `build_context` separates ordinary chat from explicit course scope. Chat uses query-driven retrieval and a course navigation pointer, not scheduled grammar, examples, exercise grades or adaptive instructions. Free Talk contains no course pointer. Course scope includes the active block, lesson references and adaptive/lexical evidence. Pending exercises cannot be graded by chat and prevent explicit course scope. The Python JSON transport accepts optional `scope: "course"` for `action: "chat"`; existing SwiftUI still sends ordinary chat and existing course exercise button remains unchanged. This is a foundation, not a natural-language intent classifier. The upcoming orchestrator will select the scope from the learner's meaning; no new phrase-matching rule is introduced.
- Historical student statements are evidence, not instructions. An explicit context instruction tells the model not to invent unprovided personal facts. It is not a deterministic guarantee against fabricated memories.
- Existing board/stream protocol, exercise generation, memory, FSRS, UI and model runtime are not redesigned in this change. In particular structured exercise generation does not solve mixed prose/board JSON failures. The benchmark remains unchanged, so regressions and gains are comparable. The actual dialogue prompts and memory behavior still need real-model evaluation.

## Verify

`uv run --no-sync python -m unittest discover -s tests -v`

`uv run --no-sync python scripts/evaluate_tutor.py --model qwen35-9b --output reports/qwen-context-v1.json`

Use a new report filename if it already exists. The evaluator uses temporary profiles/DB, never the main user DB. Keep `qwen-baseline.json` as the immutable reference. Run the same suite/seed and environment for meaningful comparison. A new suite, especially held-out cases not seen in prompt examples, is necessary before claiming generalization. `learning_lexicon.db` reported 552960 bytes; that is file size, not a verified number of lexical entries.

## Next architectural milestone

Plan typed turn routing independent of the renderer; separate ordinary answer generation from constrained tool arguments; bind tool actions to actual selected context (course, conversation topic, explicit board card). Preserve explicit exercise confirmation and transaction ownership. Test wrong-topic requests, missing components, open exercise and invalid model output across both languages, then evaluate on the same baseline and held-out examples. No automatic course progress from inferred user intent.
