# English course V2 — независимый учебный продукт

**Статус:** проект стандарта и контракта, не завершённый курс. Английский A0 (Pre-A1)–C1 для русскоязычных взрослых; испанский вне этой редакции. C2 вне scope. Начинать работу здесь, а не с очередного исправления SwiftUI.

## Канонические документы

- [STANDARD.md](STANDARD.md) — конечная цель, методика, критерии выпуска.
- [standard.json](standard.json) — 128 групп требований по всем шести уровням и девяти направлениям; группы предстоит разложить на атомарные проверяемые цели, привязать к конкретным дескрипторам и материалам. Это не готовые уроки.
- [CONTRACT.md](CONTRACT.md) — формат автономного пакета, интерфейс приложения и совместимость.
- [manifest.json](manifest.json) — честное состояние пакета; все уровни пока draft.
- [legacy_inventory.json](legacy_inventory.json) — полный поэлементный реестр 248 блоков V1, их целей, зависимостей, банков и статуса переноса. Crosswalk на атомарные V2 outcomes пока не заполнен.
- [outcomes.json](outcomes.json) — 371 атомарных draft outcomes для всех шести уровней. Требуется экспертная сверка дескрипторов, зависимостей и будущих оценочных заданий.
- [legacy_crosswalk.json](legacy_crosswalk.json) — предварительное тематическое соответствие всех 248 старых блоков группам V2; не доказывает освоение навыков.
- [baseline.json](baseline.json) — проверенный снимок V1 на коммите 0cd6027920f8c9a4e7137c2874a1eec600faa9b2.
- [ROADMAP.md](ROADMAP.md) — единая очередь работ, критерии приёмки, инструкция продолжения.
- [validate.py](validate.py) — независимый структурный контроль; не требует ai_tutor, LLM, БД или macOS.

`python3 course/validate.py` проверяет черновик; `python3 course/validate.py --release` обязан завершаться ошибкой до заполнения материалов, оценивания и доказательств всех release gates. `python3 -m unittest discover -s course/tests -v` — тесты валидатора.

V1 остаётся рабочим экспериментальным маршрутом. Никакого автоматического переноса старых completion в mastery или CEFR. Не подключать draft V2 как основной курс. Не менять приложение только ради подготовки контента. После завершения пакет можно распространять отдельно от клиента и проверять без модели. Реальный релиз требует внешней методической проверки и эмпирической валидации, а не только зелёных тестов.
- [outcome_policy.json](outcome_policy.json) — условия, методы независимой проверки, типы evidence и предварительные связи со шкалами CEFR для каждой из 371 целей. Рекомендуемые зависимости не являются жёсткими prerequisites; экспертная сверка ещё pending.

## Материалы draft.2

В `content/<level>/grammar/` находятся 35 новых обзорных грамматических модулей по всем группам A0–C1, с объяснениями по-русски, примерами, контрастами, типичными ошибками и 124 прежними карточками как черновыми reference. Это групповые обзоры, не полный поатомный урок. Не отмечать атомарные outcomes как covered до добавления самостоятельных материалов и проверок. Все материалы перечислены в manifest с SHA-256, review_status=draft.

## Автономный reader

`python3 course/reader.py --allow-draft coverage` — полный инвентарь по уровню и направлению; `python3 course/reader.py --allow-draft materials --level B1` — доступные модули; `python3 course/reader.py --allow-draft show material.en.a0.grammar.01.overview` — публичные шаги объяснения. Можно скопировать только каталог course/ в другое место. Python 3.9+ (stdlib), без установки ai_tutor. Без `--allow-draft` черновик не открывается. Пока поддерживается только explanation schema; упражнения, assessment, аудио и migration schemas остаются pending. Отчёт отдельно считает групповые материалы и прямое покрытие атомарных целей.

## Grammar units draft.3

