# English A0: authored text course, first release

## Scope

The existing curriculum, profile IDs, database schema, lesson IDs and pilot task IDs are unchanged. The English A0 objective bank now covers all 15 text-capable blocks of the existing 18-block map. It contains 34 objectives and 136 authored task variants (68 recognition, 68 independent written production). The shortest no-error route requires 102 successful answers (one recognition and two different production tasks per objective). The original first two units remain byte-equivalent as JSON objects, so previous pilot evidence is retained. The bank's evidence version remains 1 because the change is additive. Future incompatible edits to existing goals or tasks must use new evidence identities rather than silently reinterpret old results.

| Unit | Objectives |
| --- | ---: |
| Приветствия и вежливость | 4 |
| Знакомство | 2 |
| Числа и личные данные | 4 |
| Кто я и откуда | 2 |
| Личные местоимения и подлежащее | 2 |
| To be: am/is/are | 2 |
| To be: отрицание | 2 |
| To be: вопросы | 2 |
| Цвета и предметы | 2 |
| Артикли a/an | 2 |
| Множественное число | 2 |
| Короткая анкета | 2 |
| This/that | 2 |
| My/your/his/her | 2 |
| Первый мини-диалог (текстовая репетиция) | 2 |

The units include Russian explanations, English examples with meanings, register notes, recognition tasks, independent production, hints and authored feedback. The bank is a curated starting course, not an externally validated comprehensive CEFR assessment. The small number of variants tests selected examples of each skill, not every number, word or possible context. The final mini-dialogue is a text exercise, not a live multi-turn speaking assessment.

## Audio boundaries

`en.a0.t01` (alphabet and names), `en.a0.t02` (sounds and stress), and `en.a0.t04` (spoken tutor instructions) require audio evidence. With the English A0 pedagogy path active, navigation may bypass these blocks, but `lesson_progress` is not written for them. `LessonEngine.status()` lists `audio_deferred` separately; the A0 denominator remains 18. A fresh no-error text run ends at the first A1 block with 15/18 A0 blocks completed and 3 audio units unassessed. This is not a claim of A0 oral mastery. Turning off text deferral exposes the earliest unassessed audio unit again. Existing completion records are not overwritten or revalidated. An old pending audio exercise, if any, can be cancelled via the existing interface before continuing. There is no automatic conversion of legacy evidence into authored goal evidence.

## Normal local launch

Apply this patch over `ai-tutor-expanded-model-comparison.zip` from the project root. Close the app first. `bash scripts/desktop.sh` now selects the benchmarked Gemma 4 12B Instruct 4-bit (without QAT), compact-v2, guided decoding, orchestrator and pedagogy by default. Existing SwiftUI source is untouched. The desktop bridge passes the selected model into `Config` as well as the parser. Override model for latency testing using `AI_TUTOR_MODEL=qwen35-9b-q6 bash scripts/desktop.sh`. Run offline using `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 bash scripts/desktop.sh` if the weights are already cached. No new dependencies, model downloads, database migration or destructive data change is introduced by this patch.

For a new English A0 learner, create a separate profile if you want to test from the beginning. In Study, ask to start the current lesson and use the existing course exercise button. Ask questions normally; chat does not count as a graded exercise. Previously completed lessons stay completed. Existing legacy phase state is preserved; older completed units are not proof of meeting this new bank's objectives. To inspect the exact new navigation state without MLX, use `AI_TUTOR_PEDAGOGY=1 uv run --no-sync python -m ai_tutor course status --profile YOUR_PROFILE`. To return to the old launch settings for diagnosis, explicitly set the three feature flags (`AI_TUTOR_ORCHESTRATOR=0 AI_TUTOR_PEDAGOGY=0 AI_TUTOR_PROMPT_PROFILE=v1`) and model as desired. A1–C1 still use the previous course implementation; Spanish teaching content remains unchanged.

## Tests and limitations

The full scripted route uses the actual Python desktop transport, SQLite, the existing lesson engine and the authored exercise bank. A fixture classifier selects the course-explanation action. All 15 explanations are delivered through the transport; the test reads private reference answers for the 102 exercise submissions so it checks state, grading and integration, not the educational quality or model's ability to solve exercises. It verifies no additional LLM calls during the 102 known-answer tasks, phase/lesson transitions, private answers not included in pending exercise payloads, restart, non-completion of audio units, and the next A1 block. Separate regressions check bank coverage, wrong/hinted attempts in a new unit, restart with a pending exercise, placement and language isolation, numeric option index grading and forwarding the selected model to the desktop factory. The broader suite was run in a reconstructed source tree from the original project backup and published patches, not the user's live Mac checkout. Existing warnings about SQLite connections and deliberate sync failure test outputs remain.

The expanded bank has not had an independent language teacher review or a real Gemma run over all new open-answer variants. The benchmark selected Gemma with one seed and a limited case set. Arbitrary grammar answers and semantic grading still rely on a fallible local model. Long-term vocabulary retention, spontaneous roleplay, assessment of listening/pronunciation and voice UI are subsequent gates. No UI redesign or new benchmark is required to begin the text trial.
