# V2 — preliminary finish and release boundary

**Current baseline: draft.45.** Content is present across A0–C1, not yet
pedagogically validated. This is a finish checklist, not permission to promote gates.

## What already exists

- 371 atomic goals in nine domains; 24 thematic phases across six levels.
- 6,370 practice prompts (4,662 base + 1,708 optional lexical review variants).
- 742 independent diagnostic items (371 initial + 371 delayed), including 12
  draft full-form exams. Neither form equivalence nor thresholds are calibrated.
- Standalone reader, practice/diagnostic/exam ledger, multimodal evidence
  protocol, course session, learner profile and spacing planner.
- 188 recording jobs; **0 reviewed recordings in the manifest**.
- 1,708 authored sense/expression records including 101 number forms, not
  a complete C1 vocabulary. 1,560 distinct non-number written expressions.

## Finish 1: personal A0 pilot, explicit experimental mode

1. Produce the A0 reviewed audio index outside the course; listen to every
   required recording and check fidelity, intelligibility, direction, speakers,
   tempo, answer leakage and rights. Unreviewed clips stay blocked.
2. Connect existing local audio, STT and TTS adapters to the CourseSession
   protocol. Transcript is not acoustic evidence. Abstain where no suitable
   validated review is available. Preserve existing V1 route and profile.
3. Exercise the complete first thematic phase with actual user responses,
   without repeated correct phrases or unnecessary explanations. Include at
   least one speech interaction, listening task, writing/reading response,
   correction, resume and delayed check. Record failures and latency.
4. Run provider grading on a reviewed mixed set (correct alternatives, errors,
   ambiguity, irrelevant response, Russian explanation requests and real speech
   evidence); inspect each error rather than use aggregate pass rate alone.
5. Check offline Mac operation, data isolation and explicit migration/rollback.
   If a required modality cannot run, label the pilot partial and do not claim
   full A0 completion. No automatic level promotion.

These are pilot acceptance checks, not a teacher-certified level. No extra
architecture deliverable is mandatory merely because it might be useful later.

## Finish 2: complete A0–C1 release

- Review exact CEFR descriptor mapping, required lexical coverage, grammar,
  communicative genre/length and difficulty; expand only substantiated gaps.
- Review all 188 recordings and acoustic/interaction evidence on real devices.
- Establish independent rubric examples and compare real provider performance,
  calibration and form difficulty. Validate delayed checks and retention.
- Run a documented real learner pilot with external methodological review,
  pre/post evidence and longitudinal follow-up; complete compatibility and
  packaging checks. All 66 manifest gates must pass with real evidence.

Do not turn CI or a draft coverage count into pedagogical certification.
The personal pilot and the complete production course are separate milestones.

Draft.43 audio preparation: AudioReview is a private single-writer local workflow for the existing render candidate index. Review is explicit per clip and per seven checks, requires reviewer notes, pins file hash and script; Mac CLI plays actual WAV via afplay before prompting. Mixed pending/failed/passed index is never supplied directly to ReviewedAudio; export a separate verified subset (no overwrite). No auto-approval, no actual listening or generated audio here, no promotion of gates. Four synthetic tests. Migration CI 48697087460 passed.

Draft.43 limited personal pilot: course/pilot.py reports per-phase runtime readiness, uses existing text grading and reviewed-audio playback with attempt-bound completion. Listening written responses use separate dimension-specific draft local model requests and existing strict output decoder; invalid/uncertain grading does not consume attempt. A0 action choices deterministic, replay/interruption assisted. scripts/run_course_pilot.py is a separate Mac CLI for actual written/listening practice, local cached model only, afplay, resumable attempts, explicit skip, no automatic speech review or exam credit, no V1 DB writes. --preflight uses temporary DB and no model. Four synthetic integration tests. This is a partial A0 pilot, not the complete voice pilot.

Draft.43 provider parity: app-side CourseProvider reuses the repository create_provider boundary and supports explicitly selected DeepSeek Flash and local Gemma 12B Q4 backup. CLI /local and /deepseek switch without discarding learner attempts or resetting the instantiated cloud budget; cloud mode requires explicit opt-in (default standalone CLI local for offline/privacy), no silent fallback or automatic network transfer. Actual provider identity is stored on model-scored observations; deterministic choices retain their deterministic reviewer. Existing voice-first branch has bounded structured retries, SuperTonic and acoustic feedback; not merged wholesale. Benchmark script can run identical synthetic probes through either provider and reports actual selected model/usage. No real API call or Mac model run here. Two provider fixture tests. A0 render CI 48698238531 passed.

