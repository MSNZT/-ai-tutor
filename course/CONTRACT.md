# Course Package Contract 1 — граница курса и приложения

Статус: проект контракта. Course — данные и независимые проверки, приложение — исполнитель, UI — отображение. Один репозиторий сейчас, отдельный пакет/репозиторий возможен без смены идентификаторов. Не импортировать ai_tutor, SwiftUI, MLX, Whisper, TTS, sqlite storage или DeepSeek SDK из course/. Данные в UTF-8 JSON, относительные пути, локальные медиа. Нет сетевого требования при runtime. Публичный пакет не содержит данных учеников, приватных ключей аттестации или закрытых лицензий.

## Layout (целевой)
```
course/
  standard.json          # требования
  manifest.json          # версия, индексы, readiness
  content/<level>/       # объяснения, задания, словарные смыслы
  assessments/<level>/   # закрытые контрольные формы (отдельный доступ/сборка)
  assets/                # разрешённые аудио, изображения, тексты
  rubrics/               # версионированные рубрики
  evidence/              # отчёты проверки, без персональных данных
  migrations/            # mapping IDs/revisions
  validate.py
```

## Model
Manifest: course_id, schema_version, version (SemVer), status draft/beta/released, standard path, materials[], assessments[], assets[], release_gates per level. Standard: stable requirement IDs, level/domain, statement, source_basis, status, materials[], assessments[]. Группы требований разбиваются на атомарные outcomes без потери связей. IDs не переиспользуются; ревизии immutable в опубликованном артефакте. Старые ID alias/map явно: equivalent, split, merged, retired, incompatible. Нельзя переносить mastery при split/changed requirements автоматически.

Material index entry: id, path, sha256, objective_ids, kind (explanation/practice/transfer/retention/lexical/audio/text/dialogue), revision, review_status. Material content: id, revision, kind, objective_ids, language, prerequisites, instructions, steps; каждый step имеет тип и данные, без UI layout/API вызовов. Explanation steps: meaning/form/example/contrast/pitfall/register/check. Exercise: id/revision, modality, instructions, stimulus refs, response spec, scoring spec (fixed/rubric), hints, feedback variants, target outcome IDs, evidence kind, permitted assistance. Lexical entry: sense ID, lemma, POS, meaning, context, register, collocations, pronunciation, sources/license. Asset index: id/path/sha256/media_type/license/source, transcript and review evidence when applicable. Assessment index: id, path, sha256, objective_ids, level, form_id, modality, rubric_version, review_status; unseen vs practice separated; private scoring keys not passed to learner client/teacher during examination. Local solo installation cannot prevent deliberate file inspection; don't call it secure certification.

## Adapter protocol (implementation pending)
Pure course loader returns manifest, objectives, materials, tasks, assets, rubrics; validates version/hash and capabilities. Client consumes neutral teaching steps; renderer selects SwiftUI/CLI/Web presentation, audio adapter plays approved assets or TTS, STT adapter supplies transcript/confidence plus original audio reference where permitted. LLM teacher receives only relevant verified lesson context, can propose explanations/questions/feedback and candidate practice; policy validates and routes. LLM cannot change requirements, scores or release state directly. Assessment adapter returns observations with source and uncertainty; deterministic policy advances based on evidence. Storage adapter persists profile and immutable evidence; course package never writes application DB. Scheduler and assessment policy should be pure domain services with ports for time, persistence, audio and model. Keep provider independence.

## Compatibility
Versioned schema and course revisions pinned to sessions and observations. Minor updates additive; major breaking changes require explicit migration, rollback and old-package access. Reject unknown required capabilities rather than silently marking goals mastered. Rebuild derived progress from evidence; preserve V1 progress as legacy activity, not V2 evidence. No automatic migration of old answers to new assessments. CI validates package independently; then app adapter contract tests and macOS/offline end-to-end tests. A future client replacement must pass the same contract tests and need not change course content.

## Validation
validate.py is an initial fail-closed structural gate, not a full JSON Schema/assessment engine. It checks manifest IDs/references, levels/domains, nonempty release evidence, referenced payload paths/hashes, and refuses release with unresolved goals or gates. It cannot certify truth/quality of evidence. Full schema, artifact verification, review signatures, migration tests and calibration remain roadmap items.
## Реализованный read-only subset (draft.2)

`reader.CoursePackage` выполняет валидацию и открывает пакет без приложения; draft требует явного opt-in. `metadata`, `outcomes`, `outcome`, `list_materials`, `material`, `coverage` — стабильный начальный Python интерфейс, не runtime планировщик. Материал explanation строго проверяется на совпадение ID/revision/kind/links с индексом, язык, шаги, кандидаты и SHA-256. Публичный payload содержит только шаги объяснения, не reference cards или будущие закрытые ключи. Другие material kinds пока отклоняются: их формат необходимо реализовать отдельно. Это не готовая граница private assessment, не доказательство переносимости production course.

## Grammar units draft.3

