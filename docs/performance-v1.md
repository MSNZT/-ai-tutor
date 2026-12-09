# Performance V1 — bounded runtime state

## Scope

Based on Voice Lesson Flow V1.1. No new models or dependencies; SQLite schema v8 → v9. The original observation log, lessons, dialogue history and review semantics remain authoritative. No UI change. The voice lesson is still an A0 pilot.

## Changes

- Repetition: cache committed FSRS card state for at most 20,000 words (two cards each), per connection and one profile. SQLite triggers maintain revision counters for observation insert/update/delete. Only affected words are replayed; changes to eligibility are checked against the database, and due flags are evaluated against the current clock. No derived state is published from an uncommitted transaction. An injected scheduler bypasses the shared cache. Uncached replay is the reference behavior. A cold open still replays the profile's observations once; the cache is not persisted across restarts. Changed words currently replay their entire individual history.
- Daily plan: look up review attempts by profile and day using an indexed JSON expression, not all previous review exercises. Check due status only for outstanding items in today's bounded queue. Selected manual reviews also fetch only the requested word. Review-status display computes retrievability only for cards displayed in the queue.
- Context fitting: retain whole recent turns, grow a suffix exponentially and refine the first overflowing interval. Keep the system instructions and current request intact; reject a request that does not fit even without history. This assumes ordinary near-monotonic growth of token length when adding complete turns; the result is always within the budget, but a tokenizer boundary effect could exclude a marginal extra turn.
- Desktop input budget remains 4,096 tokens, plus up to 768 generated text tokens (structured extraction up to 1,024). Limit the retained canonical KV prefix to 2,048 tokens by default on desktop; do not truncate the actual fitted prompt. `AI_TUTOR_PREFIX_CACHE_TOKENS=0` disables the prefix checkpoint; a larger value is available for controlled comparison. The cap trades reuse of later prefix tokens for lower retained state. It is not a hard GPU/whole-process memory cap. The existing MLX allocator cache limit is 1 GiB, not a limit on model weights or total process memory.
- Startup memory extraction is limited to one batch (up to six source turns, at most two attempts). Unprocessed source turns/cursors remain saved; subsequent startups process another batch. Full CLI `/sync` remains available. A large backlog may leave profile facts temporarily stale; automatic idle maintenance is not implemented.
- Reset the unrelated text prefix cache when entering/leaving voice learning. Voice diagnostics report MLX active/peak/allocator-cache bytes, peak process RSS, STT and TTS times, and prompt/reused tokens after clarification. No forced unloading/reloading of model weights each turn. No swap or thermal monitoring, and no global memory-pressure controller yet.

## Local synthetic regression (Linux)

Using the deterministic test scheduler, not real Py-FSRS or MLX: 3,500 words, 7,000 recognition/production cards, 70,000 initial observations, 50,000 historical messages. Compared all card outputs against previous code before/after a new observation.

| Operation | Time | Observations replayed |
| --- | ---: | ---: |
| Previous full replay | 0.7460 s | 70,000 |
| New cold replay | 0.5489 s | 70,000 |
| New repeated query | 0.0481 s | 0 |
| Status after another chat turn | 0.0509 s | 0 |
| New observation on one word | 0.0457 s | 21 |

These are one synthetic run's measurements, not Mac throughput promises. 291 unit/integration tests passed, including eight new tests for cache correctness, cross-connection edits, rollback, profile/archive isolation, due time, context fitting, exact prompt reconstruction with a capped checkpoint, and startup backlog. No actual microphone, Gemma, Whisper, VoxCPM2 or real FSRS was exercised in this environment. Existing test SQLite ResourceWarnings remain.

## Optional real FSRS growth test (Mac)

Run from the project root using the existing virtual environment:

```bash
PYTHONPATH=src .venv/bin/python scripts/benchmark_growth.py --words 3500 --observations 20 --turns 50000
```

This creates an isolated temporary database and compares cached results with uncached replay using the installed FSRS library. It does not load an LLM, open the real tutor database, change student progress, or download anything. The real backend remains to be verified on Mac.

## Next

1. On real hardware, measure combined warm Gemma + STT + TTS, per-phase active and cache memory, peak RSS, swap/pressure (OS-level), latency percentiles and sustained voice turns. Do not equate allocator peak with current process memory.
2. Add durable, versioned FSRS checkpoints to avoid cold replay when a large profile is reopened; require exact equivalence with replay and a rebuild path.
3. Voice learning: extend from A0, automatic question/answer routing with a low-latency path, then pronunciation and daily-plan integration. Maintain current-task context plus selected past evidence, never the entire bank or history.
4. Check quality as well as performance; do not lower context/output/model precision just to achieve a speed number.
