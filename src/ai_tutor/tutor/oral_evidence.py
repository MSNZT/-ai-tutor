"""V2 oral evidence and marathon eligibility. No model or audio dependencies.

Experimental, not connected to the desktop or V1 progression. Callers must
supply real observations from a trusted assessment pipeline, never LLM claims
without evidence. A context ID denotes an authored, distinct scenario.
"""
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[3] / 'resources/curriculum/v2'
MODALITIES = ('listening', 'speaking')
MODES = ('speaking_marathon', 'listening_marathon', 'immersion_marathon')
LEVELS = ('A0', 'A1', 'A2', 'B1', 'B2', 'C1')
# Coarse, optional assessment hypotheses, not diagnoses of language ability.
DIFFICULTY_TAGS = {
    'listening': ('main_idea','detail','sequence','inference','vocabulary','pragmatic_meaning'),
    'speaking': ('grammar','vocabulary','coherence','register','pragmatic_meaning','task_completion'),
}
DIFFICULTY_SCHEMA = """
create table if not exists v2_oral_difficulty_tags (
    observation_id integer primary key references v2_oral_observations(id) on delete cascade,
    tag text not null
)
"""


# A short separation window is a conservative product policy, not a
# scientifically validated retention threshold. It prevents restarting the
# application immediately after a hint from turning that hint into mastery.
ASSISTANCE_WINDOW=timedelta(days=1)
ASSISTANCE_ORDER={'hint':1,'model':2,'transcript':3,'translation':4}
ASSISTANCE_SCHEMA="""
create table if not exists v2_oral_assistance (
    session_id integer not null references v2_oral_sessions(id) on delete cascade,
    goal_id text not null,
    modality text not null check(modality in ('speaking','listening')),
    context_id text not null,
    event_id text not null,
    support text not null check(support in ('hint','model','transcript','translation')),
    observed_at text not null,
    primary key(session_id,goal_id,modality,context_id,event_id,support)
)
"""


class Pilot:
    def __init__(self, path=ROOT):
        self.language = 'en'
        self.goals = {}
        self.marathons = {}
        for filename in ('en_pilot_goals_01_04.json', 'en_pilot_goals_05_12.json', 'en_a0_extension.json', 'en_a1_opening.json', 'en_a2_opening.json', 'en_b1_opening.json', 'en_b2_opening.json', 'en_c1_opening.json'):
            data = json.loads((path / filename).read_text(encoding='utf-8'))
            if (data['version'], data['language']) != (2, self.language):
                raise ValueError('Invalid pilot version or language')
            for goal in data['goals']:
                if goal['id'] in self.goals:
                    raise ValueError('Duplicate goal')
                self.goals[goal['id']] = goal
            for m in data.get('marathons', [data['marathon']] if 'marathon' in data else []):
                if m['id'] in self.marathons:
                    raise ValueError('Duplicate marathon')
                self.marathons[m['id']] = m
        visited, visiting = set(), set()
        def visit(gid):
            if gid in visiting:
                raise ValueError('Cyclic goal prerequisites')
            if gid in visited:
                return
            visiting.add(gid)
            for dep in self.goals[gid]['prerequisites']:
                if dep not in self.goals:
                    raise ValueError('Unknown prerequisite')
                visit(dep)
            visiting.remove(gid)
            visited.add(gid)
        for gid, goal in self.goals.items():
            visit(gid)
            for skill in MODALITIES:
                required = goal['evidence'][skill]['required_distinct_contexts']
                if type(required) is not int or not 1 <= required <= len(goal['independent_contexts']):
                    raise ValueError('Invalid evidence threshold')
        for m in self.marathons.values():
            if m['level_ceiling'] not in LEVELS or not set(m['mode_options']) <= set(MODES):
                raise ValueError('Invalid marathon mode')
            for field in ('required_for_speaking','required_for_listening','optional_if_independently_demonstrated'):
                if not set(m[field]) <= self.goals.keys():
                    raise ValueError('Unknown marathon goal')

    def contexts(self, goal_id):
        # Stable authored slots within V2; changing their meaning requires a
        # new content version. Delayed probe is separate from the two slots.
        goal = self.goals[goal_id]
        return tuple(f'{goal_id}:transfer:{i+1}' for i in range(len(goal['independent_contexts']))) + (f'{goal_id}:delayed',)


