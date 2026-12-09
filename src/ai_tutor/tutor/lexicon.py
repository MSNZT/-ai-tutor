"""Local learning lexicon. Corpus evidence is not a certified CEFR classification."""
import csv
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import tempfile
import warnings

from .curriculum import LEVELS
from .dictionary import Dictionary, key

LANGUAGES = ('en', 'es')
CORPUS_LEVELS = LEVELS[1:]
SOURCES = {
    'en': ('EFLLex', 'https://cental.uclouvain.be/cefrlex/efllex/download/'),
    'es': ('ELELex', 'https://cental.uclouvain.be/cefrlex/elelex/download/'),
}
KINDS = ('word', 'multiword', 'collocation', 'phrasal_verb', 'idiom', 'expression', 'pattern', 'sentence', 'slang')
LICENSE = 'https://creativecommons.org/licenses/by-nc-sa/4.0/'


def stable_id(language, source, text, pos='', sense=''):
    payload = json.dumps([language, source, key(text), pos, sense], ensure_ascii=False)
    return f'{language}.{hashlib.sha256(payload.encode()).hexdigest()[:32]}'


def recommend_level(frequencies):
    """Earliest level at >=10% of peak frequency. Heuristic, never A0."""
    peak = max(frequencies)
    return next((level for level, value in zip(CORPUS_LEVELS, frequencies)
                 if value > 0 and value >= peak * .1), None)


def corpus_rows(path, language, *, skip_invalid=False):
    """Read published TSV by header; ignore per-document columns."""
    source, url = SOURCES[language]
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream, delimiter='\t')
        names = {name.strip().casefold(): name for name in reader.fieldnames or []}
        cols = ['word', 'tag', *[f'level_freq@{l.lower()}' for l in CORPUS_LEVELS], 'total_freq@total']
        if not set(cols) <= names.keys():
            raise ValueError(f'{path}: expected columns {cols}; got {list(names)[:12]}')
        previous_line = reader.line_num
        for row in reader:
            first_line = previous_line + 1
            previous_line = reader.line_num
            try:
                text = row[names['word']].strip()
                pos = row[names['tag']].strip()
                if not text:
                    raise ValueError('empty word')
                if not pos:
                    raise ValueError('empty tag')
                values = []
                for c in cols[2:]:
                    raw = row[names[c]]
                    try:
                        value = float(raw)
                    except (TypeError, ValueError) as exc:
                        raise ValueError(f'{c}: invalid frequency {raw!r}') from exc
                    if not math.isfinite(value) or value < 0:
                        raise ValueError(f'{c}: invalid frequency {raw!r}')
                    values.append(value)
                if None in row or any(v is None for v in row.values()):
                    raise ValueError('unexpected number of TSV fields')
            except (TypeError, AttributeError, ValueError) as exc:
                location = str(first_line) if first_line == reader.line_num else f'{first_line}-{reader.line_num}'
                message = (f'{path}: invalid row {location}: {exc}; '
                           f'word={row.get(names["word"])!r}, tag={row.get(names["tag"])!r}')
                # Never skip a multiline record: it might contain multiple valid
                # rows swallowed by a malformed quote.
                if not skip_invalid or first_line != reader.line_num:
                    raise ValueError(message) from exc
                warnings.warn(message + ' (skipped)', RuntimeWarning, stacklevel=2)
                continue
            level = recommend_level(values[:-1])
            yield dict(id=stable_id(language, source, text, pos), language=language,
                       text=text, pos=pos, sense='', kind='multiword' if len(text.split()) > 1 else 'word',
                       level=level, level_basis='corpus_heuristic', translation='', example='', register='', region='',
                       source=source, source_url=url, license=LICENSE,
                       frequencies=dict(zip(CORPUS_LEVELS, values[:-1])), total=values[-1])


def seed_row(lang, text, level, *, source, kind, sense='', translation='', example='', register='', region='', pos=''):
    return dict(id=stable_id(lang, source, text, pos, sense), language=lang, text=text,
                pos=pos, sense=sense, kind=kind, level=level, level_basis='course_target',
                translation=translation, example=example, register=register, region=region,
                source=source, source_url='', license='project-original', frequencies={}, total=None)


