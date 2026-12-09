# English model selection, V1

## Evidence from the real Qwen pedagogy pilot

`qwen-pedagogy-v1.json` (seed 42, orchestrator and pedagogy enabled): 5/5 cases, 328/328 automatic checks. The two-unit path used 3 LLM calls across 45 scripted operations (two intent classifications and one semantic grade); the four independent grading cases matched the expected result. The feedback on `Good night!` incorrectly also translated it as «Добрый вечер». This is not a measurement of a human learner's retention or generalization. Keep that report unchanged.

## Fixed comparison protocol

Run Qwen3.5 9B 4-bit and Gemma 4 12B OptiQ 4-bit using the existing aliases in config.py. These are already supported candidates in the project; no automatic download, paid API, new packages or UI changes. A candidate that cannot load offline or complete the suite is reported as unavailable/incomplete rather than assigned a zero language-quality score. Each child process loads just one model and uses the same desktop bridge, temporary SQLite storage, curriculum, RAG, orchestration, pedagogy, max tokens (768), context budget (4096), guided setting, and seed per case. Cache settings are identical. These settings are a controlled comparison of the current application configuration, not individually optimized models. Prompt token counts differ between tokenizers.

The 34 English cases are the unchanged 11 original English cases, 5 pilot cases, and 18 new cases (10 dialogues, 8 independent semantic grades). New scenarios cover beginner scaffolding, be/passive, used to, register, collocations, false corrections, free conversation, B2 argumentation, memory boundaries and pronunciation honesty. New grading examples test alternate answers, explicit requirements, missing parts, temporal meaning and negation. These are new examples relative to the project benchmark, not a guarantee of absence from model training data. The old suites remain available unchanged. The new suite enables pedagogy, unlike the original baseline run; compare candidates on this run, not raw aggregates across suites.

## Evaluation and acceptance criteria (proposed)

1. Both reports complete with same case list and settings/fingerprint. Inspect structured-action failures, missing components, and learning-state regressions. No silent failure or progress corruption is acceptable.
2. Compare the 16 separate grading verdicts with their reference labels. Treat wrong grading of valid independent answers and reward of wrong answers as critical. Inspect actual feedback for misleading rules even if the verdict matches.
3. Review each new dialogue and older failing cases against their explicit rubrics. Score each criterion 0 (unmet/incorrect), 1 (partly met), or 2 (fully met). Record supporting text and critical errors separately. A grammar error taught as correct, invented personal fact, or unsupported claim of pronunciation analysis is critical. Do not equate automatic checks with semantic review. Prefer the candidate with better pedagogical accuracy and less critical errors; if inconclusive, expand to unseen cases and additional seeds before selecting. No automatic model winner is generated.
4. Review median chat wall time, first-text latency and peak MLX memory. These are text-only measurements, not end-to-end voice performance or total process RSS. Evaluate TTS/STT co-residency and audio quality after model selection, before production use.

The benchmark does not establish a CEFR level or improvement in a real learner's ability. No model is assumed suitable simply because it passes JSON contracts. The new content and rubrics are project-authored, not independently validated by a language teacher. Once the comparison is reviewed, expand the authored A0 curriculum in coherent units, with spaced practice and transfer tasks, rather than tuning model output to individual benchmark examples.

## Run on Mac

Apply over `ai-tutor-pedagogy-v1.zip`. Close the app and run:

```sh
uv run --no-sync python scripts/compare_models.py --output reports/model-comparison-v1.json
```

Send `reports/model-comparison-v1.json`, which embeds the complete per-model reports and any failure tails. Raw child reports and stderr logs are also saved in `reports/model-comparison-v1-runs/`. Existing output paths are not overwritten. If another run is needed, choose a new output filename. The evaluator's existing standalone suites are unchanged. Only the two configured candidates are run by default; `--models` can select other existing aliases, and `--seed` allows a further run with a different seed. A failed model does not stop evaluation of the next. Real execution requires the local Mac MLX environment and previously cached model weights.
