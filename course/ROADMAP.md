# RoadMAP / handoff — единый источник состояния

Последний baseline: 0cd6027920f8c9a4e7137c2874a1eec600faa9b2. Состояние: спецификация V2 draft; материал V1 не изменён. Не начинать следующий сеанс со случайного урока. Читай README, STANDARD, CONTRACT, standard.json, baseline.json, manifest.json. Обновляй этот файл и release gates в том же коммите, когда меняются учебные данные. Отмечай только реально выполненное, прикладывай команды/результаты тестов, ссылки на отчёты, blockers и следующий конкретный work item. Никогда не закрывай уровень на основании числа уроков или сгенерированных файлов.

| ID | Deliverable | State | Acceptance |
|---|---|---|---|
| EDU-01 | Стандарт и исходная матрица A0–C1, аудит, контракт, fail-closed gate | draft delivered | review scope; атомарные outcomes и точная crosswalk ещё EDU-02 |
| EDU-02 | Полная атомарная карта компетенций всех уровней | in progress | каждая группа раскрыта; шкала CEFR, условия, prerequisite, способ проверки, нет orphan |
| EDU-03 | Полный переносимый schema/loader и генератор отчёта покрытия | in progress | standalone tests, hash/path checks, fixtures, private assessment boundary, migrations |
| EDU-04 | Полная грамматика A0–C1 | in progress | каждая grammar outcome имеет смысл/форму/контрасты/ошибки/практику/проверку; expert review |
| EDU-05 | Полная лексическая программа | in progress | sense-level syllabus, тематическая/частотная приоритизация, receptive/productive, контексты, workload and retention; лицензии |
| EDU-06 | Разнообразные учебные задания всех уровней | in progress | новые контексты, независимые варианты, уровневые рубрики, no answer leakage/repetition, покрытие всех outcomes |
| EDU-07 | Полные reading/writing/speaking/mediation материалы | in progress | жанры, объём, диалоги без сценарного ответа, монологи, дискуссии, развёрнутое письмо |
| EDU-08 | Полные listening/phonology материалы | in progress | все уровни, лицензированные и проверенные аудио, реальные задания на слух, acoustic validation, no transcript-only scoring |
| EDU-09 | Независимые контрольные формы A0–C1 | in progress | отдельные задания, рубрики, реальные образцы ответов, калибровка порогов и альтернативные формы |
| EDU-10 | Модель ученика и педагогический runtime V2 | pending | evidence ledger, transfer/retention, adaptive pacing, no forced repetition, immutable version pinning, standalone tests |
| EDU-11 | Адаптеры существующего приложения | pending | offline Gemma, optional DeepSeek, voice/board, storage and migration; old course/profile unchanged; client swap contract |
| EDU-12 | Валидация преподавателем, реальными моделями, учениками | pending | все обязательные материалы reviewed, grading benchmark by level, real Mac speech, longitudinal pilot, limitations documented |
| EDU-13 | Production release A0–C1 | blocked | all level gates pass, independently verified evidence, reproducible packaged release, rollback, documented support policy |

## Правило масштаба
Сначала целиком проектировать матрицу A0–C1, а не один уровень без общей схемы. Затем работать вертикальными пакетами по зависимостям с полной приемкой каждого deliverable. Для каждого уровня хранить явные coverage gaps и не останавливаться на формальном перечислении тем. Допустимы частичные коммиты, но не выдавать их за завершённый курс. Не создавать фиктивные отзывы преподавателя, результаты реального Mac или экспериментов с учениками.

## Следующая работа
EDU-02 и EDU-03: разложить все 128 групп на атомарные outcomes, проверить каждую против CEFR/EAQUALS, сопоставить legacy IDs и содержимое, завершить schema и coverage checker. Затем подготовить материалы по всей утвержденной карте, а не подгонять карту под имеющиеся упражнения. До этого V2 не подключать как основной учебный маршрут.

