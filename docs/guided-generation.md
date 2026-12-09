# Guided exercise generation (experimental)

This patch is installed over ai-tutor-adaptive-command-fix. It introduces an
opt-in LLGuidance JSON-schema token mask for private exercise generation and
semantic grading. No new model, DB migration or cloud inference is required.
The ordinary conversation and memory extraction still use existing generation.

Install the experimental dependency in the existing virtual environment:

```sh
uv pip install 'llguidance==1.9.1'
uv run --no-sync python scripts/check_guided.py
```

The smoke script uses the locally cached Qwen3.5 model (HF offline), exercises
both schema types, and does not open the learner database. It checks structure
and three small semantic grading cases (correct, partial, incorrect) using the
same rubric as Exercise Engine. These cases are not comprehensive quality evaluation. Then run the existing chat with the opt-in flag:

```sh
AI_TUTOR_GUIDED=1 uv run --no-sync ai-tutor chat --profile 'ИМЯ_ПРОФИЛЯ' --mode study --text-only --board --board-debug --new
```

A pending exercise is not cleared by --new. Use /cancel-exercise if necessary.
Use /exercise choice and answer it, then request an interactive exercise in chat.
Exercise generation time is reported separately for the conversational route.
Omitting AI_TUTOR_GUIDED=1 restores unconstrained private generation. A missing
or incompatible backend in guided mode raises a diagnostic; it does not silently
fall back. The dependency is not in the project lockfile for this experiment;
future uv sync can remove it, so use --no-sync until it is integrated.

The existing semantic validators are still required (valid option index,
distinct answers, evidence substring, state checks). The grammar cannot ensure
an unambiguous or pedagogically useful exercise. The mixed conversation/board
stream is not constrained yet; the parser now safely accepts a single trailing
brace for a complete recognized display card after full schema validation.
No arbitrary commands, partial JSON, or arbitrary repairs are accepted.

Unit tests exercise the mask adapter with a simulated matcher and NumPy, schema
routing, cache isolation, and the reported board error. Real LLGuidance/MLX
inference has not been tested in the Linux development environment.

The shared grading rubric distinguishes optional improvements from missing explicit
requirements. A sufficient short answer is correct; private criteria must not
add hidden conditions. Real-model semantic results are checked by the smoke script.
