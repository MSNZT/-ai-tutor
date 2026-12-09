"""Bounded contextual vocabulary extension over the existing course and FSRS.

Authored items need no inference; optional corpus enrichment uses the selected provider. A contextual item is taught in an assistant event;
only a later explicit answer supplies a learning observation.
"""
from functools import lru_cache
import json
from pathlib import Path
from .dictionary import key
from .curriculum import LEVELS
from .lexical_corpus import CorpusLearning, SOURCE as CORPUS_SOURCE, snapshot_review

BANK = Path(__file__).resolve().parents[3] / 'resources/lexicon/contextual_en_v1.json'
SOURCE = 'contextual_en_v1'
PREFIX = 'contextual.en.'
MAX_INTRODUCED = 2
MAX_UNTESTED = 8
MAX_NEW_CARDS = 2


def form(text):
    return key(text).rstrip('.!?')


@lru_cache(maxsize=1)
def bank():
    data = json.loads(BANK.read_text(encoding='utf-8'))
    if data['version'] != 1:
        raise ValueError('Unsupported contextual vocabulary version')
    seen = set()
    for e in data['entries']:
        required = ('block_id', 'text', 'translation', 'example', 'cloze', 'usage')
        if (set(e) != {*required, 'variants'} or any(not isinstance(e[k], str) or not e[k].strip() for k in required)
                or not isinstance(e['variants'], list) or any(not isinstance(v,str) or not v.strip() for v in e['variants'])
                or len(e['text']) > 160 or len(e['example']) > 300 or len(e['cloze']) > 300
                or e['cloze'].count('___') != 1 or form(e['text']) not in form(e['example'])
                or form(e['text']) in form(e['cloze']) or form(e['text']) in seen):
            raise ValueError('Invalid contextual vocabulary entry: '+str(e.get('text')))
        seen.add(form(e['text']))
    return tuple(data['entries'])


