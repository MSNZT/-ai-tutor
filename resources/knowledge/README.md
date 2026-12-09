# Grammar RAG — A0–C1 expansion

The existing 13 English and 9 Spanish cards are retained unchanged. There are 124 new cards for each language (270 cards total). Each new card has a stable `course.<block_id>` ID, level, block ID, topic aliases, an original explanatory rule with usage distinctions and/or pitfalls, and examples aligned with the course map. The original course examples are retained. The cards are concise model reference material, not full textbook chapters or ready-made exercise sets.

## Reference resources for scope and review

- British Council LearnEnglish grammar: https://learnenglish.britishcouncil.org/free-resources/grammar
- Cambridge English Grammar Today (inversion): https://dictionary.cambridge.org/grammar/british-grammar/inversion
- British Council C1 emphasis: https://learnenglish.britishcouncil.org/free-resources/grammar/c1/emphasis-cleft-sentences-inversion-auxiliaries
- Instituto Cervantes, Plan Curricular, grammar inventories: https://cvc.cervantes.es/Ensenanza/biblioteca_ele/plan_curricular/indice.htm
- RAE/ASALE, Nueva gramática: https://www.asale.org/obras-academicas/gramatica

New cards are original authored summaries based on general grammar knowledge and the existing course plan. The links are general references for review, not a statement that every card was individually checked against a specific page. No full reference work has been imported. Native-speaker/pedagogical review and local LLM answer evaluation are still required.

## Retrieval

- `lookup(text, language, limit=2)` keeps existing normalized phrase matching; new aliases primarily index topic titles, with selected alternate names. It is not semantic retrieval or a grammatical error detector.
- `by_ids(language, ids)` resolves explicit lesson card references in order, rejects unknown IDs, deduplicates, and isolates languages.
- `search(text, language, limit=2, knowledge_ids=...)` optionally combines the first query match, explicit lesson cards, and additional query matches, capped at the requested grammar-card limit. Existing dictionary lookup is separate and unchanged. With no explicit IDs, the existing conversation path remains unchanged apart from the expanded index.
- Tutor does not yet select active lesson IDs automatically; Lesson Engine will provide them. Explicit selection is tested in isolation. Runtime LLM quality, token usage, cache reuse, and retrieval recall for natural learner utterances are not yet measured.

## Verification

```bash
uv run --no-sync python scripts/check_curriculum.py
uv run --no-sync python -m unittest discover -s tests -v
```