## Known blockers
Педагогическая экспертиза и реальные данные учеников отсутствуют; текущий голосовой курс A0-only; фонетика экспериментальна; release gates V2 открыты, материалы V2 частичные; реальная интеграция и Mac тесты не проведены. Никакой сертификат CEFR не выдается.

## Проверка первого набора артефактов

Повторно прочитаны опубликованные JSON с GitHub: 128 уникальных групп, все 54 пары уровень/направление, 66 pending release gates. Сопоставлены все 248 V1 блоков с шестью банками: 1 580 задач, 15 отложенных аудиоблоков. Реестр `legacy_inventory.json` фиксирует каждую позицию без присвоения V2 mastery. Проверка структуры выполнена отдельно через чтение JSON; Python unittest и реальная интеграция в этой сессии не запускались.

## Уточнение EDU-02

Создан черновик 371 атомарных outcomes (A0: 57, A1: 66, A2: 62, B1: 61, B2: 62, C1: 63). Все 248 блоков V1 имеют предварительное тематическое соответствие группам V2. 16 групп не имеют прямого кандидата V1; даже наличие кандидата не означает полноценного покрытия. EDU-02 остаётся in progress: независимая сверка с конкретными шкалами CEFR, точные prerequisites, granular evidence и рецензия ещё не выполнены. Валидатор теперь включает outcomes и crosswalk: проверяет уникальность, родительские связи, покрытие групп, полный реестр V1 и блокирует release при непроверенных атомарных outcomes. Добавлены два теста негативных случаев. Полная схема материалов, настоящий evidence review и Python runtime tests всё ещё pending.

## Outcome policy

Для всех 371 целей добавлены условия по уровню, кандидаты шкал CEFR, способы независимой проверки и требуемые виды evidence. Рекомендуемая предшествующая подготовка отделена от hard prerequisites, чтобы не блокировать placement искусственной линейной цепочкой. Это предварительная привязка к шкалам, а не утверждение соответствия конкретным дескрипторам. Проверены официальные страницы Council of Europe и British Council/EAQUALS; подробная экспертная сверка ещё открыта. Валидатор контролирует полноту policy и отсутствие циклов hard prerequisites. Следующий deliverable — переносимый reader, структура материалов, coverage и тесты.

## Grammar draft.2

Добавлены 35 самостоятельных обзорных модулей для всех грамматических групп A0–C1, с новыми русскоязычными объяснениями, примерами и ошибками. В них перенесены 124 legacy reference cards. Группы связаны с manifest; atomic outcome IDs пока только кандидаты, упражнения и delayed/transfer evidence не заполнены. Ни один outcome и release gate не переведён в reviewed/validated. Следующий шаг: независимый loader и проверки содержимого, затем поатомное расширение, практика и экспертная рецензия.

## Independent reader and schema

Реализован standalone reader для explanation modules, проверка SHA-256, schema/index correspondence, двусторонних ссылок и отчёт по 54 level/domain парам. Добавлены проверки hash corruption, несовпадения payload, draft opt-in, переносимого чтения, отсутствия ложного atomic coverage. Материалы draft.2: 35 групповых overview, 0 атомарных целей с прямыми материалами и 0 аттестаций, 66 gates pending. Не считать EDU-03 завершённым: пока нет схем упражнений, audio assets, закрытых форм, migration, calibration и независимой проверки production. Следующий шаг — подготовить атомарные grammar units и задачи с раздельными публичным условием/ключом, затем распространить контракт на остальные направления.

## Grammar micro-units draft.3

EDU-04/06: 134/134 grammar outcomes имеют прямой черновой unit и три письменных задания (402): controlled, transfer, retention. Всего 169 материалов (35 overview + 134 units). 134 из 371 целей имеют прямой материал; 237 пока без прямого материала. Все 66 release gates pending, assessment count 0. Ключи отдельно, покрытие task IDs проверяется; compiler --check, расширенная schema и tests. Это не полная грамматика: часть целей объединяет несколько поднавыков, нужны разнообразные новые задачи, recognition, устная практика, реальное delayed evidence, independent forms, экспертная проверка. EDU-03/04/06 остаются in progress. Далее расширять полноценную практику и лексический syllabus, затем все остальные направления по матрице, не менять V1. CI результат проверять по run конкретного коммита, не утверждать успешность до фактического завершения.

