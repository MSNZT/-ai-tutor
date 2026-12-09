# Curriculum v2 — A0–C1

Original bilingual course map: 248 blocks per language (496 total), including 124 explicit grammar blocks per language. A0 is a local name for the Pre-A1 stage. This is a proposed teaching sequence informed by CEFR, not an official curriculum, accredited assessment, or complete lesson content bank. The sequencing and authored examples are preliminary and can be revised after pedagogical review.

## Sources

- CEFR descriptors: https://www.coe.int/en/web/common-european-framework-reference-languages/cefr-descriptors-search
- British Council / EAQUALS Core Inventory for General English: https://www.eaquals.org/resources/the-core-inventory-for-general-english/ (level overview, grammar/functions, topic categories)
- Instituto Cervantes Plan Curricular: https://cvc.cervantes.es/ensenanza/biblioteca_ele/plan_curricular/indice.htm (Spanish grammar, functions, pronunciation, discourse)

These references guide level placement and scope; goals, sequence, and example sentences are original project content, not copied inventories. English and Spanish share some scenario categories, but their grammar sequences and example language differ.

## Structure

`en.json` and `es.json` are canonical data, schema version 2. Each block contains a stable ID, level, kind, title, observable goal or grammar focus, prerequisite IDs, existing RAG references where relevant, examples, usage note if present, practice instruction, skill objectives, and optional lexical targets. The old 28 starter IDs are retained, but their prerequisite paths have changed; the previous stage had no persisted curriculum progress. New IDs are stable and must not be renumbered when adding content. `SYLLABUS.md` is a human-readable snapshot.

The default path alternates small grammar groups with other practice, starting from A0. The dependency chain defines a recommended sequence, not a mastery algorithm. Future lesson engine should permit validated placement, revisiting and targeted acceleration. `prompt_context()` exposes only one selected block; loading the JSON is not the same as inserting it all into the LLM prompt.

## Scope and gaps

- 334 lexical target occurrences per language (327 distinct English strings, 326 distinct Spanish strings), examples of words, phrases and chunks only. They are NOT a full Learning Lexicon or CEFR-labelled sense database. Some targets intentionally recur across levels. Next stage will add stable sense IDs, meanings, context, register, examples and curated vocabulary; personal progress and Anki export are separate components.
- All 124 grammar blocks per language now link to a dedicated authored reference card (`course.<block_id>`), with legacy references retained. This is coverage of the planned topics, not a claim of exhaustive grammar or pedagogical validation. See `../knowledge/README.md`.
- Practice goals are not exercise banks. Audio/text materials, exercise checking, mastery scoring and automatic Tutor integration are not implemented here.
- Listening/reading/writing/pronunciation blocks are planning entries; real audio or visual assessment requires separate implementation. No CEFR certification is claimed.
- No model downloads, database migration, new dependencies or TTS changes. The learner DB and dictionary are not included in this patch.

## Validate

From the root of the original project:

```bash
uv run --no-sync python scripts/check_curriculum.py
uv run --no-sync python scripts/check_curriculum.py --list
uv run --no-sync python -m unittest discover -s tests -v
```
