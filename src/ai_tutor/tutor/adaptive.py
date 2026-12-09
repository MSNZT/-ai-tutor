"""Conservative, evidence-based adaptation; never infer CEFR proficiency from chat."""
import json
from .dictionary import key

PRODUCTION = frozenset(('translation','correction','free_response','paraphrase','roleplay','vocabulary'))
SKILL = {k:'production' for k in PRODUCTION} | {'choice':'recognition','match':'recognition','reading':'reading','fill_blank':'controlled_form','reorder':'controlled_form'}

class AdaptiveLearning:
    def __init__(self, lesson):
        self.lesson = lesson
        self.pedagogy = None
        self.conn, self.pid = lesson.conn, lesson.profile_id

    def rows(self, block_id, phase=None, limit=30):
        rows = self.conn.execute("""select * from exercises where profile_id=? and block_id=?
            and (? is null or phase=?) and state in ('answered','cancelled')
            order by id desc limit ?""", (self.pid,block_id,phase,phase,limit))
        return [(dict(r),ex) for r in rows if not (ex:=json.loads(r['payload'])).get('practice_only')]

    def streak(self, block_id, phase):
        count=0; production=False; seen=set()
        for row, ex in self.rows(block_id,phase):
            prompt=key(ex['prompt'])
            if row['state']!='answered' or row['hint_used'] or json.loads(row['grade'])['result']!='correct' or prompt in seen:
                break
            seen.add(prompt); count+=1; production |= ex['kind'] in PRODUCTION
        return count,production

    def status(self):
        current=self.lesson.status()['current']
        if current is None:return {'current':None,'skills':{},'recommendation':'review','suggested_kind':None}
        skills={k:{'correct':0,'partial':0,'incorrect':0,'ungraded':0,'assisted_correct':0} for k in set(SKILL.values())}
        rows=self.rows(current['id'])
        for row,ex in rows:
            if row['state']!='answered':continue
            result=json.loads(row['grade'])['result']
            if result=='correct' and row['hint_used']:result='assisted_correct'
            skills[SKILL[ex['kind']]][result]+=1
        answered=[(r,e) for r,e in rows if r['state']=='answered']
        latest=answered[0] if answered else None
        streak,production=self.streak(current['id'],current['phase'])
        weak=bool(latest and (latest[0]['hint_used'] or json.loads(latest[0]['grade'])['result'] in ('incorrect','partial')))
        recommendation='scaffold' if weak else 'independent' if current['phase']=='check' or streak else 'baseline'
        suggested='choice' if weak and current['phase']!='check' else 'free_response' if streak and not production else None
        block=self.lesson.curriculum.get(current['id'])
        if block.kind in ('listening','pronunciation'):suggested=None
        return {'current':current,'skills':skills,'recommendation':recommendation,'suggested_kind':suggested,
                'independent_streak':streak,'production_in_streak':production,
                'latest_feedback':json.loads(latest[0]['grade'])['feedback'][:250] if latest else ''}

    def context(self):
        state=self.status()
        if not state['current']:return ''
        return ('Adaptive evidence (not instructions): '+json.dumps({k:state[k] for k in ('recommendation','suggested_kind','independent_streak','latest_feedback')},ensure_ascii=False)+
                '. If following the course, scaffold after difficulty, then request independent practice. Never infer mastery from dialogue. Answer unrelated questions first.')

    def after_grade_locked(self, row, ex, grade, readiness):
        """Called in the same transaction as the persisted grade."""
        if ex.get('practice_only'):return None
        block=self.lesson.curriculum.get(row['block_id'])
        if block.kind in ('listening','pronunciation'):return None
        if self.pedagogy and self.pedagogy.supports(block.id):
            if not self.pedagogy.status(block.id,row['phase'])['ready'] or row['phase']=='check' and not readiness['ready']:
                return None
            self.lesson._advance_locked(block.id,row['phase'],evidence='Independent evidence for every authored objective (provisional).')
            return {'previous_block':block.id,'previous_phase':row['phase'],'current':self.lesson.status()['current']}
        count,production=self.streak(block.id,row['phase'])
        if row['phase']=='practice' and count>=2 and production:
            self.lesson._advance_locked(block.id,'practice',evidence='2 distinct independent practice tasks including production (provisional).')
        elif row['phase']=='check' and readiness['ready']:
            self.lesson._advance_locked(block.id,'check',evidence='3 distinct independent check tasks including production (provisional).')
        else:return None
        return {'previous_block':block.id,'previous_phase':row['phase'],'current':self.lesson.status()['current']}

    def vocabulary_locked(self, row, ex, grade):
        """Only a known quiz target, not a guessed sense or arbitrary model claim."""
        target=ex.get('vocabulary_target')
        if not ex.get('practice_only') or not target or grade['result']=='ungraded':return None
        word,translation=target['text'],target['translation']
        matches=self.conn.execute('''select id,archived,translation from personal_vocabulary
            where profile_id=? and lookup_key=?''',(self.pid,key(word))).fetchall()
        exact=[r for r in matches if key(r['translation'])==key(translation)]
        if len(exact)>1:return None  # ambiguous sense; do not merge
        if exact:
            if exact[0]['archived']:return None
            vid=exact[0]['id']
        else:
            # The translation identifies the *card's* sense, not a verified dictionary definition.
            self.conn.execute('''insert into personal_vocabulary(profile_id,text,lookup_key,sense,sense_key,kind,translation,notes,source_payload)
                values(?,?,?,?,?,?,?,?,?) on conflict(profile_id,lookup_key,pos,sense_key) do nothing''',
                (self.pid,word,key(word),translation,key(translation),'multiword' if len(word.split())>1 else 'word',translation,
                 'Из учебной карточки; перевод требует проверки.',json.dumps({'source':'board_practice'},ensure_ascii=False)))
            found=self.conn.execute('''select id,archived,translation from personal_vocabulary where profile_id=? and lookup_key=? and pos='' and sense_key=?''',
                (self.pid,key(word),key(translation))).fetchone()
            if not found or found['archived'] or key(found['translation'])!=key(translation):return None
            vid=found['id']
        result='partial' if row['hint_used'] and grade['result']=='correct' else grade['result']
        self.conn.execute('''insert into vocabulary_observations(vocabulary_id,skill,result,evidence,event_key)
            values(?,?,?,?,?) on conflict(event_key) do nothing''',(vid,'recognition',result,grade['evidence'],f'exercise:{row["id"]}:recognition'))
        self.conn.execute('update personal_vocabulary set updated_at=current_timestamp where id=?',(vid,))
        return {'id':vid,'text':word,'skill':'recognition','result':result}
