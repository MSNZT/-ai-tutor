"""Local phrase-based retrieval for authored language reference cards."""
import json
import os
import re
import unicodedata

from .dictionary import Dictionary, lexical_query


def normalize(text):
    text = unicodedata.normalize('NFC', text).casefold()
    text = text.replace('’', "'").replace('‘', "'")
    return ' '.join(re.findall(r"[^\W_]+(?:'[^\W_]+)?", text))


class KnowledgeBase:
    def __init__(self, path):
        self.dictionary = Dictionary(path.parent.parent / "data/dictionary.db")
        self.docs = {}
        self._aliases = {}
        self._by_id = {}
        for lang in ('en', 'es'):
            docs = json.loads((path / f'{lang}.json').read_text(encoding='utf-8'))
            ids = set()
            indexed = []
            for doc in docs:
                if doc['id'] in ids:
                    raise ValueError(f'Duplicate knowledge ID: {lang}/{doc["id"]}')
                ids.add(doc['id'])
                aliases = {normalize(a) for a in doc['aliases']}
                aliases.discard('')
                indexed.append((doc, aliases))
            self.docs[lang] = docs
            self._by_id[lang] = {doc['id']: doc for doc in docs}
            self._aliases[lang] = indexed

    def lookup(self, text, language, limit=2):
        """Return ranked cards; exact and longer phrases outrank generic matches."""
        query = normalize(text)
        padded = f' {query} '
        matches = []
        for doc, aliases in self._aliases[language]:
            found = [a for a in aliases if f' {a} ' in padded]
            if found:
                longest = max(len(a.split()) for a in found)
                score = (int(query in found), longest, len(found))
                matches.append((score, doc))
        matches.sort(key=lambda pair: (*(-v for v in pair[0]), pair[1]['id']))
        return [doc for _, doc in matches[:max(0, limit)]]

    def by_ids(self, language, ids):
        """Resolve explicit course references in order, without guessing from a reply."""
        return [self._by_id[language][card_id] for card_id in dict.fromkeys(ids)]

    def search(self, text, language, limit=2, *, knowledge_ids=()):
        # Preserve the ordinary free-conversation search when no lesson is active.
        # Direct question matches take priority; scheduled cards fill unused slots.
        matched = self.lookup(text, language, limit)
        explicit = self.by_ids(language, knowledge_ids)
        ordered = matched + explicit
        cards = list({doc['id']: doc for doc in ordered}.values())[:max(0, limit)]
        if os.environ.get("AI_TUTOR_DEBUG_KNOWLEDGE") == "1":
            print("Knowledge:", language, ", ".join(doc["id"] for doc in cards) or "none", flush=True)
        refs = [f'Rule [{doc["id"]}]: {doc["text"]}' for doc in cards]
        word = lexical_query(text)
        if word:
            lex = self.dictionary.reference(word, language)
            if lex:
                refs.append(lex)
            if os.environ.get("AI_TUTOR_DEBUG_KNOWLEDGE") == "1":
                print(f"Dictionary: {language} {word} {'hit' if lex else 'miss'}", flush=True)
        return '\n\n'.join(refs)