## Grammar recognition draft.4

134 additional original recognition items cover all 134 grammar outcomes, with separate fixed-choice keys. 536 written tasks total; 134/371 outcomes have direct material. Draft.3 CI passed (20 tests, compiler and isolated validation, run 48656216122). Draft.4 expands tests to include key corruption and public leakage. All 66 release gates remain pending. Next: lexical course (sense-level and contextual, distinct reception/production), missing 237 direct outcomes, expanded grammar variant/subskill depth, independent assessment, audio and actual expert review. No learner mastery or release is claimed.

## Lexical draft.5

57 lexical outcomes now have direct draft units (335 records, including 101 number forms; 711 text tasks). Combined: 191/371 direct outcomes, 226 material files, 1,247 text tasks (536 grammar + 711 lexis); 180 direct outcomes still missing. V1 lexical inventory: 494 rows + 108 contextual rows, separately tracked candidates. Official EFLLex/Kaikki source pages checked, licenses recorded in LEXICAL_STANDARD.md; actual local databases not accessed. Need frequency/theme selection, verified dictionary sense linkage, more complete required syllabus, real audio and delayed variants, expert review and scheduler. EDU-05 is NOT done. Next: finish lexical candidate tooling, then reading/writing/speaking/pragmatics/integration and listening/phonology, independent assessments. Draft.4 CI verified 22 tests (run 48656971457). Draft.5 CI result to be checked after publish.

## Candidate queue

Added standalone EFLLex TSV candidate reader with per-band ranking, provenance/license/hash, exact-form candidate links, strict failure on malformed rows and four fixture tests. No actual corpus/dictionary snapshot in repository or verified local import, no automatic candidate promotion. The required lexical inventory still needs full sense/theme review and authored contexts, per-sense spaced variants and audio. Next content priority: reading/writing/speaking/pragmatics/integration for every level, then listening/phonology, assessment and lexical expansion in parallel with review. All 66 gates stay pending.

## Draft.6 lexical reproducibility and leakage repair

Fixed 101 number recognition prompts (digits previously visible), added written reference to all 26 letter names and clarified half past. No audio claim. New compile_lexis.py --check reconstructs units and scorer references, validates against hashes in CI. Draft.5 candidate queue passed 29 tests (run 48658573483). This change adds a 30th test, final CI to be verified. No changes to V1. Current direct coverage 191/371; 180 outcomes require materials. EDU-05 remains in progress: seed selection is small, authentic listening, delayed variants, productive breadth, exact CEFR descriptor review, sense-level dictionary verification and required inventory are missing.

Follow-up draft.6: CI run 48658985728 passed (30 tests, both compilers). Removed three explicit target leaks in production cues (half past, decision, assessment); added a regression check across every lexical production prompt. Exact-answer leakage check is not semantic quality review. Final run to be verified.

CI 48659192332 caught five additional leaked irregular past forms in Russian glosses. Teaching cards retain past forms; source now has separate production_cue_ru, compiler emits cue without the answer, and theme transfer no longer supplies the English targets. Full regression rerun required.

## Communication skill draft.7

123/123 current reading/writing/speaking/pragmatics/integration outcomes now have a first case and two linked prompts (246 total), 44 private role policies and 5 private audio scripts. Direct material inventory 314/371, 349 files, 1,493 practice prompts across grammar, lexis and skill cases; speech/audio prompts are not executable without runtime/assets. No independent assessment or validated outcome, all 66 gates pending. Draft.6 final run 48659440788 passed 31 tests. New schema/reader/scorer checks added; verify current CI. Next: audio/phonology authoring and actual audio pipeline, strengthen source genres, variants, lexical breadth, rubric anchors and independent assessments. EDU-07 is not done. No app changes.

