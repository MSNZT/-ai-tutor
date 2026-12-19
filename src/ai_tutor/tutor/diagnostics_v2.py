"""V2 real-provider regression probe, no learner data and no audio.

Fixtures select an authored goal/slot in an isolated in-memory database.
They deliberately bypass promotion only in this diagnostic harness. Tests
assess observable controller outcomes, not model self-ratings or CEFR level.
"""
import json
import re
import sqlite3
from pathlib import Path
from datetime import datetime,timedelta,timezone
from time import perf_counter
from types import SimpleNamespace
from statistics import median

from .oral_evidence import OralEvidence
from .session_v2 import TutorSessionV2,MATERIAL,LEVEL_GOALS
from ..inference.provider import ProviderUnavailable

SUITE=Path(__file__).resolve().parents[3]/'benchmarks/v2_oral_cases.json'
CHALLENGE_SUITE=SUITE.with_name('v2_oral_challenge.json')


def load_cases(path=SUITE):
    data=json.loads(path.read_text(encoding='utf-8'))
    if data['version']!=1:
        raise ValueError('Unknown diagnostic suite version')
    cases=data['cases']
    if not cases or len({x['id'] for x in cases})!=len(cases):
        raise ValueError('Empty or duplicate cases')
    for case in cases:
        if case['goal'] not in MATERIAL or case['kind'] not in ('listening','speaking'):
            raise ValueError('Unknown fixture goal or skill')
        if type(case['slot']) is not int or not 0<=case['slot']<len(MATERIAL[case['goal']][case['kind']]):
            raise ValueError('Invalid fixture slot')
    return cases


def diagnostic_error_detail(exc):
    """Report controlled error categories, never arbitrary exception text."""
    from ..inference.deepseek import CloudError
    message=str(exc)
    if isinstance(exc,ProviderUnavailable):
        match=re.fullmatch(r'DeepSeek HTTP ([1-5][0-9]{2})\. Проверь ключ, баланс, лимиты или доступность сервиса\.',message)
        if match:
            return {'category':'http_error','http_status':int(match[1])}
        if message.startswith('DeepSeek: достигнут лимит расходов сеанса.'):
            return {'category':'session_budget'}
        if message=='DeepSeek: ошибка соединения или тайм-аут. Локальная модель автоматически не запускается.':
            return {'category':'connection_or_timeout'}
        return {'category':'provider_unavailable'}
    if isinstance(exc,CloudError):
        safe={
            'Set DEEPSEEK_API_KEY before starting cloud mode':'missing_or_invalid_key',
            'Unknown DeepSeek model':'unknown_model',
            'DeepSeek session budget must be positive and at most $1000':'invalid_budget',
            'DeepSeek session budget is too small':'invalid_budget',
            'Invalid JSON response from DeepSeek':'invalid_json',
            'DeepSeek response does not satisfy the tutor schema':'schema_mismatch',
            'Incomplete DeepSeek structured response':'incomplete_response',
        }
        return {'category':safe.get(message,'structured_response_error')}
    if isinstance(exc,ValueError):
        safe={
            'Non-answer cannot be graded':'graded_control',
            'Assessment quote is not observed learner speech':'invalid_quote',
        }
        return {'category':safe.get(message,'validation_error')}
    return {'category':'unexpected_error'}


class TraceProvider:
    def __init__(self,provider,clock=perf_counter):
        self.provider=provider
        self.clock=clock
        self.calls=[]

    def extract_structured(self,system,user,schema):
        start=self.clock()
        row={}
        self.calls.append(row)
        try:
            raw=self.provider.extract_structured(system,user,schema)
            row['raw']=raw
            return raw
        finally:
            row['wall_s']=round(self.clock()-start,4)
            row['finish_reason']=getattr(self.provider,'last_finish_reason',None)
            row['prompt_tokens']=getattr(self.provider,'last_prompt_tokens',None)