def build_lexicon(destination, curriculum, seed_path, corpora=None, *, skip_invalid=False):
    """Build atomically; reference dictionary is untouched. No network."""
    corpora = corpora or {}
    if set(corpora) - set(LANGUAGES):
        raise ValueError('Unsupported corpus language')
    destination = Path(destination)
    inputs = [Path(seed_path), *map(Path, corpora.values())]
    if destination.resolve() in {p.resolve() for p in inputs} or destination.name in ('dictionary.db', 'tutor.db'):
        raise ValueError('Refusing to overwrite an input or existing application database')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        staged = Path(tmp) / 'learning_lexicon.db'
        with closing(sqlite3.connect(staged)) as db:
            db.executescript('''
                pragma foreign_keys=on;
                create table entries (id text primary key, language text not null,
                    lookup_key text not null, kind text not null, level text, source text not null,
                    total real, payload text not null);
                create table block_entries (block_id text not null, entry_id text not null references entries(id),
                    primary key(block_id, entry_id));
                create table metadata (key text primary key, value text not null);
                create index lex_lookup on entries(language, lookup_key);
                create index lex_level on entries(language, level, kind, total desc);
            ''')
            def insert(row, block_id=None):
                db.execute('insert or ignore into entries values(?,?,?,?,?,?,?,?)',
                           (row['id'], row['language'], key(row['text']), row['kind'], row['level'], row['source'],
                            row['total'], json.dumps(row, ensure_ascii=False)))
                if block_id:
                    db.execute('insert or ignore into block_entries values(?,?)', (block_id,row['id']))
            # Keep explicit course targets separate from corpus evidence, earliest course level as introduction.
            targets = {}
            for lang in LANGUAGES:
                for block in curriculum.blocks(lang):
                    for text in block.lexical_targets:
                        pair = (lang, key(text))
                        if pair not in targets:
                            kind = 'pattern' if '...' in text or '…' in text else ('expression' if len(text.split()) > 1 else 'word')
                            targets[pair] = seed_row(lang, text, block.level, source='curriculum', kind=kind)
                        insert(targets[pair], block.id)
            seen = set()
            for line in Path(seed_path).read_text(encoding='utf-8').splitlines():
                if not line.strip():
                    continue
                raw = json.loads(line)
                block = curriculum.get(raw['block_id'])
                lang = block.id.split('.')[0]
                if raw['kind'] not in KINDS or not all(raw.get(x, '').strip() for x in ('text','translation','example','sense')):
                    raise ValueError(f'Invalid curated entry: {raw}')
                row = seed_row(lang, raw['text'], block.level, source='curated', kind=raw['kind'],
                               **{x: raw.get(x,'') for x in ('sense','translation','example','register','region','pos')})
                if row['id'] in seen:
                    raise ValueError(f'Duplicate curated sense: {raw}')
                seen.add(row['id'])
                insert(row, block.id)
            for lang, path in corpora.items():
                count = 0
                for row in corpus_rows(path, lang, skip_invalid=skip_invalid):
                    insert(row)
                    count += 1
                if not count:
                    raise ValueError(f'Empty corpus: {path}')
            db.executemany('insert into metadata values (?,?)', [('schema_version','1'),('imported_languages',json.dumps(sorted(corpora))),
                ('level_method','earliest frequency >= 10% of peak; approximate; not certified CEFR'),
                ('corpus_license',LICENSE)])
            db.commit()
        staged.replace(destination)
    return LearningLexicon(destination).stats()


class LearningLexicon:
    def __init__(self, path):
        self.path = Path(path)

    def _query(self, sql, args=()):
        with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
            return db.execute(sql,args).fetchall()

    def stats(self):
        return self._query('select language, source, coalesce(level,\'unassigned\'), count(*) from entries group by 1,2,3 order by 1,2,3')

    def get(self, entry_id):
        rows = self._query('select payload from entries where id=?',(entry_id,))
        if not rows:
            raise KeyError(entry_id)
        return json.loads(rows[0][0])

    def lookup(self, text, language):
        return [json.loads(p) for p, in self._query('''select payload from entries where language=? and lookup_key=?
            order by case source when 'curated' then 0 when 'curriculum' then 1 else 2 end, id''',(language,key(text)))]

    def for_block(self, block_id, limit=20):
        return [json.loads(p) for p, in self._query('''select e.payload from entries e join block_entries b on e.id=b.entry_id
            where b.block_id=? order by case e.source when 'curated' then 0 else 1 end,e.lookup_key,e.id limit ?''',
            (block_id,max(0,min(limit,100))))]

    def candidates(self, language, level, kind=None, limit=50):
        if language not in LANGUAGES or level not in LEVELS or (kind is not None and kind not in KINDS):
            raise ValueError('Unsupported language, level or kind')
        return [json.loads(p) for p, in self._query('''select payload from entries where language=? and level=? and (? is null or kind=?)
            order by case source when 'curated' then 0 when 'curriculum' then 1 else 2 end,total desc,lookup_key,id limit ?''',
            (language,level,kind,kind,max(0,min(limit,500))))]

    def reference(self, entry_id, dictionary: Dictionary):
        """Lookup candidates lazily; never silently equate distinct senses or POS tags."""
        entry = self.get(entry_id)
        return {'entry':entry, 'dictionary_candidates':dictionary.lookup(entry['text'],entry['language'])}