class LexicalLearning:
    def __init__(self, tutor, emit):
        self.t, self.emit = tutor, emit
        self.conn, self.pid = tutor.storage.conn, tutor.profile['id']
        self.entries = bank() if tutor.profile['target_language']=='en' and tutor.exercises and tutor.exercises.acquisition else ()
        if any(e['block_id'] not in tutor.exercises.acquisition.blocks for e in self.entries):
            raise ValueError('Contextual vocabulary must belong to an authored text block')

    def _contextual_rows(self):
        return self.conn.execute('''select v.id,v.archived,v.source_payload,
            (select result from vocabulary_observations where vocabulary_id=v.id and skill='recognition' order by id desc limit 1) as recognition,
            (select result from vocabulary_observations where vocabulary_id=v.id and skill='production' order by id desc limit 1) as production
            from personal_vocabulary v where profile_id=? and lexicon_id like ?''', (self.pid, PREFIX+'%')).fetchall()

    def _budget(self, row):
        if not self.entries or not row['block_id'] or row['block_id'] not in self.t.lesson.completed():
            return 0
        existing = self._contextual_rows()
        if any(json.loads(r['source_payload']).get('introduced_day')==row['day'] for r in existing):
            return 0
        backlog=sum(not r['archived'] and (r['recognition']!='correct' or r['production']!='correct') for r in existing)
        return max(0,min(MAX_INTRODUCED, MAX_UNTESTED-backlog))

    def _select(self, row):
        budget=self._budget(row)
        if budget<=0:return []
        completed=self.t.lesson.completed()
        curriculum=self.t.lesson.curriculum
        level=curriculum.get(row['block_id']).level
        candidates=[e for e in self.entries if e['block_id'] in completed and curriculum.get(e['block_id']).level==level]
        # Prefer today's topic, then earlier completed themes of the same level.
        candidates.sort(key=lambda e:e['block_id']!=row['block_id'])
        if not candidates:return []
        # Bound the lookup by the bank, not by the size of a learner's history.
        lookup={form(e['text']) for e in candidates}
        exact=sorted({w+p for w in lookup for p in ('','.','!','?')})
        known=set()
        for start in range(0,len(exact),400):
            batch=exact[start:start+400]
            sql='select lookup_key from personal_vocabulary where profile_id=? and lookup_key in ('+','.join('?' for _ in batch)+')'
            known.update(form(r[0]) for r in self.conn.execute(sql,(self.pid,*batch)))
        return [e for e in candidates if form(e['text']) not in known][:budget]

    def introduce(self, row, *, narrate=None):
        """Present at most two new expressions at the end of a completed plan.

        The event and additions are atomic, and archived entries are never revived.
        """
        budget=self._budget(row)
        if budget<=0:return []
        authored=self._select(row)
        level=self.t.lesson.curriculum.get(row['block_id']).level
        generated=(CorpusLearning(self.t).prepare(level,row['day'],excluded=[e['text'] for e in authored])
                   if level!='A0' and getattr(self.t,'lexicon',None) else None)
        if generated:
            generated=dict(generated,block_id=row['block_id'])
            entries=authored[:budget-1]+[generated]
        else:entries=authored
        if not entries:return []
        text=('Напоследок — немного живой лексики для твоего уровня.' if generated else 'Напоследок — немного живой лексики по пройденным темам.')+' Сейчас просто познакомимся с ней, а в следующих занятиях попробуем вспомнить и употребить её в контексте.\n\n'
        text+='\n\n'.join(f'{e["text"]} — {e["translation"]}. {e["example"]} ({e["usage"]})' for e in entries)
        def prepare():
            # Recheck under the write lock; a second window must not expose twice.
            if self._budget(row)<len(entries) or self._select(row)!=authored:
                raise ValueError('Vocabulary selection changed; resume the daily plan')
            if generated and self.conn.execute('select 1 from personal_vocabulary where profile_id=? and lookup_key in (?,?,?,?)',
                    (self.pid,*[form(generated['text'])+p for p in ('','.','!','?')])).fetchone():
                raise ValueError('Vocabulary already exists; resume the daily plan')
            for e in entries:
                level=self.t.lesson.curriculum.get(e['block_id']).level
                payload=dict(e,source=CORPUS_SOURCE if e.get('entry_id') else SOURCE,introduced_day=row['day'])
                self.conn.execute('''insert into personal_vocabulary(profile_id,text,lookup_key,sense,sense_key,kind,level,translation,example,notes,lexicon_id,source_payload)
                    values(?,?,?,?,?,?,?,?,?,?,?,?)''', (self.pid,e['text'],key(e['text']),e['translation'],key(e['translation']),
                    'multiword' if len(e['text'].split())>1 else 'word',level,e['translation'],e['example'],e['usage'],PREFIX+form(e['text']),json.dumps(payload,ensure_ascii=False)))
        if self.t.storage.save_initiative(self.t.conversation_id,f'daily:{row["day"]}:lexical',text,prepare):
            self.emit({'event':'text','text':text})
            if narrate:narrate(text)
            return entries
        return []

    def new_cards(self, cards, used, day, capacity):
        """Select a small number of untested skills only after prior exposure.

        Contextual production is unlocked by independent recognition. For
        older authored words we also permit the missing skill after independent
        evidence on the other skill. A new card is never a review success.
        """
        if not self.entries or capacity<=0:return []
        capacity=min(capacity,MAX_NEW_CARDS)
        occupied={x['vocabulary_id'] for x in used}
        new={(c['vocabulary_id'],c['skill']) for c in cards if c['due'] and c['reviews']==0}
        if not new:return []
        candidates=[]
        for row in self._contextual_rows():
            if row['archived'] or row['id'] in occupied or json.loads(row['source_payload']).get('introduced_day','')>=day:continue
            skill='recognition' if row['recognition'] is None else 'production' if row['recognition']=='correct' and row['production'] is None else None
            if skill and (row['id'],skill) in new:
                candidates.append((0,row['id'],skill))
        # Bounded by course-authored inventory, not arbitrary history; only
        # words that already have direct evidence in the complementary skill.
        for r in self.conn.execute('''select v.id,
            (select result from vocabulary_observations where vocabulary_id=v.id and skill='recognition' order by id desc limit 1) as recognition,
            (select result from vocabulary_observations where vocabulary_id=v.id and skill='production' order by id desc limit 1) as production
            from personal_vocabulary v where v.profile_id=? and v.archived=0 and json_valid(v.source_payload)
            and json_extract(v.source_payload,'$.source') in ('authored_a0','authored_a1','authored_a2','authored_b1','authored_b2','authored_c1')''',(self.pid,)):
            if r['id'] in occupied:continue
            skill='production' if r['recognition']=='correct' and r['production'] is None else 'recognition' if r['production']=='correct' and r['recognition'] is None else None
            if skill and (r['id'],skill) in new:candidates.append((1,r['id'],skill))
        return [{'vocabulary_id':vid,'skill':skill,'new':True} for _,vid,skill in sorted(candidates)[:capacity]]


def contextual_review(v):
    """Only use versioned authored examples matching the saved sense exactly."""
    try:
        source=json.loads(v['source_payload'])
    except (ValueError,TypeError):return None
    if not isinstance(source,dict):return None
    # New contextual records preserve the authored material; a course record
    # can reuse the same material only when the exact saved meaning matches.
    if source.get('source')==CORPUS_SOURCE:
        return snapshot_review(v,source)
    if source.get('source')==SOURCE:
        return next((e for e in bank() if e['block_id']==source.get('block_id') and e['text']==v['text'] and e['translation']==v['translation']),None)
    if source.get('source') in {f'authored_{level.lower()}' for level in LEVELS}:
        return next((e for e in bank() if form(e['text'])==form(v['text']) and form(e['translation'])==form(v['translation'])),None)
    return None
