# Spaced repetition (stage 14)

Install the experimental optional dependency in the existing environment:

```sh
uv pip install 'fsrs==6.3.0'
uv run --no-sync python scripts/check_fsrs.py
uv run --no-sync python -m unittest discover -s tests -v
```

No network calls after installation; no new model, no DB migration. Without the library, ordinary chat and exercises still work; `/reviews` and `/review` report how to install it. `uv.lock` is not changed in this patch.

## Commands in study chat

- `/reviews`: due counts, next future due date (UTC), up to 20 due cards. Each vocabulary entry has two independent cards (recognition and production).
- `/review`: create the next due recall exercise, without generating a question with the LLM.
- `/review ID recognition` or `/review ID production`: select a specific due card from the queue, e.g. if the previous prompt was ambiguous.
- `/answer TEXT` or normal text input with `--board`: submit. Exact normalized target answers are graded without inference; other answers may be assessed with the existing semantic grader. If using the guided mode, its JSON schema is still enforced. `/hint` and `/cancel-exercise` work as before.

Pending exercises must first be answered or cancelled. Review tasks are `practice_only` and have synthetic block ID `review.vocabulary`; they never count towards a course block, including after course completion. They work with the existing board events. Free Talk is isolated. Explicit reviews also work in manual-learning mode.

## Scheduling policy

Use upstream Py-FSRS 6.3.0 (default weights, target retention 0.9, deterministic `enable_fuzzing=False`). The schedule is derived by replaying the existing timestamped vocabulary observations in chronological order, with card IDs based on vocabulary IDs and skill. UTC timestamps are used. Old observations are retained. The library's standard learning and relearning steps are used. Prior multiple-choice observations are weaker evidence than unaided recall; estimates are provisional.

Map independent `correct` to Good, `incorrect`/`partial` to Again. A correct answer with a hint is recorded as partial. No Hard/Easy rating is inferred from speed. Ungraded/cancelled attempts add no observation. A valid known alternative sense or equivalent expression does not automatically demonstrate recall of the specific card. Production synonyms judged correct but not equal to the saved expression are recorded as ungraded. A different saved valid answer can be ungraded, so choose another due card explicitly if necessary.

Eligible entries are active vocabulary senses with a nonempty translation (up to 500 characters), excluding `personal_mistake`. New cards are due immediately. Overdue reviewed cards are prioritized over new ones. Unverified translations originating from a generated board remain unverified. Archive excludes both cards; restoration replays their prior history. The queue is recomputed from all eligible observations on demand; if it grows very large, add a persisted schedule cache later. No automatic conversational insertion, daily new-card limit, personalized parameter optimization, audio or grammar review scheduling in this stage. Recall in translation is not proof of fluency. `learning_state` in the old personal vocabulary view remains unchanged, so do not equate it with durable mastery.

## Verification

`tests/test_repetition.py` uses a deterministic test double for the FSRS backend to cover application behavior. `scripts/check_fsrs.py` uses real FSRS and a temporary SQLite database; it loads no MLX model and does not touch the user's data. Real FSRS could not be installed in the build environment, so run this smoke test on Mac before relying on its intervals.
