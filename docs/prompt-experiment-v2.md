# English tutor: compact-v2 experiment

Keep Qwen3.5 9B as the provisional main runtime: measured lower latency and memory use; Gemma 12B remains a candidate, not an always-loaded second model. Neither model is certified as a reliable teacher. The two completed comparison runs share the same source fingerprint and seed. Their automatic scores are not semantic quality scores.

This change is opt-in. `v1` is unchanged at runtime, `compact-v2` applies only to English. It replaces three prompts as a package: conversational response, action routing, semantic grading. It removes the literal space example (which appeared almost verbatim in evaluation), prioritizes the latest question and explicit language preferences, and asks the grader to assess each required action before deciding correct/partial/incorrect. It does not change model weights, course content, SQLite, SwiftUI, or the execution contracts. It does not guarantee factual correctness or intent recognition.

Run the frozen English comparison cases using:

```sh
uv run --no-sync python scripts/evaluate_tutor.py --suite model-comparison --language en --orchestrator --pedagogy --prompt-profile compact-v2 --model qwen35-9b --output reports/qwen-compact-v2.json
```

The report records `prompt_profile`. A new automatic check catches unintended course context on `no_offer` steps, including silent replacement of an answer by an authored lesson. Old reports lack this check; recompute it from their turn metrics or compare only common checks. Source fingerprints differ because code changed. Cases, model, seed and inference settings should be held fixed; this is a paired regression experiment, not an independent holdout. To enable experimentally in the app use `AI_TUTOR_PROMPT_PROFILE=compact-v2 AI_TUTOR_ORCHESTRATOR=1 AI_TUTOR_PEDAGOGY=1 bash scripts/desktop.sh`. Do not enable by default until the report is reviewed. No UI change required.

Acceptance: no new automatic regressions or unsolicited course redirects, correct handling of partial answers, no incorrect grammatical generalizations in reviewed explanations, no deterioration of language accessibility, and no material latency regression. Review the actual text and examples as well as the checks. The prompt change must be tested on Apple Silicon with MLX; the unit tests only exercise wiring and state contracts. Further model selection should use fresh English tasks, not tune endlessly to the same cases.
