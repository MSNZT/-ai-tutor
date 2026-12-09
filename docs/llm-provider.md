# LLM providers (V1)

The inference boundary is `inference/provider.py`. The existing MLX `LLM`
remains unchanged and is the default. `DeepSeek` implements the same reset,
stream, extract and extract_structured methods. The desktop and CLI use the
factory, not the model implementation. No new dependencies or database migration.

## Start the desktop

From the project directory (after installing the Performance V1 patch):

```sh
# Default: local Gemma; no API requests, even if a key exists in the environment.
AI_TUTOR_PROVIDER=local bash scripts/desktop.sh

# Optional: DeepSeek Flash. Launcher prompts for a hidden key if it is missing.
AI_TUTOR_PROVIDER=deepseek bash scripts/desktop.sh

# Optional: Pro with an explicitly chosen per-process budget estimate.
AI_TUTOR_PROVIDER=deepseek AI_TUTOR_DEEPSEEK_MODEL=deepseek-v4-pro AI_TUTOR_DEEPSEEK_BUDGET_USD=2 bash scripts/desktop.sh
```

Close the existing app before changing provider. No simultaneous loading of both
LLMs, no automatic cloud fallback, no automatic local fallback. Select the same
profile to retain course, vocabulary, spaced repetition and history.
`DEEPSEEK_API_KEY` is a runtime environment variable, not a file or DB column;
`https://platform.deepseek.com/` is the account/API-key portal. The desktop
launcher does not print the key. If using the CLI directly, set the key in the
shell environment first; `--provider deepseek`, `--deepseek-model` and
`--deepseek-budget-usd` are available for chat/call. The existing model
benchmark is explicitly local-only.

## Privacy and context

Only text messages, the selected reference material and required structured
exercise payloads are sent to `https://api.deepseek.com/chat/completions`.
This may include personal facts, mistakes, snippets of previous conversation,
and transcripts. No full database, audio files, or model weights are sent.
Local mode has no DeepSeek calls. Cloud startup skips automatic memory extraction
of old turns; explicit CLI `/sync` can send batches of old student messages.
Course state, SQLite, FSRS, VAD, STT and TTS remain local. The remote service's
data processing is subject to its own terms. Select it only if comfortable with
sending the selected text. The desktop text-only cloud path does not import MLX;
voice mode loads only local speech runtimes. Actual Mac memory savings unmeasured.

The local token budget uses the existing real tokenizer. In cloud mode there is
no new tokenizer dependency: the provider estimates input tokens from UTF-8 bytes
and limits wire size, dropping only complete older turns. This is not an exact
DeepSeek tokenizer count. Oversized mandatory context is rejected rather than
silently dropping system or current message. Returned usage provides exact server
counts for accepted requests. Thinking is explicitly disabled, no tools are sent.

## Accounting and failure handling

`llm_usage` appears in the desktop state protocol and sanitized usage totals are
printed in the terminal after requests, including routing, grading and memory
calls. The existing SwiftUI does not yet show a dedicated cost panel.
The model IDs and peak price table follow the official API docs as of 2026-12-09:
https://api-docs.deepseek.com/quick_start/pricing/. All cost estimates use peak
rates (including on off-peak requests); they are not the invoice. The provider
uses the returned prompt/cache-hit/completion tokens when present. A missing
usage report (e.g. interrupted request) retains a conservative preflight
reserve instead of being treated as free.

Default estimate ceiling $1 per provider instance/process. Every request is
checked before sending against the remaining estimate using an uncached input
byte-based estimate and its maximum output. This is a conservative local
safeguard, not a guaranteed hard billing limit: tokenization, tariffs, missing
usage and server behavior may differ. The counter resets on process restart,
not on new conversation or voice reset. No cross-process/monthly billing ledger
or live account balance yet; check the official dashboard. Set the desired
budget explicitly at launch. No automatic retry inside HTTP transport; existing
validation retries may call the provider again for malformed structured output.
Transport/budget failures are distinguished from malformed output and not retried
by the exercise or planner paths. No redirection to another server, no credential
or prompt content in usage logs. HTTPS with normal certificate verification;
30 s socket timeout (not a hard total wall-clock deadline). An interrupted stream
can have emitted partial text/audio, but is not committed as a completed chat turn.

DeepSeek JSON mode is not grammar-constrained generation. Responses are checked
against the exact schema subset used by the existing tutor and the original
semantic/business validators. A malformed response must not be used to change
course progress. The server may reject a request or return incomplete JSON; this
is not a reason to synthesize a grade. Cloud quality and latency require real
account tests, not mock-based claims.

## Verification

305 unittest cases passed in five separate groups, including 14 new provider
cases. Tests exercise fake HTTPS responses and real Tutor/SQLite integration,
provider selection with no local LLM load in cloud text mode, budget accounting,
context truncation, JSON schema rejection, interrupted SSE, HTTP errors and
unchanged course progress. The A0–C1 course routes pass their existing fixtures.
No paid API call, real Apple Silicon/MLX audio or full SwiftUI build was run here.