Added reproducible compile_skills.py and CI check. Of 246 prompts, 148 are in text-only cases, 88 in interaction cases and 10 in cases awaiting audio; actual response modality counts are 151 text, 90 speech, 5 audio-to-text. Do not equate written follow-up in a speech case with standalone text availability. Full CI to verify on latest commit.

## Listening and phonology draft.8

57/57 remaining listening/phonology goals have initial draft audio units, 114 prompts (77 hear, 29 say, 8 hear_say), 85 private recording scripts with 131 segments. Five integrated scripts already exist, total 90 planned clips. Overall 371/371 atomic outcomes have direct draft materials; 406 material files, 1,607 practice prompts. No audio assets or speech scoring implementation, no independent assessments, no validated outcomes, all 66 release gates pending. Draft.7 final CI run 48662764526 passed 35 tests and all three compilers. New audio schema/reader/scorer checks added; verify current CI. EDU-08 audio/phonology remains in progress. Next: recording job export and verification, actual local recordings and reviewer checks, expanded vocabulary and content variants, calibrated assessments/pedagogical engine; V1 unchanged.

Added standalone compile_audio.py and CI reproducibility check. Private offline audio_assets.py queue/verify supports all 90 planned clips including 5 integrated cases, pinned script hashes, source/voice/review metadata and WAV integrity/silence/clipping checks. Four synthetic fixture tests; these do not test real speech or constitute review. No asset files committed, no new gates passed. Actual local VoxCPM2/human recordings and independent listening checks pending. All 371 atomic goals are now drafted, not validated. Next expand lexical breadth and independent assessment forms and rubric anchors; audio production/review and pedagogical runtime must be completed before release.

## Assessment draft.9

12 diagnostic forms (A/B per level), 108 tasks across all nine domains, 108 distinct atomic outcomes with direct assessment links; 263 still missing. 62 text, 16 hear, 13 say, 2 hear_say, 13 dialogue, 2 dialogue_write. 18 new recording scripts and 15 role policies. 1,607 practice prompts unchanged; no validated outcome or release gate. New validation rejects public leaks, missing keys and modality downgrades; previous draft.8 CI passed 43 tests (48664305222). Exact duplicate check is not semantic review; A/B not calibrated or equivalent. EDU-09 remains in progress; next examiner API, reproducible compilation and evidence protocol, then expansion/calibration, delayed forms, real audio and expert review. V1 unchanged.

Added standalone compile_assessment.py and AssessmentPackage diagnostic protocol, with draft opt-in, version pinning, sequential submission, explicit exposure/assistance/technical interruption, modality evidence hashes, separate role API and provisional report. No level promotion even for all-positive synthetic ratings; missing verified audio blocks audio items. Session persistence, authentic evidence verification, reviewer calibration and exposure history integration remain pending. Six protocol tests plus previous schema regression tests; confirm final CI. Next: connect exam audio scripts to recording queue, expand all 263 uncovered outcomes and alternate forms, calibrated rubrics and delayed evidence, lexical breadth. All 66 gates stay pending.

Draft.9 follow-up: exam-only audio scripts integrated into queue (108 total planned, 0 actual verified); diagnostic report withheld until form completion. Schema integration CI 48665680287 passed. Latest full compiler/protocol/queue run still to verify. No pedagogical validity claim. Next priority: expand assessment coverage for 263 missing atomic outcomes, additional variants and rubric anchors, persistent evidence ledger, lexical breadth and real audio. No V1 changes.

