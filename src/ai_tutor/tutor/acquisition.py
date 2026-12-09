"""Authored course vocabulary; only direct, attributable evidence reaches FSRS."""
import json
from pathlib import Path
from .dictionary import key
from .curriculum import AUTHORED_LEVELS

BANK = Path(__file__).resolve().parents[3] / 'resources/pedagogy/en_a0_vocabulary_v1.json'

def recall_key(value):
    return key(value).rstrip('.!?')

class Acquisition:
    def __init__(self, pedagogy):
        self.conn, self.pid = pedagogy.conn, pedagogy.pid
        self.levels={bid:pedagogy.lesson.curriculum.get(bid).level for bid in pedagogy.blocks}
        self.blocks={}
        for level in AUTHORED_LEVELS:
            data=json.loads(BANK.with_name(f'en_{level.lower()}_vocabulary_v1.json').read_text(encoding='utf-8'))
            if data['version']!=1 or set(data['blocks'])!={bid for bid,l in self.levels.items() if l==level}:
                raise ValueError(f'Vocabulary bank coverage mismatch: {level}')
            self.blocks.update(data['blocks'])
        for bid,block in self.blocks.items():
            entries={e['text']:e for e in block['entries']}
            if len(entries)!=len(block['entries']):raise ValueError('Duplicate vocabulary item')
            tasks={t['id']:t for g in pedagogy.blocks[bid] for t in g['tasks']}
            for tid,m in block['tasks'].items():
                task=tasks[tid]
                if (not m['entries'] or any(w not in entries for w in m['entries']) or
                    m['skill'] != ('recognition' if task['phase']=='practice' else 'production') or
                    (m['negative'] and len(m['entries'])!=1)):
                    raise ValueError('Invalid vocabulary evidence mapping')
                if m['skill']=='production':
                    for w in m['entries']:
                        if not {recall_key(x) for x in [w,*entries[w]['variants']]} & {recall_key(x) for x in task['exercise']['answers']}:
                            raise ValueError(f'No reference answer for {bid}/{tid}/{w}')
    def entries(self,bid):
        return self.blocks.get(bid,{}).get('entries',[])
    def ensure_locked(self,e,level):
        """Use the existing profile vocabulary identity; respect archived entries."""
        text,translation=e['text'],e['translation']
        matches=self.conn.execute('select id,archived,translation from personal_vocabulary where profile_id=? and lookup_key=?',(self.pid,key(text))).fetchall()
        exact=[r for r in matches if key(r['translation'])==key(translation)]
        if len(exact)>1:return None
        if exact:return None if exact[0]['archived'] else exact[0]['id']
        self.conn.execute('''insert into personal_vocabulary(profile_id,text,lookup_key,sense,sense_key,kind,level,translation,notes,source_payload)
          values(?,?,?,?,?,?,?,?,?,?) on conflict(profile_id,lookup_key,pos,sense_key) do nothing''',
          (self.pid,text,key(text),translation,key(translation),'multiword' if len(text.split())>1 else 'word',level,translation,
           f'Учебная лексика {level}; показ не означает усвоение.',json.dumps({'source':f'authored_{level.lower()}','version':1,'variants':e['variants']},ensure_ascii=False)))
        r=self.conn.execute('select id,archived,translation from personal_vocabulary where profile_id=? and lookup_key=? and pos=\'\' and sense_key=?',(self.pid,key(text),key(translation))).fetchone()
        return r['id'] if r and not r['archived'] and key(r['translation'])==key(translation) else None
    def introduce_locked(self,bid):
        for e in self.entries(bid):self.ensure_locked(e,self.levels[bid])
    def observe_locked(self,row,ex,grade,answer):
        meta=ex.get('pedagogy',{})
        if meta.get('version')!=1 or ex.get('practice_only') or grade['result']=='ungraded':return None
        bid=row['block_id']; block=self.blocks.get(bid,{})
        mapping=block.get('tasks',{}).get(meta.get('task'))
        if not mapping:return None
        entries={e['text']:e for e in block['entries']}; skill=mapping['skill']; result=grade['result']
        if skill=='recognition':
            if grade['method']!='exact':return None
            entry=entries[mapping['entries'][0]]
            if answer.isdigit() and 1<=int(answer)<=len(ex['options']):
                answer=ex['options'][int(answer)-1]
        else:
            matched=[entries[w] for w in mapping['entries'] if recall_key(answer) in {recall_key(x) for x in [w,*entries[w]['variants']]}]
            if result=='correct':
                if len(matched)!=1:return None # valid alternative is not evidence for a different expression
                entry=matched[0]
            elif mapping['negative']:
                entry=entries[mapping['entries'][0]]
            else:return None
        vid=self.ensure_locked(entry,self.levels[bid])
        if vid is None:return None
        if row['hint_used'] and result=='correct':result='partial'
        self.conn.execute('''insert into vocabulary_observations(vocabulary_id,skill,result,evidence,event_key) values(?,?,?,?,?) on conflict(event_key) do nothing''',
                          (vid,skill,result,answer,f'exercise:{row["id"]}:{skill}'))
        self.conn.execute('update personal_vocabulary set updated_at=current_timestamp where id=?',(vid,))
        return {'id':vid,'text':entry['text'],'skill':skill,'result':result}