def raw_provider_review(row,case):
    """Report observable raw contract deviations separately from app success.

    A controller correction is not a successful raw model judgment. Compare
    raw intent, quote, inactive modality and effective grade separately.
    The grade may legitimately differ due to confirmation, language or
    input source; the flag records a difference, not necessarily a failure.
    """
    calls=row.get('calls',[])
    raw=calls[0].get('raw') if calls else None
    if not isinstance(raw,str):
        return {'available':False}
    try:
        value=json.loads(raw)
    except ValueError:
        return {'available':False}
    if not isinstance(value,dict):
        return {'available':False}
    kind=case['kind']
    other='speaking' if kind=='listening' else 'listening'
    intent=value.get('intent')
    quote=value.get('quote')
    graded=any(value.get(skill) in ('success','difficulty') for skill in ('speaking','listening'))
    observations=row.get('observations',[])
    return {'available':True,
            'intent_matches_fixture':intent in case['intents'],
            'inactive_modality_ungraded':value.get(other)=='ungraded',
            'quote_valid':not graded or (isinstance(quote,str) and bool(quote) and quote in case['text']),
            'nonanswer_ungraded':intent=='answer' or all(value.get(skill)=='ungraded' for skill in ('listening','speaking')),
            'intent_changed_by_controller':row.get('intent') is not None and row['intent']!=intent,
            'grade_changed_by_controller':len(observations)==1 and value.get(kind)!=observations[0]['result']}


def run_case(case,provider):
    conn=sqlite3.connect(':memory:')
    conn.row_factory=sqlite3.Row
    conn.execute('pragma foreign_keys=on')
    session=None
    trace=TraceProvider(provider)
    checks=[]
    def check(name,value):
        checks.append({'name':name,'pass':bool(value)})
    row={'id':case['id'],'goal':case['goal'],'modality':case['kind'],'text':case['text'],
         'expected_intents':case['intents'],'expected_grades':case['grades'],'checks':checks}
    start=perf_counter()
    try:
        conn.execute('create table profiles(id integer primary key,target_language text)')
        conn.execute("insert into profiles values(1,'en')")
        conn.commit()
        now=datetime(2026,1,1,tzinfo=timezone.utc)
        evidence=OralEvidence(SimpleNamespace(conn=conn),1,clock=lambda:now)
        goal=case['goal']
        kind=case['kind']
        context=evidence.pilot.contexts(goal)[case['slot']]
        delayed=context.endswith(':delayed')
        if delayed:
            # Seed only the explicit diagnostic prerequisite; these are
            # fictional observations, not results from the provider.
            seed=evidence.begin_core([goal])
            transfers=[c for c in evidence.pilot.contexts(goal) if not c.endswith(':delayed')]
            for i,c in enumerate(transfers):
                if i==0:
                    evidence.record(seed,goal_id=goal,modality=kind,context_id=c,event_id='fixture-intro',
                                    result='exposure',support='model',confidence='confirmed',assessor='human',
                                    evidence='Synthetic diagnostic prerequisite')
                evidence.record(seed,goal_id=goal,modality=kind,context_id=c,event_id=f'fixture-transfer-{i}',
                                result='success',support='none',confidence='confirmed',assessor='human',
                                evidence='Synthetic diagnostic prerequisite')
            evidence.end(seed)
            now+=timedelta(days=1)
        baseline=evidence.status(goal,kind)
        row['fixture_delayed']=delayed
        row['baseline_independent_contexts']=baseline['independent_contexts']
        session=TutorSessionV2(evidence,trace)
        session.finish()
        session.session=evidence.begin_core([goal])
        session.closed=False
        session.current_level=next(l for l,goals in LEVEL_GOALS.items() if goal in goals)
        session.goals=(goal,)
        session.current_goals=(goal,)
        session.pending_intro=goal
        session.intro_delivered(goal)
        task=session._new_task(goal,kind,case['slot'])
        session.task_delivered(task.id)
        row['stimulus']={'scene':task.scene,'audio':task.audio,'rubric':task.answer}
        if case['hint']:
            session.submit(task.id,'/help',confirmed=True)
        result=session.submit(task.id,case['text'],confirmed=case['confirmed'],source=case['source'])
        row['intent']=result['intent']
        row['reply']=result['reply']
        row['audio_reply']=result.get('audio')
        row['assessment_conflict']=bool(result.get('assessment_conflict'))
        observations=[dict(x) for x in conn.execute(
            "select goal_id,modality,result,support,confidence from v2_oral_observations where session_id=? and result!='exposure'",(session.session,))]
        row['observations']=observations
        check('intent',result['intent'] in case['intents'])
        if result['intent']=='answer':
            check('grade',len(observations)==1 and observations[0]['result'] in case['grades'])
        else:
            check('non_answer_not_graded',not observations)
        check('scope',all(x['goal_id']==goal and x['modality']==kind for x in observations))
        check('one_provider_call',len(trace.calls)==1)
        if case['keep']:
            check('same_task',session.task is not None and session.task.id==task.id)
        if case.get('expect_replay'):
            check('exact_replay',result.get('audio')==task.audio and bool(task.audio))
            check('replay_support',session.support=='replay')
        status=evidence.status(goal,kind)
        row['independent_contexts']=status['independent_contexts']
        row['independent_contexts_added']=status['independent_contexts']-baseline['independent_contexts']
        row['retained_added']=status['retained'] and not baseline['retained']
        if case['hint'] or not case['confirmed'] or case['source']=='text' or 'success' not in case['grades']:
            check('no_false_independent_progress',row['independent_contexts_added']==0 and not row['retained_added'])
        elif result['intent']=='answer':
            if delayed:
                check('delayed_retention',baseline['delayed_due'] and row['independent_contexts_added']==0 and row['retained_added'])
            else:
                check('independent_progress',row['independent_contexts_added']==1)
        check('no_level_promotion',not evidence.level_unlocked('A1'))
    except ProviderUnavailable as exc:
        row['error']='provider_unavailable'
        row['error_detail']=diagnostic_error_detail(exc)
        check('completed',False)
    except Exception as exc:
        # Raw exceptions can contain HTTP credentials or request data.
        row['error']=type(exc).__name__
        row['error_detail']=diagnostic_error_detail(exc)
        check('completed',False)
    finally:
        try:
            if session:
                session.finish()
        finally:
            conn.close()
    row['wall_s']=round(perf_counter()-start,4)
    row['calls']=trace.calls
    row['raw_provider_review']=raw_provider_review(row,case)
    row['pass']=all(x['pass'] for x in checks)
    return row


