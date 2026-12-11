# Draft.11 practice scheduling and evidence boundary

Standalone text-only prototype. No model or app dependencies. PracticeCourse builds atomic grammar/skill targets and per-sense lexical targets (receptive-first only receives recognition); lexical unit transfer is separate, not mastery of every sense. A single sense card is shown during teaching. PracticeStore stores teaching/presentation/observation history per local profile in a version/hash-pinned SQLite database outside the package. Resume active task after restart; one active practice attempt per profile. No learner data in the course.

Teaching -> recognition/controlled production where available -> transfer practice -> delayed grammar practice (minimum 24 h after successful preceding stage). Two linked skill case prompts stay linked. Do not repeat a successful prompt immediately. Assisted/partial/failed/ungraded attempts do not satisfy a phase; allow another target while waiting for retry (24 h initial draft rule). Once current practice stages are positively observed, schedule a repeat after 1, 3, 7, 14, then 30 days, resetting the consecutive review streak after unsuccessful review. This simple interval policy is a draft engineering choice, not validated FSRS parameters. Repeat is labelled scheduled_review/retry_practice, not independent evidence. Existing FSRS in V1 is unchanged; future V2 can replace the policy without changing content or history. Use prefer_new with a bounded review budget; initial order follows course outcomes, not a fully validated dependency graph.

Actual local response text is required for graded observations; store hash, optionally retain text only with explicit caller choice. Reviewer labels and notes are trusted, uncalibrated observations. No automatic mastery or CEFR award; no speech/auditory claim from text. Audio/speech and mixed cases blocked until appropriate runtime; do not skip them silently when reporting proficiency. A single unseen checkpoint per outcome is insufficient for independent initial and delayed evidence. Keep checkpoints and exam forms separate from teaching/known practice. Integrating a dedicated exposure ledger for all independent items, additional unseen variants, evaluator calibration, actual modalities, per-sense independent transfer, prerequisite sequencing, FSRS policy comparison, privacy UI and learner validation remain open. Local DB is not tamper-proof; deletion is not secure erasure.

Draft.16: A0 and A1 expanded grammar uses recognition → controlled → contrast → transfer → application → retention. The 24-hour minimum is measured from the preceding successful application, not from first introduction. Existing A2–C1 grammar retains recognition → controlled → transfer → retention until expanded. Added contrast and application are practice, not independent evidence. No extra automatic model calls beyond grading each presented response.

Draft.17 extends the six-stage grammar practice sequence to A2. B1–C1 retain four stages. No change to scheduling rules.

Draft.18 extends six-stage grammar practice to B1. B2–C1 retain four stages. Contrast prompts may request a semantic explanation in Russian; such answers are evidence of understanding, not spoken production.

Draft.19 extends six-stage grammar practice to B2; C1 remains four-stage until expanded.

Draft.20: all levels A0–C1 now use the same six-stage grammar practice structure. Six practice items per outcome do not establish mastery; independent assessment, spoken transfer, longer retention and content review remain necessary.

Draft.23: lexical teaching action can carry teaching_mode new, brief_revisit, targeted_extension or distinct_sense, and the author-draft lexical_link. Only prior positive unassisted recognition and production in the same profile trigger a shorter revisit or focused extension. Prior display, receptive-only success or another profile never suffice. No stage is automatically credited or skipped. The future app should respect the mode without repeating all explanations; this interface does not itself enforce the generated teacher speech.

Draft.24: standalone grammar diagnostic ledger is separate from known practice. The 7-day delay is a draft policy; it begins after initial written response completion, not after presentation. No positive initial rating required to observe later performance. Abandoned blank initial responses cannot establish a delayed pair; fresh replacements after abandonment are not implemented. Exposures outside this ledger cannot be detected. No automatic mastery or CEFR award.

Draft.25: delayed grammar written pairs now cover A0–C1, with no change to seven-day policy. One unseen-within-ledger candidate per stage is insufficient for robust mastery; no replacement pool after failed/abandoned items.

Draft.26: TextDiagnostic is the combined written grammar/lexis catalogue. A single ExposureStore for it enforces one active diagnostic across both domains. Lexical delayed checks sample thematic outcomes and cannot automatically promote individual senses or substitute for listening. The two audio-based lexical outcomes remain blocked for this runtime.

Draft.27: shared text diagnostics cover grammar, lexis, reading and writing. Reading/writing require a fresh stimulus and separate rubric. Textual evidence is not evidence of oral or acoustic competence. Same seven-day draft policy, no automatic promotion.

