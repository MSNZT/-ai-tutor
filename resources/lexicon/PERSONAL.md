# Personal Vocabulary (schema v3)

PersonalVocabulary(storage, profile_id) uses the existing `data/tutor.db`. Each profile has an immutable target language. A saved item is not evidence of mastery. Existing learning_events are intentionally not migrated into vocabulary observations: their semantics differ. No network or inference dependencies are required for these commands.

## Install and test

Stop the tutor before installing. Back up `data/tutor.db` (including WAL if present, or use SQLite backup). Extract the cumulative patch at project root. Opening Storage performs an additive migration to v3. Do not use an older version of the application against the migrated database.

```
uv run --no-sync python -m unittest discover -s tests -v
uv run --no-sync ai-tutor profiles list
```

Substitute your actual profile name for `default` if needed. The vocabulary script never creates a profile implicitly.

```
uv run --no-sync python scripts/personal_vocabulary.py --profile default add 'make a decision' --kind collocation --sense 'принятие решения' --translation 'принять решение' --example 'I need to make a decision.' --level A2
uv run --no-sync python scripts/personal_vocabulary.py --profile default list
uv run --no-sync python scripts/personal_vocabulary.py --profile default stats
```

Use the returned numeric ID, not necessarily 1. Example manual observations (only enter a result after actual practice):

```
uv run --no-sync python scripts/personal_vocabulary.py --profile default assess 1 recognition correct --evidence 'Самостоятельно перевёл выражение'
uv run --no-sync python scripts/personal_vocabulary.py --profile default assess 1 production incorrect --evidence 'Сказал do a decision'
uv run --no-sync python scripts/personal_vocabulary.py --profile default history 1
```

Save an entry from the learning lexicon (must already be built):

```
uv run --no-sync python scripts/build_lexicon.py lookup en 'run'
uv run --no-sync python scripts/personal_vocabulary.py --profile default save ENTRY_ID
```

Use `show ID`, `archive ID`, `restore ID`, `list --archived`, or `list --kind collocation --level A2`. IDs and observations are scoped by profile. `recognition` and `production` have independent histories with outcomes `incorrect`, `partial`, `correct`; `unassessed` is a derived state. The latest outcome is not a mastery score. Optional `--event-key` prevents duplicate observation writes; reuse the exact same key only for the same observation. Save is idempotent on normalized text + POS + sense within a profile; duplicate saves preserve the first record rather than replacing it. An unresolved sense is distinct from a specifically named sense; differently worded labels may still produce separate records. Imported source snapshots preserve provenance and license even after rebuilding the reference lexicon. No bulk import, automatic assessment, review scheduling, direct chat integration or Anki export is implemented yet.
