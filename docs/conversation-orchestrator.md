# Conversation Orchestrator — experiment v1

## Product priority and decision

English is the primary learning product, Spanish remains compatible but is not the focus of the next quality iterations. Do not equate automatic checks with actual language acquisition. Freeze SwiftUI and avoid introducing new features until the existing core can support reliable English learning.

This update is cumulative with core-context-v1. Use the existing quality-baseline installation, apply the archive, and keep the original Qwen baseline JSON unchanged. The new path is intentionally opt-in until real-model comparison. No database or dependency changes.

## Separation of responsibilities

1. `plan_turn` is an advisory classification request with a constrained enum (`chat`, `course_explain`, `course_exercise`, `vocabulary_practice`, visual card types). It receives the latest request, recent history, actual vocabulary card and course navigation, not private answer keys. It chooses from capabilities available in the current mode/state. Unknown/malformed/unauthorized results degrade to chat, with a recorded diagnostic. Natural-language intent is still a model decision, not a hard correctness guarantee.
2. `build_context` selects ordinary or course context from the plan. The scheduled lesson is not injected into unrelated chat. Explicit course explanations get course materials and adaptive evidence.
3. For an ordinary or visual reply, the conversational LLM streams normal prose. It no longer receives the large mixed board protocol. Unexpected framed or bare exercise commands in prose are suppressed and cannot execute. Existing parser remains only a defensive boundary in this path. Course action and vocabulary practice use the existing application executors without an additional conversational generation.
4. A visual card is generated separately from the answer, under the schema of the already selected card type. The existing board decoder checks field names, limits and rectangularity before emitting a compatible event. It can fail without erasing the spoken/text answer. Model-generated content may still be factually incorrect, and the card may not perfectly match the explanation. One visual card per turn in this experiment, no arbitrary tool generation or multi-action plan.
5. Course exercises retain existing desktop confirmation and state checks. No grade or lesson completion is inferred from free text. Vocabulary practice binds to the most recent visible vocabulary card only; it is unscored for the course. The planner uses recent dialogue to assess relevance, which still needs evaluation. Pending exercises and Free Talk exclude course actions from the permitted enum. Explicit course buttons and existing answer events are unchanged.

The new pipeline has additional LLM work: one small planner call per turn; one private card-generation call for visual requests. It uses the same resident model, not an additional neural network. Private generation uses the existing guided extraction path; ordinary dialogue uses the canonical KV cache unchanged. `routing_s`, `card_generation_s`, `first_text_s` and total wall time expose overhead; `llm_active_s` remains the conversational streaming time only. Direct vocabulary practice still uses no LLM to build the actual test, but the new planner uses inference.

The separate card arrives after the explanation; simultaneous timed voice/visual streaming is not claimed for this experiment. Existing deterministic card-practice button and lesson controls remain available. No improvements in naturalness or pedagogy are presumed solely from separation.

## Verification

Run the same English subset of the existing suite, seed 42, after installing the cumulative patch:

```
uv run --no-sync python scripts/evaluate_tutor.py --language en --orchestrator --model qwen35-9b --output reports/qwen-orchestrator-v1-en.json
```

Original English subset: 7/11 scenarios, 100/109 automatic checks, 4/4 expected grades. Comparison must use the same case IDs/seed and report semantic review separately. Gate: no wrong-context course actions or accidental grades; valid requested visual components and contextual vocabulary practice; no regression in English grammar correctness, naturalness, feedback, memory, or level appropriateness. Measure wall time and TTFT before declaring the extra model calls acceptable. After baseline regressions pass, add held-out English lesson sequences with teach → recall → production → delayed review, check varied tasks and semantic accuracy; do not train on the acceptance set. These are acceptance criteria, not measured outcomes.

Optional isolated app trial after benchmark: `AI_TUTOR_ORCHESTRATOR=1 bash scripts/desktop.sh`. Existing launcher enables `AI_TUTOR_GUIDED=1`. The default path remains previous behavior. No new flag is required for normal old app usage. CLI opt-in also requires `AI_TUTOR_GUIDED=1`. The actual MLX/LLGuidance inference for these new schemas must be tested on Apple Silicon; unit tests use fake model outputs. In particular evaluate planner misclassification and speed before enabling by default.