## Audio production decision
No mandatory pre-recorded human speech. Live teacher speech on demand; fixed listening/exam/prosody clips can use reviewed offline TTS, cached by script/model/voice/settings recipe. Authentic spontaneous recordings optional where necessary for construct validity or TTS quality. Added provider-neutral audio_render.py and optional Mac MLX VoxCPM2 adapter scripts/render_course_audio.py, separate multi-speaker rendering, cache integrity, pending review and protection against replacing reviewed index entries; four fixture tests. No actual local model/audio test, 0/108 reviewed audio assets. Keep course independent of app and V1 runtime unchanged. CI to verify. Next evidence ledger/persistent exposure and independent assessment expansion; 66 release gates pending.

## Persistent diagnostic attempts
Added standalone AssessmentStore SQLite protocol with atomic one-active-attempt-per-profile, restart/resume, conservative form exposure (including abandonment), present-before-submit, profile-scoped artifact hashes checked against actual local bytes and again at reporting, explicit artifact consent and profile deletion. Five fixture tests. No trusted external exposure history or semantic/acoustic verification, no real learner data or app integration. This is a foundation for EDU-10, not the full learning evidence ledger, adaptive scheduling or mastery implementation. Assessment coverage still 108/371; 263 direct objectives missing. All gates pending. Verify CI. Next expand item bank and lexical inventory; implement practice evidence ledger and adaptive scheduling with actual modality and delayed evidence.

## Draft.10 lexical expansion
265 additional original records: {"A0":{"senses":193,"tasks":397,"productive":193,"receptive":0},"A1":{"senses":91,"tasks":191,"productive":91,"receptive":0},"A2":{"senses":78,"tasks":158,"productive":71,"receptive":7},"B1":{"senses":77,"tasks":155,"productive":69,"receptive":8},"B2":{"senses":85,"tasks":171,"productive":76,"receptive":9},"C1":{"senses":76,"tasks":153,"productive":68,"receptive":8}}; totals {"senses":600,"tasks":1225,"productive":568,"receptive":32}. 101 number records included, 590 distinct expressions including numbers. All 57 lexical outcomes retain units and stable prior sense IDs; 56 expanded units, explicit receptive-first overrides and inflected answer refs. Overall practice prompts 2121. 108/371 direct assessment outcomes unchanged. Version 2.0.0-draft.10; old draft sessions/indexes fail closed until explicit migration. Audio adapter CI 48666872166 and assessment store CI 48667073473 passed; actual Mac TTS and real learner evidence still absent. Final compiler/test run to verify. No release gates promoted. Next expand lexical breadth (still small) and independent item bank (263 goals missing), build practice evidence ledger/adaptive engine and real audio review. V1 unchanged.

Draft.10 validation 48667914038: all five compilers reproducible, 60/61 tests passed; candidate test expected two exact-form address matches but new A0 postal-address record correctly yields three. Updated fixture to assert all three specific IDs, not semantic equivalence. Cross-level equivalent-sense reconciliation remains pending. Rerun CI before reporting success.

## Draft.11 supplementary diagnostics
263 additional authored checkpoints: A0 39, A1 48, A2 44, B1 43, B2 44, C1 45. 122 grammar, 141 other domains. Existing 108 form items + 263 checkpoints = 371/371 atomic outcomes with at least one separate diagnostic item; formal form coverage remains 108/371. 201 text, 26 hear, 1 hear_action, 4 hear_say variants, 24 dialogue, 7 say. 31 extra audio scripts, 139 planned total, 0 verified. 12 forms and 2,121 practice prompts unchanged. Separate public/private bank, validator, reader counts, compiler, queue integration and five tests. One item per objective is not adequate assessment; some items only sample a portion of multi-construct goals. No semantic novelty/difficulty/expert review, calibrated grading or delayed independent variants. No level awarded or release gate promoted. Draft.10 final CI 48668098559 passed 61 tests. Draft.11 CI pending; no V1 changes. Next create more variants, actual evidence-based practice and delayed scheduling, expand lexical breadth, review content.