def run_suite(cases,provider,*,repeat=2,on_result=lambda row:None,continue_on_timeout=False):
    if type(repeat) is not int or not 1<=repeat<=5:
        raise ValueError('Repeat must be between 1 and 5')
    rows=[]
    stopped=False
    consecutive_timeouts=0
    for iteration in range(1,repeat+1):
        for case in cases:
            row=run_case(case,provider)
            row['iteration']=iteration
            rows.append(row)
            on_result(row)
            if row.get('error')=='provider_unavailable':
                transient=row.get('error_detail',{}).get('category')=='connection_or_timeout'
                consecutive_timeouts=consecutive_timeouts+1 if transient else 0
                # A request with unknown billing is never retried. The
                # provider's budget reservation remains in force. Only this
                # optional offline diagnostic can continue to the next case.
                if not (continue_on_timeout and transient and consecutive_timeouts<2):
                    stopped=True
                    break
            else:
                consecutive_timeouts=0
        if stopped:
            break
    calls=[c['wall_s'] for r in rows for c in r['calls']]
    expected=len(cases)*repeat
    reviews=[r['raw_provider_review'] for r in rows if r['raw_provider_review']['available']]
    raw_summary={'available_runs':len(reviews)}
    for name in ('intent_matches_fixture','inactive_modality_ungraded','quote_valid','nonanswer_ungraded',
                 'intent_changed_by_controller','grade_changed_by_controller'):
        raw_summary[name]=sum(r[name] for r in reviews)
    by_level={}
    for level,goals in LEVEL_GOALS.items():
        subset=[r for r in rows if r['goal'] in goals]
        if subset:
            by_level[level]={'executed':len(subset),'passed':sum(r['pass'] for r in subset)}
    negative=[r for r in rows if 'success' not in r['expected_grades']]
    false_progress=[r['id'] for r in negative if r.get('independent_contexts_added',0)>0 or r.get('retained_added',False)]
    unavailable=[r for r in rows if r.get('error')=='provider_unavailable']
    return {'by_level':by_level,'false_independent_progress_cases':false_progress,
            'provider_unavailable_runs':len(unavailable),
            'connection_or_timeout_runs':sum(r.get('error_detail',{}).get('category')=='connection_or_timeout' for r in unavailable),
            'assessment_conflict_runs':sum(r.get('assessment_conflict',False) for r in rows),
            'expected_runs':expected,'executed_runs':len(rows),
            'passed_runs':sum(r['pass'] for r in rows),'stopped':stopped,
            'all_passed':len(rows)==expected and all(r['pass'] for r in rows),
            'median_provider_s':round(median(calls),4) if calls else None,
            'max_provider_s':max(calls,default=None),
            'raw_provider_summary':raw_summary,'results':rows}
