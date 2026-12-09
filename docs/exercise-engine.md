# Exercise Engine (stage 11)

Text-first, offline exercise generation and grading with the existing Qwen3.5 9B model. No new dependencies. Schema v5 adds `exercises`; existing databases and learning lexicon are not shipped or replaced. Apply this cumulative patch over the original project after stopping the tutor and backing up `data/tutor.db`.

## Try it

```sh
uv run --no-sync ai-tutor profiles list
uv run --no-sync ai-tutor chat --profile YOUR_PROFILE --mode study --text-only
```

In chat, `/lesson` shows the current phase; `/advance` moves intro to practice, and practice to check. Exercises are available in practice or check. `/exercise` lets the model select a kind, or `/exercise choice` requests one. If an exercise is pending, `/exercise` restores it. `/answer TEXT` submits; choices accept a 1-based index or exact option text, matching accepts `1=B, 2=A`, reorder uses all displayed tokens once. `/hint` marks the attempt assisted; `/cancel-exercise` discards it. `/check` reports provisional readiness; `/finish-check` completes the current block only if the gate is satisfied. `/exercise-history` lists up to 30 graded attempts. `/complete NOTE` remains an explicit manual override for review, including audio-specific topics. `/mode free` preserves the pending study exercise without changing its state; return with `/mode study`. Ordinary study chat is blocked while an exercise is pending; use hint, answer, or cancel. Voice call mode does not yet accept these commands; resolve any pending text exercise first.

Supported kinds: choice, fill_blank, reorder, match, translation, correction, free_response, paraphrase, roleplay (one reply), vocabulary, reading. Audio listening and pronunciation assessment are deferred.

## Contract

`ExerciseEngine.create(kind=None)` returns a public dictionary with id, block_id, phase, state, hint_used, kind, prompt, items, options. It does not expose reference answers or rubric. `submit(id, answer)` returns a validated grade, method, reference answers and provisional readiness. `pending`, `hint`, `cancel`, `history`, `readiness`, `finish_check` are UI-independent. Serialize all commands on the tutor worker. Model output is schema-validated, with one retry for invalid structured outputs. Exact choices/matches and listed fill/reorder answers are graded deterministically; other fill/reorder alternatives and open responses use a second model call. Invalid grading leaves the task pending. A correct grade from the model is not independent proof of correctness. No model is downloaded during generation. Model calls use the existing extraction method, independent of chat KV cache.

Readiness is a provisional heuristic: the last three check tasks must be answered correctly, have distinct normalized prompts, no requested hints, and at least one production-type task. Cancelled or incorrect attempts break the streak. Practice results do not count. Audio-specific blocks cannot pass this gate. This is not a validated mastery or CEFR metric; repeated/semantically equivalent prompts, poorly generated answer keys and grading mistakes are still possible. The user explicitly confirms progression with `/finish-check`. Personal vocabulary observations, adaptive selection, automatic in-dialog exercise scheduling, UI events and audio exercise integration are subsequent stages. Results from free talk cannot be submitted through the tutor interface. Do not mix multiple clients using the same profile without serializing actions.

## Validation

89 unit tests passed using mocked model responses. Original archive's database migrated from schema 2 to 5 on a copy: 11 profiles, 11 conversations, 65 turns retained; SQLite integrity check OK. No real MLX inference or microphone test in this environment.
