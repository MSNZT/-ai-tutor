# Learning Lexicon (A0–C1)

Independent, rebuildable SQLite index: `data/learning_lexicon.db`. The reference Wiktionary `data/dictionary.db` and user state `data/tutor.db` are never written. No model loads or additional dependencies. This stage does not yet update the tutor prompt or student progress.

## Build

From the project root (install the cumulative patch first):

```sh
mkdir -p data/lexicon_sources
curl --fail --location --retry 2 https://cental.uclouvain.be/cefrlex/static/resources/en/EFLLex.tsv -o data/lexicon_sources/EFLLex.tsv
curl --fail --location --retry 2 https://cental.uclouvain.be/cefrlex/static/resources/es/ELELex.tsv -o data/lexicon_sources/ELELex.tsv
uv run --no-sync python scripts/build_lexicon.py build --en data/lexicon_sources/EFLLex.tsv --es data/lexicon_sources/ELELex.tsv
```

If downloads fail, open the official download pages below and save the TSVs manually. No network is needed after downloading. The public file headers are expected to contain `word`, `tag`, `level_freq@a1` through `level_freq@c1`, `total_freq@total` (case-insensitive). Additional columns are ignored. Actual files were unavailable during development; the parser was tested with fixtures matching the documented EFLLex schema, and ELELex compatibility still needs verification with the actual download. Any mismatch fails before replacing a prior database.

To build just the local seeds (no network):

```sh
uv run --no-sync python scripts/build_lexicon.py build --seed-only
```

This produces 749 records (653 distinct per-language course targets + 96 original curated sense/phrase records), not 749 distinct words. Source layers can overlap; examples are not counted as separate lexical units. A rebuild replaces the lexicon only, so do not use `--seed-only` after importing corpora unless intentionally reverting to seeds. Personal learning data should be stored in a separate database/table in the next stage.

```sh
uv run --no-sync python scripts/build_lexicon.py stats
uv run --no-sync python scripts/build_lexicon.py lookup en 'run' --reference
uv run --no-sync python scripts/build_lexicon.py lookup es 'tomar una decisión'
uv run --no-sync python scripts/build_lexicon.py block en.a1.t06
uv run --no-sync python scripts/build_lexicon.py level en B1 --kind collocation --limit 20
uv run --no-sync python -m unittest discover -s tests -v
```

## Data model and limitations

- `entries`: stable identifier (language, source, normalized spelling, POS, sense label), expression, type, introduction level, source, provenance, optional translation, example, register, region and frequency evidence. Curated records have individual sense labels; corpus rows have lemma/POS only, not disambiguated senses. Source-specific entries are intentionally not collapsed into unverified semantic matches. `block_entries`: many-to-many course links for explicit targets and curated records; imported corpus entries remain unassigned to individual blocks.
- `LearningLexicon.for_block()`, `.candidates()`, `.lookup()`, `.get()`, `.reference()` return bounded lesson/level queries or exact lookups. Dictionary entries are fetched only on demand and are *candidates*, not verified sense links. Dictionary metadata and attribution remain with the reference source. No full lexicon in LLM context.
- A0 is a local Pre-A1 level, supplied by course targets and original material; neither corpus provides A0. Course levels are topic placement, not independent certification of each word. Corpus level recommendation is the earliest level whose nonzero frequency is at least 10% of its maximum across A1–C1; all-zero profiles are unassigned. This heuristic needs evaluation and is not an official CEFR label. Raw frequencies are retained. Corpus rows with spaces are generic `multiword` until classified; course seed single/multiword types are coarse, curated types explicit. No automated sense selection, full thematic mapping, or fixed quotas yet.
- The 96 curated records are original examples and translations, a small starter set, not a fully reviewed language course. Additional A0 terms, colloquial speech, collocations, patterns, regional variants and sense-level coverage need more curation. The reference dictionary may not contain complete phrases or Russian translations. Missing data remains missing; do not generate fake dictionary matches.
- Export-ready identifiers and data types are in place, but personal vocabulary, SRS and Anki export are not implemented yet.

## Sources and licenses

- **EFLLex**: Luise Dürlich and Thomas François (2018), *EFLLex: A Graded Lexical Resource for Learners of English as a Foreign Language*, LREC 2018. Official download: https://cental.uclouvain.be/cefrlex/efllex/download/ . Published 15,280 entries, including multiword expressions. CC BY-NC-SA 4.0: https://creativecommons.org/licenses/by-nc-sa/4.0/ .
- **ELELex**: CEFRLex / CENTAL, UCLouvain. Official download: https://cental.uclouvain.be/cefrlex/elelex/download/ . Published 14,290 entries. CC BY-NC-SA 4.0, same license. The download page does not currently list a finished reference article.
- Changes to corpus data: selected frequency fields, source identifiers, derived recommended level and generic single/multiword type; indexed in SQLite. Retain attribution and CC BY-NC-SA 4.0 for derived corpus data, including any export or redistribution. Do not treat the combined data as unrestricted for commercial use. Source TSVs are not included in the patch.
- **Wiktionary/Kaikki**: existing English Wiktionary contributors, extracted by Wiktextract/Kaikki (https://kaikki.org/), CC BY-SA 4.0 as recorded in `dictionary.db` metadata. Separate source; not copied into the lexicon. Retain attribution/license if later exporting dictionary-derived content.
- Course targets and `curated.jsonl`: original project material, not taken from the corpus files.
