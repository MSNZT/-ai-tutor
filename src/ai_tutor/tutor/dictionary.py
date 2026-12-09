"""Offline Wiktextract dictionary: atomic streamed import and indexed exact lookup."""
import argparse
from contextlib import closing
import gzip
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import unicodedata
from urllib.parse import quote

SOURCE = 'https://kaikki.org/dictionary/raw-wiktextract-data.jsonl.gz'
LICENSE = 'https://creativecommons.org/licenses/by-sa/4.0/'
LANGUAGES = ('en', 'es')


def key(text):
    return ' '.join(unicodedata.normalize('NFC', text).casefold().replace('’', "'").split())


def lexical_query(text):
    """Only explicit lexical requests; do not treat full student sentences as words."""
    match = re.fullmatch(
        r'\s*(?:что\s+(?:означает|значит)|(?:объясни|переведи)\s+(?:слово|выражение)|'
        r'как\s+переводится|what\s+does)\s+(.+?)\s*[?!.]*\s*',
        text, flags=re.IGNORECASE,
    )
    if not match:
        return None
    word = match[1].strip().strip('«»“”\"').strip()
    if re.match(r'^what\s+does\b', text, re.I):
        word = re.sub(r'\s+mean$', '', word, flags=re.I)
    if not re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿĀ-ž]+(?:['’ -][A-Za-zÀ-ÖØ-öø-ÿĀ-ž]+){0,5}", word):
        return None
    return word


def compact_entry(entry):
    senses = []
    for sense in entry.get('senses', []):
        glosses = sense.get('glosses', [])
        if not glosses:
            continue
        senses.append({k: sense[k] for k in ('glosses', 'tags', 'raw_tags', 'form_of', 'alt_of') if sense.get(k)})
    if not senses:
        return None
    return {
        'senses': senses,
        'sounds': [{k: s[k] for k in ('ipa', 'tags', 'raw_tags') if s.get(k)}
                   for s in entry.get('sounds', []) if s.get('ipa')],
        'forms': [{k: f[k] for k in ('form', 'tags') if f.get(k)}
                  for f in entry.get('forms', []) if f.get('form') and f['form'] != '-'],
        'translations_ru': [{k: t[k] for k in ('word', 'sense', 'tags') if t.get(k)}
                            for t in entry.get('translations', [])
                            if (t.get('lang_code') or t.get('code')) == 'ru' and t.get('word')],
    }


def build_dictionary(source, destination):
    source, destination = Path(source), Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.resolve() == destination.resolve():
        raise ValueError('Input and output paths must differ')
    counts = dict.fromkeys(LANGUAGES, 0)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix='.dictionary-') as tmp:
        staged = Path(tmp) / 'dictionary.db'
        with closing(sqlite3.connect(staged)) as db:
            db.executescript('''
                create table entries (id integer primary key, language text not null,
                    lookup_key text not null, word text not null, pos text not null,
                    payload text not null);
                create table metadata (key text primary key, value text not null);
            ''')
            db.execute('pragma cache_size = -32768')
            opener = gzip.open if source.suffix == '.gz' else open
            batch = []
            with opener(source, 'rt', encoding='utf-8') as stream:
                for number, line in enumerate(stream, 1):
                    if not line.strip():
                        continue
                    try:
                        entry = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise ValueError(f'Invalid JSONL at line {number}') from exc
                    lang, word = entry.get('lang_code'), entry.get('word')
                    if lang not in LANGUAGES or not word:
                        continue
                    payload = compact_entry(entry)
                    if payload is None:
                        continue
                    batch.append((lang, key(word), word, entry.get('pos', ''),
                                  json.dumps(payload, ensure_ascii=False, separators=(',', ':'))))
                    counts[lang] += 1
                    if len(batch) >= 5000:
                        db.executemany('insert into entries(language, lookup_key, word, pos, payload) values (?, ?, ?, ?, ?)', batch)
                        batch.clear()
                        db.commit()
                        if sum(counts.values()) % 100000 == 0:
                            print(f'Imported: {counts}', flush=True)
                if batch:
                    db.executemany('insert into entries(language, lookup_key, word, pos, payload) values (?, ?, ?, ?, ?)', batch)
            if not all(counts.values()):
                raise ValueError(f'Expected both English and Spanish entries, got {counts}')
            db.execute('create index entries_lookup on entries(language, lookup_key)')
            db.executemany('insert into metadata values (?, ?)', [
                ('source', SOURCE), ('attribution', 'English Wiktionary contributors; extracted by Wiktextract/Kaikki'),
                ('license', LICENSE), ('changes', 'Selected fields and en/es entries, indexed by normalized spelling'),
                ('input_file', source.name), ('schema_version', '1'),
            ])
            db.commit()
        staged.replace(destination)
    return counts


class Dictionary:
    def __init__(self, path):
        self.path = Path(path)

    def lookup(self, word, language, limit=8):
        if language not in LANGUAGES or not self.path.is_file():
            return []
        with closing(sqlite3.connect(self.path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            rows = db.execute('''select word, pos, payload from entries
                where language=? and lookup_key=?
                order by case when word=? then 0 else 1 end, id limit ?''',
                (language, key(word), word, max(0, min(limit, 40)))).fetchall()
        return [dict(word=w, pos=p, source='https://en.wiktionary.org/wiki/' + quote(w, safe=''),
                     **json.loads(payload)) for w, p, payload in rows]

    def reference(self, word, language, max_chars=1400):
        # Do not pass an entire dictionary entry or unlabelled translations to the LLM.
        rows = self.lookup(word, language)
        candidates = []
        for row in rows:
            for sense in row['senses']:
                tags = sense.get('tags', []) + sense.get('raw_tags', [])
                priority = int(any(t in ('obsolete', 'archaic', 'rare', 'dated') for t in tags))
                line = f"{row['word']} ({row['pos']}): {'; '.join(sense['glosses'])}"
                if tags:
                    line += ' [' + ', '.join(tags) + ']'
                for kind in ('form_of', 'alt_of'):
                    if sense.get(kind):
                        line += f"; {kind}: " + ', '.join(x['word'] for x in sense[kind] if x.get('word'))
                candidates.append((priority, line))
        lines = ['Dictionary reference (English Wiktionary; glosses in English):']
        for _, line in sorted(candidates, key=lambda x: x[0]):
            if len(lines) >= 6:
                break
            if len('\n'.join(lines + [line])) <= max_chars and line not in lines:
                lines.append(line)
        if len(lines) == 1:
            return ''
        translations = []
        for row in rows:
            for item in row['translations_ru']:
                translation = item['word']
                if item.get('sense'):
                    translation += f" ({item['sense']})"
                if translation not in translations:
                    translations.append(translation)
        if translations:
            label = 'Russian translation candidates (check sense): ' + '; '.join(translations[:5])
            if len('\n'.join(lines + [label])) <= max_chars:
                lines.append(label)
        return '\n'.join(lines)


def main():
    from ..config import ROOT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=ROOT / 'data/dictionary.db')
    commands = parser.add_subparsers(dest='command', required=True)
    build = commands.add_parser('build')
    build.add_argument('source', type=Path)
    lookup = commands.add_parser('lookup')
    lookup.add_argument('language', choices=LANGUAGES)
    lookup.add_argument('word')
    args = parser.parse_args()
    if args.command == 'build':
        print('Imported entries:', build_dictionary(args.source, args.db))
        print('Database:', args.db)
    else:
        if not args.db.is_file():
            parser.error(f'Dictionary missing: {args.db}; run build first')
        print(json.dumps(Dictionary(args.db).lookup(args.word, args.language), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