Draft.43 supervised A0 voice bridge: independent VoicePractice orchestrates bounded authored role dialogues with actual local learner WAV, transcript confirmation, separate role prompt (no rubric), and explicit named human dimension review bound to the recording. Speech/phonology remains ungraded on silence, uncertain capture or deferred review. Existing voice-first checkout can supply LocalVoiceIO, SuperTonic M1 at 0.95 speed, Whisper, and advisory HuBERT phone feedback via --voice-app-root; no application database changes and no duplicate TTS/STT implementation. The CLI enables this only with --human-reviewer for A0; actual acoustic assessment is not automated, nor claimed validated. Synthetic tests only; no real Mac/API run. Provider choice and branch retry preserved. This is a supervised pilot, not automatic production voice tutoring.

Draft.43 pilot handoff: PILOT_RUN.md documents separate main and voice-first checkouts, explicit DeepSeek primary selection and Gemma backup, actual human review boundary and identical benchmark commands. Preflight checks selected voice source paths before claiming declared capabilities; still does not load models or devices. CI now compiles client scripts and runs no-model/no-network temporary-DB preflight in the actual checkout before the isolated course suite. Initial provider CI 48787720540 failed due to a test importing a non-copied scripts module; moved the provider-neutral selector inside course and CI 48787910739 passed. Voice CI pending.

Draft.43 autonomous formative A0 voice mode: uses the existing local capture/interlocutor route without requiring a human present. Only transcript-observable dimensions are sent to the selected text LLM; phonology/intelligibility/modality remain ungraded, raw audio stays local. A distinct formative evidence record hashes actual WAV, transcript and dialogue where applicable, never writes acoustic-review evidence, always leaves aggregate practice ungraded and never counts as independent mastery. The existing spacing policy avoids immediate repeated attempts, allowing other targets within the session; the unresolved target remains due. Diagnostics still require actual acoustic reviewer. CLI voice checkout without --human-reviewer enables this limited mode; with reviewer retains supervised mode. Four synthetic tests, previous CI 48788749059 passed; real voice and API not run.

Draft.44 adds 85 original A1 lexical records with two initial tasks and a distinct delayed review context per record, in four existing outcomes: home 14, food/clothes/shopping 34, time/weather 28, directions/transport 9. Two duplicate forms (autumn, journey) excluded against the entire authored A0–C1 inventory. Totals: 1,567 sense records (101 number forms), 1,520 distinct case-insensitive expressions, 1,419 distinct non-number forms, 3,100 initial lexical tasks, 5,947 total practice prompts including review variants. Existing sense IDs/tasks/scorers unchanged; appended records and rebuilt hashes; course version bumped. Corpus-derived materials remain outside course, no EFLLex import or full CEFR coverage claim. Existing draft.43 learner DB and audio index require explicit compatibility migration; do not silently repin. Historical draft.42->.43 migration tests now use a synthetic version-paired fixture independent of current active revision. Full CI pending.

Draft.45 adds 141 original productive lexical records in seven outcomes: A2 travel/hotel 18, health/education/technology 26, money/emotions 18, household problems 16; B1 work/education/relationships 23, finance/travel/news 20, technology/environment/culture 20. All new forms checked against entire existing inventory; each has separate teaching example, two initial tasks and one distinct scheduled-review task. Totals: 1,708 records (101 number forms), 1,661 distinct written forms, 1,560 non-number forms, 3,382 initial lexical tasks, 6,370 total practice prompts (4,662 base + 1,708 review). No external corpus import, no complete CEFR vocabulary claim. Draft.44 CI 48793681320 passed all 195 tests. Additive migration reuses validated policy with explicit version and changed-outcome allowlist, including multiple levels; historical fixture remains version-paired. New audio index repin still separate; no live device/API check.

Draft.45 scoped personal beta: phase-only planner and CLI preflight, including exact public practice clip IDs and blocked runtime reasons, without diagnostic scripts. Active outside-phase practice is preserved and surfaced as resolve_phase_attempt. Renderer supports practice-phase-only listing/rendering, and audio review supports batch listening and reviewed subset export, with all checks still explicit. BETA.md documents two-checkout first-phase launch, no-audio limited mode, reviewed practice audio path and actual acceptance criteria. No real Mac/device/API run or audio approvals. Four tests plus entry-point smoke checks; CI 48796869545 passed all 201 before this change.
