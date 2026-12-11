# Personal pilot: two existing branches

**Course source:** main (draft.45). **Existing voice application:** voice-first/phase-1.
Keep the two checkouts separate; no automatic merge, old lesson DB modification,
or conversion of old completion into V2 competence.

## 1. Prepare separate checkout

From the repository on main, use an unused sibling directory (if a voice-first
checkout already exists, use its existing path instead):

    git fetch origin
    git worktree add --detach ../ai-tutor-voice origin/voice-first/phase-1

Use the Python environment that already contains the voice application's
dependencies and cached local models. A separate worktree does not install
dependencies, copy the local model files, or grant microphone permission.
The voice branch requires its normal resources (VAD, optional HuBERT under
data/models, Whisper, SuperTonic); use its existing local checkout rather than
copying private data into Git. The bridge checks for the required voice modules
before importing ai_tutor. It sets AI_TUTOR_HOME to the selected voice checkout.

## 2. Check readiness without loading a model

From the main checkout:

    python3 scripts/run_course_pilot.py --db data/course-pilot.sqlite --provider deepseek --preflight

The preflight is structural only and uses a temporary DB; no API call,
microphone, real acoustic test or credential check. To include reviewed audio,
supply --asset-root and --reviewed-index together. A preflight with the voice
checkout and a named human reviewer declares those capabilities; it does not
prove their actual availability.

## 3. Run DeepSeek Flash as primary, Gemma as backup

Use the existing secure local DEEPSEEK_API_KEY environment setup; never commit
the key or put it in a command-line argument.

    uv run python scripts/run_course_pilot.py --db data/course-pilot.sqlite --provider deepseek

At a written task, /local switches to Gemma 12B Q4, /deepseek returns to Flash,
and /usage reports the existing cloud instance's session spend estimate. The
same attempt and budget are preserved. No silent fallback after API failure,
no cloud request when explicitly local. Cloud use sends task/criterion/answer
text or role/current dialogue transcript; recordings and other lesson history
stay local. The standalone CLI starts local unless cloud is explicitly selected.

## 4. Supervised A0 voice pilot

Using the voice branch's already working Python environment, from main:

    ../ai-tutor-voice/.venv/bin/python scripts/run_course_pilot.py \
      --db data/course-pilot.sqlite --provider deepseek \
      --voice-app-root ../ai-tutor-voice --human-reviewer "Reviewer"

Replace paths with actual checkout/environment paths. Add reviewed audio
options for listening-dependent tasks. The human reviewer must actually hear
and evaluate the recording with the authored rubric. The existing acoustic
model provides advisory feedback only. A transcript or a model's opinion
does not establish phonology; an uncertain capture or a deferred review
does not receive credit. This is a supervised experimental mode, not the
final autonomous voice lesson or a CEFR certificate.

## 5. Compare model grading before choosing thresholds

    uv run python scripts/evaluate_course_grading.py --provider deepseek --output /tmp/course-grade-deepseek.json
    uv run python scripts/evaluate_course_grading.py --provider local --output /tmp/course-grade-gemma.json

These run the same draft synthetic probes; inspect errors, abstentions, and
latency, not merely aggregate scores. Actual provider performance and Mac
audio are still unverified in repository CI. Do not copy real learner data to
the repository. No release gates are promoted by these commands.

Draft.43 autonomous formative A0 voice mode: uses the existing local capture/interlocutor route without requiring a human present. Only transcript-observable dimensions are sent to the selected text LLM; phonology/intelligibility/modality remain ungraded, raw audio stays local. A distinct formative evidence record hashes actual WAV, transcript and dialogue where applicable, never writes acoustic-review evidence, always leaves aggregate practice ungraded and never counts as independent mastery. The existing spacing policy avoids immediate repeated attempts, allowing other targets within the session; the unresolved target remains due. Diagnostics still require actual acoustic reviewer. CLI voice checkout without --human-reviewer enables this limited mode; with reviewer retains supervised mode. Four synthetic tests, previous CI 48788749059 passed; real voice and API not run.

Draft.43 presentation pass: 57/57 A0 outcomes now have individually authored learner-facing explanations and separate teaching examples, grouped by the existing trajectory. The new separately versioned draft presentation aid (a0-presentation-v1) does not modify content/scorer IDs or manifest pins. CLI no longer reads teacher-facing instructions or serialized grammar steps; it introduces one lexical sense at a time, acknowledges revisit/extension, presents short explanation plus example, retains complete grammar detail on request (/more), and uses existing voice IO to speak guides when voice mode is enabled. No answer keys or private recording scripts sent to learner. This is authored content, not external pedagogy review; four synthetic tests.

Draft.43 conversation pacing: optional session-level conversation-first preference and text presentation cap integrated into the existing planner. Counts actual presentations from the current session, not recommendation requests or resumed attempts. With voice mode and no domain filter, CLI defaults to at most six text presentations and prefers available oral/listening practice after two text presentations relative to oral opportunities, within the earliest available phase. Active attempts always resume; due review budget and new-target limits still apply. Text-only mode retains old default. Counts opportunities, not speaking time, and does not award credit for skipped material. Three fixture tests. No production pedagogical ratio claim.