Draft.28: all outcomes now have an initial and a delayed draft context. RemainingDiagnostic is a read-only catalogue; it does not authorize presentation or credit. The exact initial modality and requirements are retained. The 7-day text ledger is not yet a unified multimodal runtime. Oral/acoustic evidence must come from real recordings and reviewed audio, not transcripts; no stage is promoted solely by structural coverage.

Draft.29: TextDiagnostic routes all 263 written pairs through a single exposure ledger. It refuses 108 non-text pairs, including acoustic and interactive tasks; remaining catalogue does not provide evidence capture. Existing databases stay pinned to their course manifest.

Draft.30: additional authored lexical review tasks are not required initial practice. For covered senses only, reviews use a fresh authored context first, then rotate the two contexts; review history determines streak independently of initial practice. Assistance, partial, incorrect or ungraded completed reviews reset the streak. No new stage is automatically credited. Draft schedule remains 1/3/7/14/30 days.

Draft.31: A1 now participates in contextual rotation. Irregular verbs retain the authored past-form reference; a correct base form alone does not demonstrate past production.

Draft.32: A2 now participates in contextual rotation; receptive-only senses rotate comprehension contexts, not production tasks. Text recognition does not replace reviewed listening.

Draft.33: `plan_session(profile,level,domain=None,started_at=...,max_reviews=12,max_new_targets=6)` recommends one action based on local recorded presentations and first target introductions. Review budget counts retry/delayed/scheduled presentations, not success; new-target budget counts first teaching/presentation, not every exercise. Reuse the same timezone-aware start for a session. No persistent session entity or atomic reservation; caller must use `present`/`mark_taught` and maintain a fixed session boundary. Earlier introduced due tasks remain eligible at later levels; new earlier targets are not introduced. A budget can pause due work rather than forcing every repetition in one session. Existing practice ledger, no automatic advancement or mastery.

Draft.34: B1 lexical review uses the same contextual rotation and receptive-only policy.

Draft.35: B2 lexical review preserves separate polysemous sense identifiers and receptive-only policy.

Draft.36: contextual rotation now covers every existing lexical sense across A0–C1. All observations remain practice; no additional exposure is an automatic proof of mastery.

Draft.37: reading/writing practice may have a third task with its own stimulus and no assistance; preceding case stimulus must not be substituted. It is still practice and not an independent diagnostic. Original two tasks keep their context.

Draft.38: all reading/writing outcomes have fresh third practice contexts. Long-form writing uses task-specific requirements and qualitative criteria, not one exact answer. Difficulty and grading remain uncalibrated; no automatic CEFR award.

Draft.39: trusted SkillExaminer returns the private interlocutor role for the current speech task, not the rubric; learner reader only exposes public fields. A new task has its own role; no actual speech capture yet. A0–A2 speech strategies encourage natural exchange and selective correction, not repeating an already correct answer.

Draft.40: speaking/pragmatics transfer now covers A0–C1. Keep interlocutor roles separate from criteria; acknowledge unresolved negotiations, use content-dependent follow-ups and preserve source limitations. Speech practice remains blocked in text-only runtime.

Draft.41: all 13 integration cases now have explicit task-specific teaching guidance on combining modalities, source fidelity, real dialogue outcomes and uncertainty. Six compatible cases receive a fresh independent-of-the-practice-context third practice task (three speech roles and three text tasks). Five audio-script cases and two speech-to-writing cases retain two linked tasks rather than misrepresent a single-mode third task as multimodal transfer. 5,692 practice prompts (4,210 base + 1,482 optional lexical review). Original IDs, initial task prompts, audio scripts and diagnostic banks unchanged. No reviewed audio, expert review, calibrated grading or mastery claim. No release gates promoted; V1 unchanged.

Draft.42 follow-up (EDU-09/10): added UnifiedDiagnostic with all 371 initial/delayed pairs, preserving exact modality and public/private boundaries. UnifiedExposureStore shares the existing version/hash-pinned ExposureStore database (one active diagnostic per profile, 7-day delayed boundary, no replay), routes text normally and admits non-audio speech/dialogue only with declared local capabilities and actual bounded WAV, matching acoustic review, turn history and written response where required. Stores hashes and dimension ratings, not raw artifacts. Old text API cannot record non-text attempts; technical failures/abandonment consume exposure without credit. All playback-dependent tasks remain fail-closed until a verified asset adapter is implemented. Trusted caller/reviewer claims are not independently validated; synthetic fixture tests are protocol checks only. Full-form AssessmentStore remains separate, no cross-ledger freshness claim, no production or mastery promotion. No course-content or manifest version change; no V1 changes. Draft.42 CI 48692311697 passed; follow-up CI pending.