SCHEMA = """
create table if not exists v2_oral_sessions (
    id integer primary key,
    profile_id integer not null references profiles(id) on delete cascade,
    version integer not null check(version=2),
    mode text not null check(mode in ('core','speaking_marathon','listening_marathon','immersion_marathon')),
    scope text not null,
    opened_at text not null,
    closed_at text
)
"""
OBS_SCHEMA = """
create table if not exists v2_oral_observations (
    id integer primary key,
    session_id integer not null references v2_oral_sessions(id) on delete cascade,
    goal_id text not null,
    modality text not null check(modality in ('speaking','listening')),
    context_id text not null,
    event_id text not null,
    result text not null check(result in ('exposure','success','difficulty','ungraded')),
    support text not null check(support in ('none','replay','hint','model','transcript','translation')),
    confidence text not null check(confidence in ('confirmed','uncertain')),
    assessor text not null check(assessor in ('deterministic','llm','human')),
    evidence text not null,
    observed_at text not null,
    unique(session_id,event_id,goal_id,modality)
)
"""


def utc_now():
    return datetime.now(timezone.utc)


class OralEvidence:
    def __init__(self, storage, profile_id, pilot=None, *, clock=utc_now, start_level='A0'):
        self.conn = storage.conn
        self.profile_id = profile_id
        self.pilot = pilot or Pilot()
        self.clock = clock
        if start_level not in LEVELS:
            raise ValueError('Unknown V2 starting level')
        self.start_level = start_level
        row = self.conn.execute('select target_language from profiles where id=?',(profile_id,)).fetchone()
        if row is None or row[0] != self.pilot.language:
            raise ValueError('No V2 pilot for this profile language')
        # Additive experimental tables. V1 migration version remains unchanged.
        with self.conn:
            self.conn.execute(SCHEMA)
            self.conn.execute(OBS_SCHEMA)
            # Preserve the old confidence contract, but distinguish explicit
            # high-confidence automatic acceptance from manual confirmation.
            if 'transcript_acceptance' not in {r[1] for r in self.conn.execute('pragma table_info(v2_oral_observations)')}:
                self.conn.execute("alter table v2_oral_observations add column transcript_acceptance text check(transcript_acceptance in ('manual','automatic'))")
            self.conn.execute(DIFFICULTY_SCHEMA)
            self.conn.execute(ASSISTANCE_SCHEMA)
            self.conn.execute('create index if not exists idx_v2_assistance_context on v2_oral_assistance(goal_id,modality,context_id,observed_at,session_id)')
            self.conn.execute('create index if not exists idx_v2_session_profile on v2_oral_sessions(profile_id,id)')
            self.conn.execute('create index if not exists idx_v2_obs_goal on v2_oral_observations(goal_id,modality,session_id,id)')

    def _now(self):
        value = self.clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError('Timezone-aware clock required')
        return value.astimezone(timezone.utc)

    def _session(self, session_id):
        row = self.conn.execute('select * from v2_oral_sessions where id=? and profile_id=?',(session_id,self.profile_id)).fetchone()
        if row is None or row['closed_at'] is not None:
            raise ValueError('No open session for this profile')
        return row

    def begin_core(self, goal_ids):
        ids = list(dict.fromkeys(goal_ids))
        if not ids or not set(ids) <= self.pilot.goals.keys():
            raise ValueError('Invalid core scope')
        return self._begin('core',{'goal_ids':ids,'start_level':self.start_level})

    def level_readiness(self, level):
        from .level_checkpoints_v2 import ANCHORS
        if level not in ANCHORS:
            raise ValueError('Unknown checkpoint level')
        goals=[g for g in self.pilot.goals if self.pilot.goals[g].get('level','A0')==level]
        missing=[]
        retention=[]
        for goal in goals:
            for skill in MODALITIES:
                status=self.status(goal,skill)
                if not status['demonstrated'] or status['repair_due']:
                    missing.append({'goal':goal,'modality':skill})
                if goal in ANCHORS[level] and not status['retained']:
                    retention.append({'goal':goal,'modality':skill})
        locked=not self.level_unlocked(level)
        return {'ready':bool(goals) and not locked and not missing and not retention,
                'missing':missing,'retention_missing':retention,'level_locked':locked}

    def level_completed(self, level):
        from .level_checkpoints_v2 import PLANS
        if level not in PLANS or not self.level_unlocked(level):
            return False
        return any(self.checkpoint_report(level,row['id'])['passed']
                   for row in self._checkpoint_sessions(level) if row['closed_at'] is not None)

    def course_report(self):
        """Read-only internal course progress; never a proficiency certificate."""
        from .level_checkpoints_v2 import PLANS
        levels=[]
        for level in LEVELS:
            goals=[g for g in self.pilot.goals if self.pilot.goals[g].get('level','A0')==level]
            statuses=[self.status(g,skill) for g in goals for skill in MODALITIES]
            levels.append({'level':level,'unlocked':self.level_unlocked(level),
                           'below_start':LEVELS.index(level)<LEVELS.index(self.start_level),
                           'goals':len(goals),'demonstrated_skills':sum(x['demonstrated'] for x in statuses),
                           'required_skills':len(statuses),'repair_due':sum(x['repair_due'] for x in statuses),
                           'retained_skills':sum(x['retained'] for x in statuses),
                           'checkpoint_passed':self.level_completed(level),
                           'latest_checkpoint':self.checkpoint_report(level)['state'] if level in PLANS else 'unavailable'})
        return {'levels':levels,'start_level':self.start_level,
                'current_level':self.study_levels()[-1],
                'learning_path_completed':all(row['checkpoint_passed'] for row in levels if not row['below_start']),
                'course_completed':all(row['checkpoint_passed'] for row in levels),
                'assessment':'internal_oral_course_not_certification'}

    def level_unlocked(self, level):
        if level not in LEVELS:
            raise ValueError('Unknown level')
        if level in ('A0',self.start_level):
            return True
        # The self-selected start is access, not demonstrated mastery.
        # Subsequent promotion still requires a genuine checkpoint.
        return self.level_completed(LEVELS[LEVELS.index(level)-1])

    def study_levels(self):
        return tuple(level for level in LEVELS[LEVELS.index(self.start_level):]
                     if self.level_unlocked(level))

    def prerequisite_assumed(self,goal):
        # Only dependencies below the chosen entry point are assumed.
        # No observation, grade, retention or marathon eligibility is created.
        level=self.pilot.goals[goal].get('level','A0')
        return LEVELS.index(level)<LEVELS.index(self.start_level)

    def a0_readiness(self):
        return self.level_readiness('A0')

    def a1_unlocked(self):
        return self.level_unlocked('A1')

    def begin_a0_checkpoint(self):
        return self.begin_checkpoint('A0')

    def a0_checkpoint_report(self, session_id=None):
        return self.checkpoint_report('A0',session_id)

    def begin_checkpoint(self, level):
        from .level_checkpoints_v2 import PLANS
        if not self.level_readiness(level)['ready']:
            raise ValueError('Итоговая практика пока недоступна: есть неподтверждённые или не закреплённые навыки.')
        return self._begin('core',{'goal_ids':list(dict.fromkeys(row[0] for row in PLANS[level])),
                                   'checkpoint':level.lower(),'checkpoint_version':1})

    def _checkpoint_sessions(self, level):
        sessions=self.conn.execute('select * from v2_oral_sessions where profile_id=? and version=2 order by id desc',
                                   (self.profile_id,))
        return [row for row in sessions if json.loads(row['scope']).get('checkpoint')==level.lower()
                and json.loads(row['scope']).get('checkpoint_version')==1]

    def checkpoint_report(self, level, session_id=None):
        from .level_checkpoints_v2 import PLANS, context
        if level not in PLANS:
            raise ValueError('Unknown checkpoint level')
        row=next((x for x in self._checkpoint_sessions(level) if session_id is None or x['id']==session_id),None)
        if row is None:
            return {'state':'not_taken','passed':False,'results':[]}
        observations=list(self.conn.execute('select * from v2_oral_observations where session_id=? order by id',(row['id'],)))
        results=[]
        for goal,kind,*_ in PLANS[level]:
            item=next((x for x in reversed(observations) if x['goal_id']==goal and x['modality']==kind and x['context_id']==context(level,goal,kind)),None)
            acceptable=('none','replay') if kind=='listening' else ('none',)
            success=bool(item and item['result']=='success' and item['confidence']=='confirmed' and item['support'] in acceptable)
            results.append({'goal':goal,'modality':kind,'result':item['result'] if item else 'unassessed',
                            'support':item['support'] if item else None,'success':success})
        closed=row['closed_at'] is not None
        passed=closed and all(x['success'] for x in results)
        return {'state':'passed' if passed else 'incomplete' if not closed or any(x['result']=='unassessed' for x in results) else 'needs_practice',
                'passed':passed,'session_id':row['id'],'closed':closed,'results':results}

    def _begin(self, mode, scope):
        with self.conn:
            return self.conn.execute('insert into v2_oral_sessions(profile_id,version,mode,scope,opened_at) values(?,2,?,?,?)',
                (self.profile_id,mode,json.dumps(scope,ensure_ascii=False),self._now().isoformat())).lastrowid

    def end(self, session_id):
        self._session(session_id)
        with self.conn:
            self.conn.execute('update v2_oral_sessions set closed_at=? where id=?',(self._now().isoformat(),session_id))

    def remember_assistance(self,session_id,*,goal_id,modalities,context_id,event_id,support):
        """Persist disclosure before returning help to the learner.

        Only authored core transfer/retrieval contexts need this guard.
        Conversation and checkpoint contexts never fill those evidence slots.
        """
        session=self._session(session_id)
        scope=json.loads(session['scope'])
        if (session['mode']!='core' or scope.get('checkpoint') or
                goal_id not in scope['goal_ids'] or context_id not in self.pilot.contexts(goal_id)):
            raise ValueError('Invalid assistance context')
        skills=tuple(dict.fromkeys(modalities))
        if not skills or not set(skills)<=set(MODALITIES) or support not in ASSISTANCE_ORDER:
            raise ValueError('Invalid assistance')
        if not isinstance(event_id,str) or not event_id.strip() or len(event_id)>200:
            raise ValueError('Invalid assistance event ID')
        now=self._now().isoformat()
        with self.conn:
            self.conn.executemany(
                """insert into v2_oral_assistance(session_id,goal_id,modality,context_id,event_id,support,observed_at)
                   values(?,?,?,?,?,?,?)
                   on conflict(session_id,goal_id,modality,context_id,event_id,support)
                   do update set observed_at=max(observed_at,excluded.observed_at)""",
                ((session_id,goal_id,skill,context_id,event_id,support,now) for skill in skills))

    def recent_assistance(self,goal_id,modality,context_id):
        """Return strongest unexpired support for this exact profile/skill/slot."""
        if goal_id not in self.pilot.goals or modality not in MODALITIES or context_id not in self.pilot.contexts(goal_id):
            raise ValueError('Invalid assistance lookup')
        cutoff=(self._now()-ASSISTANCE_WINDOW).isoformat()
        rows=self.conn.execute(
            """select a.support from v2_oral_assistance a join v2_oral_sessions s on s.id=a.session_id
               where s.profile_id=? and s.version=2 and a.goal_id=? and a.modality=?
                 and a.context_id=? and a.observed_at>?""",
            (self.profile_id,goal_id,modality,context_id,cutoff))
        return max((row['support'] for row in rows),key=ASSISTANCE_ORDER.__getitem__,default='none')

    def record(self, session_id, *, goal_id, modality, context_id, event_id,
               result, support, confidence, assessor, evidence, difficulty_tag=None, transcript_acceptance=None):
        """Trusted application event, not a direct public model tool.

        Exposure is recorded separately for each modality. Replays are allowed
        for listening evidence, but model answers/hints/transcripts are not.
        Duplicate identical events are idempotent; conflicting replays fail.
        """
        session = self._session(session_id)
        scope = json.loads(session['scope'])
        if goal_id not in scope['goal_ids'] or modality not in MODALITIES:
            raise ValueError('Observation outside session scope')
        if session['mode']=='speaking_marathon' and modality!='speaking' or session['mode']=='listening_marathon' and modality!='listening':
            raise ValueError('Observation outside marathon modality')
        if scope.get('checkpoint'):
            from .level_checkpoints_v2 import PLANS, context
            level=scope['checkpoint'].upper()
            if (goal_id,modality) not in {(x[0],x[1]) for x in PLANS[level]} or context_id!=context(level,goal_id,modality) or result=='exposure':
                raise ValueError('Invalid checkpoint observation')
        elif session['mode']!='core':
            mid=scope['marathon_id']
            if context_id!=f'{goal_id}:conversation:{mid.rsplit(".",1)[-1]}':
                raise ValueError('Marathon cannot write transfer or delayed evidence')
        elif context_id not in self.pilot.contexts(goal_id):
            # Practice conversations are separate from authored transfer
            # slots. They can identify repair needs, never fill a missing
            # transfer slot or count as a delayed retrieval probe.
            from .pilot_dialogues_v2 import CONVERSATIONS, goals_for
            if session['mode']=='core':
                allowed_contexts={f'{goal_id}:conversation:{p[0]}' for p in CONVERSATIONS if goal_id in goals_for(p)}
            else:
                mid=scope['marathon_id']
                allowed_contexts={f'{goal_id}:conversation:{mid.rsplit(".",1)[-1]}'}
            if context_id not in allowed_contexts:
                raise ValueError('Unknown authored context')
        if not isinstance(event_id,str) or not event_id.strip() or len(event_id)>200:
            raise ValueError('Invalid event ID')
        if not isinstance(evidence,str) or not evidence.strip() or len(evidence)>4000:
            raise ValueError('Observed evidence required')
        if result not in ('exposure','success','difficulty','ungraded') or support not in ('none','replay','hint','model','transcript','translation') or confidence not in ('confirmed','uncertain') or assessor not in ('deterministic','llm','human'):
            raise ValueError('Invalid observation')
        if result in ('success','difficulty') and confidence!='confirmed':
            raise ValueError('Uncertain assessment must be ungraded')
        if session['mode']!='core' and result=='exposure':
            raise ValueError('Marathon cannot introduce new goals')
        if difficulty_tag is not None and (result!='difficulty' or confidence!='confirmed' or difficulty_tag not in DIFFICULTY_TAGS[modality] or scope.get('checkpoint')):
            raise ValueError('Invalid difficulty tag')
        if transcript_acceptance not in (None,'manual','automatic'):
            raise ValueError('Invalid transcript acceptance')
        if transcript_acceptance is not None and (confidence!='confirmed' or assessor!='llm' or result=='exposure'):
            raise ValueError('Invalid transcript acceptance for observation')
        if transcript_acceptance=='automatic' and scope.get('checkpoint'):
            raise ValueError('Checkpoint requires manual acceptance')
        values=(session_id,goal_id,modality,context_id,event_id,result,support,confidence,assessor,evidence)
        with self.conn:
            self.conn.execute('begin immediate')
            old=self.conn.execute('select session_id,goal_id,modality,context_id,event_id,result,support,confidence,assessor,evidence from v2_oral_observations where session_id=? and event_id=? and goal_id=? and modality=?',
                                  (session_id,event_id,goal_id,modality)).fetchone()
            if old:
                if tuple(old)!=values:
                    raise ValueError('Conflicting duplicate event')
                prior_acceptance=self.conn.execute('select transcript_acceptance from v2_oral_observations where session_id=? and event_id=? and goal_id=? and modality=?',(session_id,event_id,goal_id,modality)).fetchone()[0]
                if prior_acceptance!=transcript_acceptance:
                    raise ValueError('Conflicting duplicate transcript acceptance')
                old_tag=self.conn.execute('select t.tag from v2_oral_difficulty_tags t join v2_oral_observations o on o.id=t.observation_id where o.session_id=? and o.event_id=? and o.goal_id=? and o.modality=?',(session_id,event_id,goal_id,modality)).fetchone()
                if (old_tag[0] if old_tag else None)!=difficulty_tag:
                    raise ValueError('Conflicting duplicate difficulty tag')
                return False
            if (result=='success' and support in (('none','replay') if modality=='listening' else ('none',))
                    and context_id in self.pilot.contexts(goal_id)
                    and self.recent_assistance(goal_id,modality,context_id)!='none'):
                raise ValueError('Recently assisted context cannot establish independent success')
            if result!='exposure' and not self._introduced(goal_id,modality):
                raise ValueError('Introduce material before assessing it')
            obs=self.conn.execute('insert into v2_oral_observations(session_id,goal_id,modality,context_id,event_id,result,support,confidence,assessor,evidence,observed_at) values(?,?,?,?,?,?,?,?,?,?,?)',
                              (*values,self._now().isoformat()))
            if transcript_acceptance is not None:
                self.conn.execute('update v2_oral_observations set transcript_acceptance=? where id=?',(transcript_acceptance,obs.lastrowid))
            if difficulty_tag is not None:
                self.conn.execute('insert into v2_oral_difficulty_tags(observation_id,tag) values(?,?)',(obs.lastrowid,difficulty_tag))
        return True

    def _rows(self, goal_id, modality):
        return list(self.conn.execute('select o.*,s.mode as session_mode from v2_oral_observations o join v2_oral_sessions s on s.id=o.session_id where s.profile_id=? and s.version=2 and o.goal_id=? and o.modality=? order by o.id',
                                      (self.profile_id,goal_id,modality)))

    def learning_focus(self, goal_id, modality):
        """Bounded, profile-local summary of current unresolved observations.

        No raw transcripts, model prose or other goals are returned. Only a
        verified independent authored transfer/delayed success clears the
        preceding focus. A supported success or a practice conversation
        does not establish recovery in an independent context.
        """
        if goal_id not in self.pilot.goals or modality not in MODALITIES:
            raise ValueError('Invalid goal/modality')
        rows=self.conn.execute(
            """select o.id,o.session_id,o.context_id,o.result,o.support,s.mode as session_mode,t.tag
               from v2_oral_observations o join v2_oral_sessions s on s.id=o.session_id
               left join v2_oral_difficulty_tags t on t.observation_id=o.id
               where s.profile_id=? and s.version=2 and o.goal_id=? and o.modality=?
                 and o.confidence='confirmed' and o.result in ('difficulty','success')
               order by o.id desc limit 12""",(self.profile_id,goal_id,modality))
        acceptable={'none','replay'} if modality=='listening' else {'none'}
        contexts=set(self.pilot.contexts(goal_id))
        difficulty=0
        supported=0
        sessions=set()
        tagged={}
        for row in rows:
            if row['result']=='success' and row['support'] in acceptable:
                if row['session_mode']=='core' and row['context_id'] in contexts:
                    break
                continue
            if row['result']=='success':
                supported+=1
                continue
            difficulty+=1
            sessions.add(row['session_id'])
            tag=row['tag']
            if tag in DIFFICULTY_TAGS[modality]:
                item=tagged.setdefault(tag,{'tag':tag,'observations':0,'sessions':set()})
                item['observations']+=1
                item['sessions'].add(row['session_id'])
        tags=[{'tag':item['tag'],'observations':item['observations'],
               'sessions':len(item['sessions']),
               'repeated_across_sessions':len(item['sessions'])>=2}
              for item in sorted(tagged.values(),key=lambda x:(-len(x['sessions']),-x['observations'],x['tag']))]
        return {'difficulty_observations':difficulty,'difficulty_sessions':len(sessions),
                'supported_successes':supported,'tags':tags[:3]}

    def _introduced(self, goal_id, modality):
        return any(r['result']=='exposure' for r in self._rows(goal_id,modality))

    def status(self, goal_id, modality):
        if goal_id not in self.pilot.goals or modality not in MODALITIES:
            raise ValueError('Invalid goal/modality')
        rows=self._rows(goal_id,modality)
        exposures=[r for r in rows if r['result']=='exposure']
        acceptable={'none','replay'} if modality=='listening' else {'none'}
        independent=[r for r in rows if r['result']=='success' and r['confidence']=='confirmed' and r['support'] in acceptable]
        # Distinct authored scenario IDs, not number of attempts.
        transfer=[r for r in independent if r['session_mode']=='core' and r['context_id'].endswith(tuple(f':transfer:{i+1}' for i in range(len(self.pilot.goals[goal_id]['independent_contexts']))))]
        contexts={r['context_id'] for r in transfer}
        threshold=self.pilot.goals[goal_id]['evidence'][modality]['required_distinct_contexts']
        demonstrated=len(contexts)>=threshold
        established_at=None
        observed=set()
        for row in transfer:
            observed.add(row['context_id'])
            if len(observed)>=threshold:
                established_at=datetime.fromisoformat(row['observed_at'])
                break
        retained=bool(established_at and any(r['session_mode']=='core' and r['context_id']==f'{goal_id}:delayed' and datetime.fromisoformat(r['observed_at'])>=established_at+timedelta(days=1) for r in independent))
        repair_due=False
        authored=set(self.pilot.contexts(goal_id))
        for row in rows:
            if row['confidence']!='confirmed' or row['result'] not in ('success','difficulty'):
                continue
            if row['result']=='difficulty' or row['support'] not in acceptable:
                repair_due=True
            elif row['session_mode']=='core' and row['context_id'] in authored:
                repair_due=False
        return {'introduced':bool(exposures),'independent_contexts':len(contexts),'demonstrated':demonstrated,
                'retained':retained,'repair_due':repair_due,
                'delayed_due':bool(established_at and not retained and self._now()>=established_at+timedelta(days=1))}

    def marathon_scope(self, marathon_id, mode):
        m=self.pilot.marathons[marathon_id]
        if mode not in MODES or mode not in m['mode_options']:
            raise ValueError('Invalid marathon mode')
        skills=MODALITIES if mode=='immersion_marathon' else ('speaking',) if mode=='speaking_marathon' else ('listening',)
        required_by_skill={skill:list(m[f'required_for_{skill}']) for skill in skills}
        missing={skill:[g for g in required if not self.status(g,skill)['demonstrated'] or self.status(g,skill)['repair_due']] for skill,required in required_by_skill.items()}
        required=list(dict.fromkeys(g for gs in required_by_skill.values() for g in gs))
        # For immersion, every included goal must be independently demonstrated
        # in BOTH modalities, even if future marathon requirements differ.
        if len(skills)>1:
            for skill in skills:
                missing[skill]=[g for g in required if not self.status(g,skill)['demonstrated'] or self.status(g,skill)['repair_due']]
        optional=[g for g in m['optional_if_independently_demonstrated'] if all(self.status(g,s)['demonstrated'] and not self.status(g,s)['repair_due'] for s in skills)]
        level_locked=not self.level_unlocked(m['level_ceiling'])
        ready=not level_locked and not any(missing.values())
        goal_ids=list(dict.fromkeys(required+optional)) if ready else []
        return {'ready':ready,'missing':missing,'level_locked':level_locked,'marathon_id':marathon_id,'level_ceiling':m['level_ceiling'],
                'goal_ids':goal_ids,'modalities':list(skills),'scenario':m['scenario'],'language_policy':m['language_policy'],
                'chunks':list(dict.fromkeys(chunk for g in goal_ids for chunk in self.pilot.goals[g]['introduced_chunks']))}

    def begin_marathon(self, marathon_id, mode):
        scope=self.marathon_scope(marathon_id,mode)
        if not scope['ready']:
            raise ValueError('Marathon prerequisites not demonstrated')
        return self._begin(mode,scope)