Новый kind grammar_unit: ровно один atomic grammar outcome; steps и public tasks раздельны, `list_tasks` возвращает allowlist полей (id, phase, format, modality, prompt, assistance, evidence_candidate). Scoring index в manifest связывает отдельные файлы по SHA-256 и уровню; каждый task ID имеет ровно один reference/rubric record с revision и outcome. Никаких точных баллов или признания mastery по одному эталону. Оценивание, scheduler и unseen assessment остаются отдельными компонентами. Draft compiler воспроизводит public units и scoring из authoring; проверка запускается в CI. При изменении опубликованных материалов нужен revision/migration, compiler не перезаписывает reviewed/revised units.

## Recognition bank (draft.4)

Manifest `grammar_recognition` contains public/key paths and SHA-256. Bank has one text choice item per grammar unit, unique IDs, two options, separate correct_index (zero-based). Reader exposes options but not keys. Choice evidence is recognition only. Runtime must randomize option display order and preserve original index mapping (not implemented here). Do not treat authored recognition items as unseen exams. Current recognition bank is authored directly, not generated by compile_grammar.py.

## Lexical units (draft.5)

`lexical_unit` targets one atomic lexis outcome; public `senses` have stable IDs, expression, meaning_ru, pos, example, register, region, learning_target, pronunciation_status, provenance. Public `tasks` link one sense or null for theme transfer, with evidence_candidate recognition/controlled_production/novel_transfer. Private `lexical_scoring` files hashed by level and linked bijectively to task IDs; learner reader separates teaching cards from tasks and never exposes keys. No production task for receptive_first sense; transfer may only measure actual evidence. Actual runtime must avoid sending teaching payload while testing, track answer ambiguity and assistance, and schedule unseen delayed variants. Format is initial subset, not a fully validated vocabulary course.

## Skill cases draft.7

`skill_case` has one atomic outcome, public stimulus, teaching strategy, domain, context_kind, two sequential task prompts with modality and availability. `skill_scoring` per level: key per task and private context per interlocutor/audio case; SHA-256, revision and references validated. `text_ready`, `requires_speech_runtime`, `awaiting_audio_asset` are execution prerequisites, not mastery. Do not downgrade speech to text or reveal audio transcripts for listening credit. Teacher and scorer roles must be isolated during assessment; the local files are not secure exam storage. No independent form, runtime, audio assets or scoring calibration yet.

## Audio units draft.8

`audio_unit` targets one atomic listening/phonology goal, with two public prompts, stable clip IDs when input is required, requirements and evidence modality. Private `audio_scoring` files hash-indexed by level contain criteria and recording scripts, one per clip with ordered speaker/text/direction segments. `hear`, `say`, `hear_say` must preserve real input/output modality. `awaiting_reviewed_audio` and `requires_speech_runtime` are draft blockers; no transcript substitution, no synthetic waveform or STT alone as acoustic proficiency. Keep reviewer and recording tools separate from learner reader.

## Assessment draft.9

Manifest assessments entries pin diagnostic_form public payload, level/variant, revision and sampled objective IDs; separate assessment_scoring entries pin private keys, dimensions, scripts and role facts. `exam.*` IDs are separate from practice `task.*`. No direct form-to-mastery mapping. Draft assessment requires independent evidence, not completion; no level promotion or passing threshold. Public availability is explicit; audio and speech need real assets/runtime. A/B equivalence is unverified. Local separation is not tamper-proof exam security.

## Supplementary checkpoint bank draft.11
Six `checkpoint_banks` entries (level, path, sha256, scoring_path, scoring_sha256) hold a single draft checkpoint for every atomic outcome without a formal diagnostic form link. Public stable checkpoint IDs and revision, outcome/domain, prompt/stimulus, required evidence and availability; scorer keys and private role/script separate. `hear_action` requires actual action_response; `hear_say_write` requires speech and written responses. These are not added to the formal assessments reverse links; `reader.coverage` reports separate counts and union. No release criteria pass. Source changes compile with `compile_checkpoints.py`; release versioning and migration still pending.

Draft.43 preliminary finish: added FINISH.md separating explicit experimental A0 personal pilot (real audio, app adapter, actual responses, grading, offline and migration checks) from complete reviewed A0–C1 release. Added a narrow explicit copy-only SQLite migration draft.42 -> draft.43 for unified CourseSession DBs: requires exact manifest equivalence except navigation/version, identical content/scoring/assessment and core data files, original manifest pin, no active attempts, SQLite integrity; original unchanged, destination not overwritten. No general cross-revision equivalence or legacy merge. Three synthetic tests, not actual learner migration. No release gate promotion.

Draft.44 explicit copy-only additive migration: migration_43_44.py checks both packages, unchanged nonlexical manifest/data, exact old lexical sense/task/scorer/review records and relative order, append-only new A1 senses and matching keys/reviews. Reuses historical snapshot publication with source pin, no active attempts, SQLite integrity and no overwrite. New senses receive no inherited credit. Synthetic prior-package fixture checks preservation and rejection of changed trajectory. Actual historical package migration not run here. Audio indexes are still version-pinned; no automatic audio repin. Previous full presentation CI 48792842728 passed.