Draft.11 checkpoint integration CI 48669971742 passed (66 tests expected; verify final run). Added PracticeCourse/PracticeStore independent text-only scheduler and durable practice history: one-sense teaching, sequential practice, cooldown for failed/assisted responses, 24h delayed grammar task, scheduled 1/3/7/14/30-day reviews, profile/version isolation and resume. Six fixture tests. Draft intervals not calibrated; repeated prompts never count as independent evidence. Actual voice runtime, independent checkpoint attempts and exposure ledger, FSRS integration/validation, more unseen variants, lexical breadth and pedagogy remain open. No V1 changes, no release gates passed. Verify final CI.

## Draft.12 lexical expansion
{"A0":{"added":32,"senses":225,"tasks":461},"A1":{"added":42,"senses":133,"tasks":275},"A2":{"added":38,"senses":116,"tasks":232},"B1":{"added":35,"senses":112,"tasks":223},"B2":{"added":38,"senses":123,"tasks":243},"C1":{"added":38,"senses":114,"tasks":226}}; 223 new lexical records, 823 total, 1660 lexical tasks, 2556 total practice prompts. 806 distinct expressions including 101 number entries. Prior draft IDs preserved, version bumped; no automatic learner DB/index migration. Draft.11 final CI 48670484566 passed 72 tests. Draft.12 CI pending. No new release gate, no V1 changes.

Draft.12 lexical CI 48671811757 passed. Added standalone text grading with deterministic recognition, structured provider callback, separate correctness vs target evidence, exact learner-quote checks, conservative abstention and short corrective feedback, connected to PracticeStore without consuming attempts on infrastructure errors. 25 authored draft benchmark cases and optional local MLX evaluation adapter; six fixture tests, no actual local inference/expert rating. No voice/assessment grading or calibrated mastery, 66 gates pending. Verify CI. Next expand content and independent delayed item variants, run real-model probes, connect voice and evidence ledger; V1 unchanged.

Aligned grading benchmark default/command with current Config.MODELS key gemma-12b-q4 (not obsolete gemma). Local MLX adapter remains unexecuted here.

## Draft.13 original legacy contextual reuse
{"A0":{"added":13,"senses":238,"tasks":487},"A1":{"added":20,"senses":153,"tasks":315},"A2":{"added":10,"senses":126,"tasks":252},"B1":{"added":9,"senses":121,"tasks":241},"B2":{"added":8,"senses":131,"tasks":258},"C1":{"added":7,"senses":121,"tasks":239}}; 67 manually mapped original V1 contextual records, 890 total, 1792 lexical tasks, 2688 total practice prompts. Crosswalk retained. Version bumped; no automatic migration. Draft.12 final CI 48672395408 passed 78 tests. Draft.13 CI pending. No new release gate, no V1 changes.

Draft.13: standalone read-only corpus_workspace.py connects existing local V1 EFLLex and Wiktionary indexes without app imports. Bounded A1–C1 candidate queue with mutually assigned heuristic bands, actual dictionary POS matching, original V2 exact-form links, allowed goal list, provenance and source SHA-256. Three synthetic tests; no actual local source DB access, no corpus records counted as course material, no new gates passed. Next batch draft generation and review workflow. V1 unchanged.

Draft.13 CI 48673926771 reproduced all six compilers but two numerical tests assumed the entire numbers/letters unit contained only numeral senses. Now filter by POS number, preserving checks for all 101 numeric values and absence of digit leaks while allowing double five as a separate phrase. Re-run CI.

Draft.13 batch corpus authoring: provider-neutral generation and model screen, explicit dictionary sense and goal references, three distinct contexts, local cloze generation, atomic single-writer resumable external JSON, bounded batch, pinned queue and provider identity, optional local MLX adapter. Four synthetic tests. Actual Mac corpus/model generation, independent human review and portable reviewed supplement reader/admission policy still pending. No new corpus-derived cards counted, no gates passed. Next review/admit high-quality corpus drafts separately, expand grammar practice variants and delayed independent evidence. V1 unchanged. Verify final CI.