Draft.43 presentation expansion: authored individual learner-facing explanations and independent teaching examples for every A1 and A2 outcome (66 + 62, in addition to A0's 57). Includes grammar contrasts, natural collocations and conversational reductions, listening/reading strategies, spoken interaction, writing, phonology, pragmatics and integrated skills. Exact per-level coverage checked against outcomes; no scoring or manifest pin changes. Standalone presentation remains separately versioned. Detailed grammar retained on request; lexical sense cards still presented individually. Authored draft, not external pedagogy review. Prior conversation pacing CI 48790812341 passed.

Draft.43 presentation completed for all 371 outcomes: B1 61, B2 62, C1 63 newly authored (A0 57, A1 66, A2 62). Each level guide addresses learner directly; advanced levels emphasize semantic contrasts, register, pragmatic interpretation, argument and evidence, source fidelity and nuanced prosody, not merely harder vocabulary. Presentation-only draft assets, no task/scorer/manifest changes, no CEFR certification. Exact coverage and selected contrast tests. Correction: preceding A2 note should read 62, not 61.

Draft.44 adds 85 original A1 lexical records with two initial tasks and a distinct delayed review context per record, in four existing outcomes: home 14, food/clothes/shopping 34, time/weather 28, directions/transport 9. Two duplicate forms (autumn, journey) excluded against the entire authored A0–C1 inventory. Totals: 1,567 sense records (101 number forms), 1,520 distinct case-insensitive expressions, 1,419 distinct non-number forms, 3,100 initial lexical tasks, 5,947 total practice prompts including review variants. Existing sense IDs/tasks/scorers unchanged; appended records and rebuilt hashes; course version bumped. Corpus-derived materials remain outside course, no EFLLex import or full CEFR coverage claim. Existing draft.43 learner DB and audio index require explicit compatibility migration; do not silently repin. Historical draft.42->.43 migration tests now use a synthetic version-paired fixture independent of current active revision. Full CI pending.

Draft.44 explicit copy-only additive migration: migration_43_44.py checks both packages, unchanged nonlexical manifest/data, exact old lexical sense/task/scorer/review records and relative order, append-only new A1 senses and matching keys/reviews. Reuses historical snapshot publication with source pin, no active attempts, SQLite integrity and no overwrite. New senses receive no inherited credit. Synthetic prior-package fixture checks preservation and rejection of changed trajectory. Actual historical package migration not run here. Audio indexes are still version-pinned; no automatic audio repin. Previous full presentation CI 48792842728 passed.

Draft.45 adds 141 original productive lexical records in seven outcomes: A2 travel/hotel 18, health/education/technology 26, money/emotions 18, household problems 16; B1 work/education/relationships 23, finance/travel/news 20, technology/environment/culture 20. All new forms checked against entire existing inventory; each has separate teaching example, two initial tasks and one distinct scheduled-review task. Totals: 1,708 records (101 number forms), 1,661 distinct written forms, 1,560 non-number forms, 3,382 initial lexical tasks, 6,370 total practice prompts (4,662 base + 1,708 review). No external corpus import, no complete CEFR vocabulary claim. Draft.44 CI 48793681320 passed all 195 tests. Additive migration reuses validated policy with explicit version and changed-outcome allowlist, including multiple levels; historical fixture remains version-paired. New audio index repin still separate; no live device/API check.

Draft.45 level-aware voice extension: supported short oral practice/dialogues A0–C1 now use six distinct role/feedback policies, natural tempo guidance and bounded turn budgets (6–12). Explicit multi-turn tasks cannot finish before their minimum learner contributions. Formative transcript evidence still never grades acoustics or certifies mastery; diagnostics remain unchanged. The existing voice-first recorder has MAX_RECORD_SECONDS=20; CLI reads that actual source constant without loading audio models and marks six explicitly timed authored speaking tasks as long_speech_capture blocked (40–120s minima). Entire affected target stays blocked in this pilot until a suitable capture adapter exists. This does not claim that all advanced oral skills are executable, and real long-form VAD/audio remain pending. Four fixture tests. Draft.45 vocabulary/migration CI 48795950999 passed all 197 tests.

Draft.45 scoped personal beta: phase-only planner and CLI preflight, including exact public practice clip IDs and blocked runtime reasons, without diagnostic scripts. Active outside-phase practice is preserved and surfaced as resolve_phase_attempt. Renderer supports practice-phase-only listing/rendering, and audio review supports batch listening and reviewed subset export, with all checks still explicit. BETA.md documents two-checkout first-phase launch, no-audio limited mode, reviewed practice audio path and actual acceptance criteria. No real Mac/device/API run or audio approvals. Four tests plus entry-point smoke checks; CI 48796869545 passed all 201 before this change.