134 индивидуальных грамматических units (A0–C1), каждый содержит отдельное объяснение, пример, типичную ошибку, controlled, transfer и retention practice. 402 текстовых задания; эталонные ответы/критерии вынесены в `scoring/grammar/`. `reader.py --allow-draft tasks material.en.a0.grammar.01.o01.unit` показывает только условия. `python3 course/compile_grammar.py --check` сверяет с исходниками `authoring/grammar/`. Это первая поцелeвая редакция, не завершение grammar curriculum: требуется расширение вариантов и поднавыков, отдельная рецептивная и устная практика, независимые формы, рецензия и калибровка. Локальные файлы scoring и authoring доступны владельцу устройства, поэтому это логическое разделение, не защита экзамена от намеренного чтения файлов.

## Recognition draft.4

Добавлено 134 самостоятельных задания выбора из двух вариантов (распознавание смысла/формы) по всем grammar outcomes. Публичный `content/grammar_recognition.json`, отдельные ключи `scoring/grammar_recognition.json`, reader объединяет задания при `tasks`. Всего 536 письменных заданий: 134 recognition, 402 controlled/transfer/retention. Выбор ответа на controlled этапе также выдаётся как recognition candidate; не засчитывать его в production. Нужны больше вариантов, проверка всех поднавыков и отдельная независимая аттестация. 20 тестов и compiler --check версии draft.3 реально прошли в [CI](https://github.com/MSNZT/-ai-tutor/actions/runs/48656216122); результат draft.4 проверяется отдельно.

## Lexical seeds draft.5

57/57 lexical outcomes now have draft units, 335 sense/phrase records (including numbers 0–100), 711 text tasks. `python3 course/reader.py --allow-draft lexical-inventory` reports record counts, not unique words. Teaching cards and scoring keys are separate. See [LEXICAL_STANDARD.md](LEXICAL_STANDARD.md), [authoring/lexis](authoring/lexis), and `content/<level>/lexis/`. Corpus records not embedded. Legacy candidates are inventory only, not mastered or reviewed. No real CEFR certification.

Optional offline candidate preparation: `python3 course/lexical_candidates.py --tsv data/lexicon_sources/EFLLex.tsv --level B1 --limit 500 --output /tmp/efllex-b1-candidates.json`. Source-derived outputs remain outside course/. No external data needed for existing draft lessons or tests.

## Draft.6

`python3 course/compile_lexis.py --check` verifies reproducibility of the 57 lexical units and scoring files from authoring sources. Fixed number recognition prompts so digits are not shown; added 26-letter name reference with IPA variants (not reviewed audio), clarified half past. Candidate queue CI passed (run 48658573483, 29 tests). Draft.6 CI adds lexical compiler and numeric leakage check; confirm result separately.

## Communication skills draft.7

123 skill cases across reading (31), writing (20), speaking (31), pragmatics (28), integration (13), with 246 linked prompts, original sources and separate criteria/role context. See [SKILLS_STANDARD.md](SKILLS_STANDARD.md). 5 cases await audio assets; speech cases require runtime. `reader.py --allow-draft tasks material.en.b1.speaking.01.o01.case` returns public tasks only. No transcript-only speaking score.

Use `python3 course/compile_skills.py --check` to verify all authored case, public stimulus and private scoring artifacts. In current draft only, omit `--check` to rebuild files after editing original sources; reviewed or revised files are not overwritten. Role policies and audio scripts are not provided by learner reader.

## Audio practice draft.8

57 audio units with 114 tasks: 77 hear, 29 say, 8 hear_say. 85 private clip scripts (131 segments), plus five older integrated scripts. `reader.py --allow-draft tasks material.en.a0.listening.01.o01.audio` returns prompts and clip IDs, never recording transcripts or criteria. See [AUDIO_STANDARD.md](AUDIO_STANDARD.md). No actual recordings are shipped; speech runtime/verified audio required.

`python3 course/compile_audio.py --check` reproduces audio units and private keys. `python3 course/audio_assets.py queue --output /tmp/tutor-recording-queue.json` exports 90 private recording jobs. See AUDIO_STANDARD.md for WAV verification and human review contract. No recordings have been produced or reviewed in this revision.

## Assessment draft.9

12 independent diagnostic draft forms (A/B per level), 108 tasks / 108 sampled outcomes across all nine domains; 263 outcomes still lack an exam item. 18 new recording scripts, 15 role policies. Public forms in assessments/, separate examiner keys in scoring/assessment/. No calibrated scores, real audio or level certification. See [ASSESSMENT_STANDARD.md](ASSESSMENT_STANDARD.md).

Use `python3 course/compile_assessment.py --check` to reproduce diagnostic forms. `assessment.AssessmentPackage(..., allow_draft=True)` exposes a separate catalog, sequenced task protocol, private examiner role and provisional observation report. Session revision/hash pinned; caller must supply exposure history and real artifact hashes/review, not yet connected to a persistent trusted store. No level awarded.

Draft.9 recording queue now has 108 jobs including 18 exam-only clips. Assessment reports are available only after all nine tasks are submitted. Keep practice and exam recordings separate.

Offline TTS decision: no mandatory human recordings. `audio_render.py` creates versioned, cached candidate WAVs via a neutral callback. From repo root `uv run python scripts/render_course_audio.py --output data/course_audio --list` or `--clip <id>`; actual Mac adapter requires cached VoxCPM2 and local reference WAVs. `--all` is explicit. Candidates require listening review and cannot overwrite reviewed index entries. See AUDIO_STANDARD.md.

`assessment_store.AssessmentStore` adds local SQLite persistence for draft diagnostics, profile isolation, resume/abandon/history, exposure history, actual content-addressed artifact bytes and explicit storage consent. Database stays outside course package. No app or LLM import, no automatic level promotion.

## Draft.10 lexical expansion
265 additional sense records, 600 total (including 101 numbers), 1225 lexical practice prompts. 590 distinct case-insensitive expressions including numbers; not a certified vocabulary count. Per-sense receptive-first and explicit inflected scoring reference. No new assessment items. Course version bumped; existing draft exam sessions and audio indexes remain pinned to their original version and must not silently migrate. No actual learner migration performed.

## Draft.11 checkpoints
263 supplementary diagnostic items across all levels, 122 grammar and 141 other domains. Combined with 108 existing form items, all 371 outcomes now have at least one draft independent item by inventory. 12 forms unchanged; none calibrated. `python3 course/compile_checkpoints.py --check`, `checkpoints.CheckpointPackage(..., allow_draft=True)` public tasks and trusted context/scorer methods. 31 added audio scripts (139 total planned, zero verified). Do not use item coverage as a proficiency claim.

## Practice planner draft.11
`learning.PracticeCourse` and `PracticeStore` add a separate local text-practice scheduler, per-sense lexical targets, one active attempt/resume, provisional observations, 24-hour minimum grammar delayed practice and 1/3/7/14/30-day repeat intervals. No independent mastery, no speech credit from text, no model integration. See [LEARNING_STANDARD.md](LEARNING_STANDARD.md).

Draft.12: 823 lexical records and 1660 lexical practice prompts, 223 new records across A0–C1; all still draft. No calibrated proficiency claim.

## Text grader draft.12
`grading.TextGrader` connects private text practice scoring references with deterministic choice checks and provider-neutral structured free-response scoring. `grade_attempt` records provisional observations to PracticeStore and abstains without consuming attempt on provider failure. 25 draft benchmark probes, run locally with `uv run python scripts/evaluate_course_grading.py --model gemma-12b-q4 --output /tmp/course-grade.json`. No actual Mac inference tested here. See [GRADING_STANDARD.md](GRADING_STANDARD.md).

Draft.13: 67 original contextual V1 expressions reused in V2 with manual goal mappings; 890 lexical records and 1792 lexical practice prompts. Crosswalk records material provenance, not learner-state equivalence.

Draft.13 corpus authoring: `python3 course/corpus_workspace.py --lexicon data/learning_lexicon.db --dictionary data/dictionary.db --per-level 500 --output /tmp/course-corpus-queue.json` prepares a separate queue; `uv run python scripts/author_course_corpus.py --queue /tmp/course-corpus-queue.json --output /tmp/course-corpus-drafts.json --limit 20` generates and screens a bounded batch offline. Repeat with same output/model to resume. No automatic publication or course coverage credit; see LEXICAL_STANDARD.md for provenance, license and review limits.

## Draft.14 A0 grammar depth

All 16 A0 grammar outcomes now have form and contrast explanations, an additional example and two new context/contrast tasks. Six practice stages including recognition; retention remains delayed by at least 24 hours after application. 32 new tasks, 568 grammar prompts and 2,720 total practice prompts. A1–C1 unchanged. Draft only; no new exam or reviewed evidence. Existing draft profile stores remain pinned; no automatic migration.

Draft.15 grading: real draft.13 Gemma run 21/25, 19/23 model, zero invalid formats. Nine authored task-specific scoring criteria, scoped single-word lexical evidence guard, 36 total benchmark probes. No new learner material, no real draft.15 inference. Version bumped for changed private scoring hashes. See GRADING_STANDARD.md.

## Draft.16 A1 grammar depth

Expanded all 26 A1 grammar outcomes with two additional teaching steps, one additional example, contrast repair and practical application, plus separate authored scoring criteria for each of the 52 new tasks. A0 and A1 now each use six practice stages including recognition; A2–C1 retain four. 620 grammar prompts and 2,772 total practice prompts. Original prompts and IDs retained. Draft content only; no new verified learning evidence. Version bumped; existing draft learner stores remain pinned.

Draft.17: all 26 A2 grammar outcomes expanded with form/contrast explanations, another example, 52 new contextual tasks and private rubrics. A0–A2 now expanded, 672 grammar prompts / 2,824 total practice prompts. B1–C1 remain initial draft. No new reviewed evidence or change to V1. Draft stores remain version pinned.

Draft.18: all 23 B1 grammar outcomes expanded with explicit form/meaning contrasts, another example, 46 additional contextual tasks with private criteria. A0–B1 expanded, 718 grammar prompts / 2,870 practice prompts. B2–C1 remain initial draft. No reviewed evidence or V1 changes.

Draft.19: expanded all 23 B2 grammar objectives, 46 additional practice tasks with private criteria, 46 teaching steps and 23 examples. A0–B2 expanded, 764 grammar prompts / 2,916 total practice prompts. C1 remains initial draft. No reviewed evidence or V1 changes.

Draft.20: expanded all 20 C1 grammar outcomes, 40 additional practice tasks with private criteria, 40 teaching steps, 20 examples. All 134 grammar outcomes A0–C1 now have six practice stages including recognition; 804 grammar prompts / 2,956 total practice prompts. This closes the planned first expansion pass, not reviewed proficiency coverage. No new validated evidence or V1 changes.

Draft.21: 271 additional original records, 537 new lexical tasks. {"a0":{"added":76,"taskAdded":152},"a1":{"added":102,"taskAdded":204},"a2":{"added":93,"taskAdded":181}}. Totals 1161 lexical records, 2329 lexical tasks, 3493 total practice prompts. Prior sense IDs preserved by appending; no external corpus imports. A0–A2 everyday life, home, transport, food, personal data, learning, services and irregular verbs; receptive-first colloquial reductions. No claim of complete vocabulary or validated evidence.

Draft.22: 321 additional original records, 601 new lexical tasks. {"b1":{"added":101,"taskAdded":194},"b2":{"added":113,"taskAdded":206},"c1":{"added":107,"taskAdded":201}}. Totals 1482 lexical records, 2930 lexical tasks, 4094 total practice prompts. Prior sense IDs preserved by appending; no external corpus imports. B1–C1 career, technology, society, academic argument, idioms, polysemy, register, regional forms and receptive colloquial expressions. This is expansion, not a complete or expert-reviewed vocabulary.

Draft.23: All 40 repeated case-insensitive forms explicitly classified ({"first":40,"distinct_sense":14,"same_meaning_revisit":6,"register_revisit":3,"contrast_revisit":10,"inflection_revisit":14}). 1,482 records, 1,435 distinct written expressions including numbers, 1,334 distinct non-number expressions. Separate author-draft links for same meaning, inflection, contrast/register revisit and distinct sense. Reader validates hash, complete coverage and prior reference; portable runtime can expose a profile-specific brief revisit/targeted extension only after latest unassisted positive recognition and production for the earlier target. No inherited credit, no skipped practice, no equivalence claim.

Draft.24: 42 new delayed grammar diagnostic prompts for every A0/A1 grammar outcome, distinct from practice and existing initial checks, with private criteria. Separate version/hash-pinned SQLite exposure ledger supports 134 existing initial grammar items (12 exam + 122 supplemental) and 42 delayed pairs, 7-day minimum from initial response completion, no completed-item replay, resume marked already exposed, abandon consumes exposure, isolated profiles, no stored response text. Exact prompt reuse checked; semantic independence, external exposure and evaluator calibration not established. No integration with general practice/other exam APIs yet; no mastery claim.

Draft.25: Extended delayed grammar diagnostics by 92 independent written contexts with individual private criteria for A2–C1. All 134 grammar outcomes now have an initial and a delayed item; 505 total diagnostic items across all domains (371 original + 134 delayed). Fixed draft.24 CI recognition index mismatch by reading hash-pinned public_path/public_sha256; compare exact normalized prompts against recognition, training, initial exams and checkpoints. No semantic independence or calibration claim; no spoken evidence. Ledger-only exposure guarantee, no automatic mastery, V1 unchanged.

Draft.26: 55 new authored delayed lexical thematic checks (of 57 lexical outcomes), with individual private criteria. Two existing initial checks require real listening audio (A2 reductions, B1 reductions), deliberately excluded from written pairs rather than replacing audio with text. Shared TextDiagnostic and exposure ledger for 189 text pairs (134 grammar + 55 lexis); grammar-only API retained. Coverage reports delayed text separately. Total 560 diagnostic items. The lexical checks sample thematic skills, not every sense, and do not prove recall of every word; exact prompt comparison only, calibration and shared exposure with older exam APIs remain pending. No new release gate passed; V1 unchanged.

Draft.27: 51 authored independent delayed contexts (31 reading, 20 writing), covering every reading/writing atomic outcome, with fresh stimuli and private criteria. B2/C1 include extended original analytical passages, contrasting fictional sources, argument evaluation, formal writing and editing. Generalized shared TextDiagnostic to four written domains, 240 initial/delayed pairs total; 2 audio lexical outcomes remain blocked. Exact normalized stimulus and prompt reuse checks for reading/writing. Total 611 draft diagnostic items. Semantic independence, difficulty equivalence, real scoring, long-form learner performance and expert review remain unvalidated. No V1 changes.

Draft.28: 131 authored delayed contexts across all remaining outcomes ({"listening":29,"speaking":31,"phonology":28,"pragmatics":28,"integration":13,"lexis":2}). Modality counts {"hear":42,"hear_action":1,"say":20,"hear_say":3,"dialogue":37,"text":23,"hear_say_write":3,"dialogue_write":2}. All 371 atomic outcomes now have two draft diagnostic contexts (742 total); 49 new private recording jobs. Initial modality is preserved, including action, oral, dialogue+writing and audio+oral+written evidence. Existing text ledger covers only 240 pairs; new catalogue read-only, no speech evaluation, no verified audio, no automatic mastery. All scripts and interlocutor roles separated from public prompts and rubrics. Exact context/script reuse checks, not semantic independence or calibrated equivalence. No release gates promoted.

Draft.29: Corrected three exact script collisions found by draft.28 validation and comparison against initial/training audio, updated audio queue regression totals from 139 to 188. Routed the additional 23 written pairs through the existing TextDiagnostic/ExposureStore, preserving narrow GrammarDiagnostic/LexicalDiagnostic/ReadingWritingDiagnostic interfaces. 263 written pairs across all domains; 108 non-text pairs explicitly blocked from this text runtime. No changes to initial assets or existing task IDs, no automatic credit, no verified recordings.

Draft.30: 314 additional written lexical review contexts across all A0 senses (213 non-number, 101 numerical conversion tasks). New public bank and separate scorer references, manifest hashes and coverage validation. Initial tasks unchanged; after successful initial practice use unseen variant first, then alternate least-recently-presented productive contexts. Review failure/assistance resets spacing rather than replaying the entire initial lesson. Existing 1/3/7/14/30-day draft rule retained for now; no FSRS claim. All observations remain practice, not independent mastery. A1–C1 review variants still pending, numeric tasks not separate vocabulary breadth.

Draft.31: 255 new A1 review contexts covering every A1 sense, including 31 past-form and narrative targets with preserved canonical private references. A0+A1 now 569/1482 senses with additional written review contexts (including 101 numbers). First-review rotation and conservative grading unchanged. 4,663 initial+additional practice prompts; distinguish 4,094 original practice prompts from 569 optional scheduled-review variants. No verified learning gains or mastery.

Draft.32: 219 new A2 review contexts (205 productive and 14 receptive-only). A0–A2 now 788/1482 senses with additional written review contexts (including 101 numbers). Written recognition of reductions is not acoustic evidence and never requires active slang production. 4,882 initial+additional practice prompts: 4,094 original + 788 optional variants. Authoring-source/public consistency validation added. No verified learning gains or mastery.

Draft.33: Added cumulative session planner plan_session with fixed caller-provided session start, profile-isolated presentation and introduction counts, configurable review/new-target budgets, earliest due first across current and earlier levels, resume priority, continuation of already introduced current-level practice after new-target budget, and no new earlier-level introductions. Added due timestamps for retry, delayed and scheduled actions. Recent failed additional review prevents brief lexical revisit shortcut. Defaults 12 review presentations and 6 new targets per session, draft engineering choices, not validated learner optimum. Existing plan interface unchanged. No real FSRS implementation, no automatic mastery, no app wiring.

Draft.32 CI 48686105595 failed because a runtime authoring-source check required authoring files omitted from standalone test packages. Moved source consistency to an explicit build-time test; runtime validation remains based on manifest-pinned public and private banks. No content/learner version change, no new evidence or release gate.

Draft.34: 222 new B1 review contexts (204 productive and 18 receptive-only). A0–B1 now 1,010/1,482 senses with additional written review contexts (including 101 numbers). Workplace, travel, money, news, environment, phrasal verbs, register and colloquial comprehension. 5,104 original+review practice prompts. No mastery or acoustic evidence claim.

Draft.35: 244 new B2 review contexts (210 productive and 34 receptive-only). A0–B2 now 1,254/1,482 senses with additional written review contexts (including 101 numbers). Academic and technical vocabulary, distinct senses, regional vocabulary, pragmatic reactions and idioms. 5,348 original+review practice prompts. No mastery or acoustic evidence claim.

Draft.36: 228 new C1 review contexts (203 productive and 25 receptive-only). All 1,482 existing lexical sense/expression records now have additional written review contexts (including 101 numbers). Academic argument, research methods, policy, professional collocations, polysemy, false friends, figurative language, register and pragmatics. 5,576 original+review practice prompts (4,094+1,482). This completes contextual rotation coverage of the current inventory, not lexical syllabus breadth, expert review or mastery.

Draft.37: 23 A0–A2 reading/writing cases expanded with individual teaching guidance and a third unassisted practice transfer task with a distinct source/scenario and private criteria. Original two tasks and IDs retained. 5,599 practice prompts including 1,482 lexical review variants (4,117 base + 1,482 optional). No expert review, difficulty equivalence or mastery claim.

Draft.38: 28 B1–C1 reading/writing cases expanded with individual teaching guidance and a third unassisted practice transfer task with a distinct source/scenario and private criteria. All 51 reading/writing outcomes now have three practice tasks each. B2/C1 include new extended texts about education and archival interpretation, literary inference, evidence comparison, genre/register adaptation, formal reports and essays. 5,627 total practice prompts (4,145 base + 1,482 optional lexical review variants). Original IDs and diagnostic banks unchanged. No expert review, difficulty equivalence or mastery claim.

Draft.39: 30 A0–A2 speaking/pragmatics cases expanded with individual teaching guidance and a third fresh practice context (18 real-speech role tasks, 12 text tasks). Task-local private roles separate from criteria and public stimuli. Natural response and repair strategies, no forced verbatim repeats, no answer leakage by design. 5,657 total practice prompts. Speech remains blocked in text grader; no voice runtime, acoustic assessment or expert review claim.

Draft.40: 29 B1–C1 speaking/pragmatics cases expanded (21 real-speech role tasks and 8 text tasks). All 59 speaking/pragmatics outcomes now have three practice contexts/tasks with individual teaching guidance and new task-specific roles/criteria. Natural conversation, negotiation, discourse management, evidence-preserving mediation, register and counterargument. 5,686 total practice prompts (4,204 base + 1,482 optional lexical review). No voice runtime, acoustic assessment, expert review or mastery claim.

Draft.41: all 13 integration cases now have explicit task-specific teaching guidance on combining modalities, source fidelity, real dialogue outcomes and uncertainty. Six compatible cases receive a fresh independent-of-the-practice-context third practice task (three speech roles and three text tasks). Five audio-script cases and two speech-to-writing cases retain two linked tasks rather than misrepresent a single-mode third task as multimodal transfer. 5,692 practice prompts (4,210 base + 1,482 optional lexical review). Original IDs, initial task prompts, audio scripts and diagnostic banks unchanged. No reviewed audio, expert review, calibrated grading or mastery claim. No release gates promoted; V1 unchanged.

Draft.42: all 57 listening/phonology units (29 listening, 28 phonology) have individually authored teaching guidance with separate illustrative examples, task-specific listening strategies, boundaries on assistance, intelligibility-first correction and explicit acoustic abstention. Three practice prompts repaired: the A1 ending-recognition task no longer exposes target word spellings; the two B1 clarification tasks supply a learner-chosen reference before a fixed audio clarification. Original task IDs, modalities, scoring criteria, scripts, hashes of scorer files, recording queue and counts unchanged (114 audio-unit tasks; 188 total planned clips; 5,692 total practice prompts). No generated audio, acoustic validation, external expert review or release-gate promotion. No V1 changes.

Draft.42 follow-up (EDU-09/10): added UnifiedDiagnostic with all 371 initial/delayed pairs, preserving exact modality and public/private boundaries. UnifiedExposureStore shares the existing version/hash-pinned ExposureStore database (one active diagnostic per profile, 7-day delayed boundary, no replay), routes text normally and admits non-audio speech/dialogue only with declared local capabilities and actual bounded WAV, matching acoustic review, turn history and written response where required. Stores hashes and dimension ratings, not raw artifacts. Old text API cannot record non-text attempts; technical failures/abandonment consume exposure without credit. All playback-dependent tasks remain fail-closed until a verified asset adapter is implemented. Trusted caller/reviewer claims are not independently validated; synthetic fixture tests are protocol checks only. Full-form AssessmentStore remains separate, no cross-ledger freshness claim, no production or mastery promotion. No course-content or manifest version change; no V1 changes. Draft.42 CI 48692311697 passed; follow-up CI pending.

Draft.42 learner synthesis follow-up: LearnerModel reads minimal observation snapshots from PracticeStore and UnifiedExposureStore, preserves practice completion, per-sense target counts, independent and delayed diagnostic candidates, assistance/ungraded status, modality readiness and dimension ratings separately across 371 outcomes and all nine domains. No score aggregation, no auto-level or mastery promotion. A bounded next-action advisor prioritizes resuming active attempts and due practice, then ready delayed diagnostics and new independent checks after completed practice (explicit placement probes can precede training). Default diagnostic presentation budget 2 per session, configurable engineering choice, not validated optimum. Detects conflicting active attempts across stores; snapshots and recommendations are not atomic across DBs, full-form assessments remain separate. No raw responses, notes or recording data in profile snapshot. No V1 or content-version changes; CI pending.

Draft.42 unified full-form exam route: UnifiedExamStore uses the same version-pinned exposure, playback and modality evidence DB for the 12 existing forms (108 items). Start requires every modality ready and no previous item exposure; one active form per profile, sequential presentation and resumable attempts, explicit complete, no report/learner-profile credit before completion. Abandoned exposed items remain consumed and their ratings withheld; unpresented items remain available individually, form itself cannot be restarted. Form submissions reuse existing artifact validation including dimension ratings for written answers, no raw response storage. Planner resumes active exams, legacy text access through same DB cannot bypass lock, profile deletion removes form rows. Legacy separate AssessmentStore is retained for compatibility, not cross-ledger migration or freshness guarantee. No real assets or calibration, no CEFR award, no content version change. Prior CI 48694067523 passed; new CI pending.
