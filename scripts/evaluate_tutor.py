"""Real-model evaluation with offline local or opt-in DeepSeek API inference. No persistent student DB."""
import argparse
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / 'benchmarks/quality_cases.json'


def load_suite(path=SUITE):
    suite = json.loads(path.read_text(encoding='utf-8'))
    cases = suite['cases'] + suite['grades']
    ids = [c['id'] for c in cases]
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate case IDs')
    return suite


def check(name, passed, detail=''):
    return {'name': name, 'pass': bool(passed), 'detail': detail}


def learning_state(t):
    """Use actual persisted state, not the LLM's assessment of its own behavior."""
    db = t.storage.conn
    pid = t.profile['id']
    return {
        'lesson': t.lesson.status(),
        'pending': t.exercises.pending(),
        'exercise_count': db.execute('select count(*) from exercises where profile_id=?',(pid,)).fetchone()[0],
        'answers': t.exercises.history(limit=100),
        'vocabulary': [dict(r) for r in db.execute('select * from personal_vocabulary where profile_id=? order by id',(pid,))],
        'observations': [dict(r) for r in db.execute('select o.* from vocabulary_observations o join personal_vocabulary v on v.id=o.vocabulary_id where v.profile_id=? order by o.id',(pid,))],
        'learning_events': [dict(r) for r in db.execute('select * from learning_events where profile_id=? order by id',(pid,))],
    }


class TraceModel:
    """Observe the existing runtime without changing sampling, prompt or cache behavior."""
    def __init__(self, model):
        self.model = model
        self.calls = []

    def __getattr__(self, name):
        return getattr(self.model, name)

    def stream(self, system, history, user, reference=""):
        record = {'kind':'chat','system':system,'history':history,'user':user,'reference':reference,'raw':''}
        self.calls.append(record)
        start = perf_counter()
        try:
            for part in self.model.stream(system, history, user, reference):
                if part and 'first_text_s' not in record:
                    record['first_text_s']=round(perf_counter()-start,4)
                record['raw'] += part
                yield part
        finally:
            record.update(wall_s=round(perf_counter()-start,4),finish_reason=self.model.last_finish_reason,
                          prompt_tokens=self.model.last_prompt_tokens,reused_tokens=self.model.last_reused)

    def _extraction(self, method, system, user, *args):
        record={'kind':method,'system':system,'user':user}
        self.calls.append(record)
        start=perf_counter()
        try:
            raw=getattr(self.model,method)(system,user,*args)
            record['raw']=raw
            return raw
        except Exception as exc:
            record['error']=f'{type(exc).__name__}: {exc}'
            raise
        finally:
            record['wall_s']=round(perf_counter()-start,4)

    def extract(self, system, user):
        return self._extraction('extract',system,user)

    def extract_structured(self, system, user, schema):
        return self._extraction('extract_structured',system,user,schema)


def run_dialog(case, session, events):
    state = session.handle({'action':'open','name':case['id'],'language':case['language'],'level':case['level']})
    if case['mode'] != 'study':
        state = session.handle({'action':'mode','mode':case['mode']})
    t = session.tutor
    checks = []
    if case.get('check_level'):
        effective = state['lesson']['current']['level'] if state['lesson'] and state['lesson']['current'] else None
        checks.append(check('selected_course_start_level',effective == case['level'],f"selected={case['level']}; actual={effective}"))
    turns=[]
    for i, step in enumerate(case['steps'], 1):
        action=step.get('action','chat')
        before=learning_state(t)
        events.clear()
        trace = getattr(t.llm, "calls", None) if isinstance(t.llm, TraceModel) else None
        if trace is not None: trace.clear()
        start=perf_counter()
        error=None
        try:
            request={'action':action}
            if action=='chat': request['text']=step['text']
            if action in ('answer','hint','cancel'):
                pending=before['pending']
                if not pending: raise ValueError('Scenario has no pending exercise')
                request.update(conversation_id=t.conversation_id,exercise_id=pending['id'],value=step.get('value',''))
            state=session.handle(request)
        except Exception as exc:
            error=f'{type(exc).__name__}: {exc}'
        elapsed=perf_counter()-start
        after=learning_state(t)
        board=[e['data'] for e in events if e['event']=='board']
        kinds=[e['type'] for e in board]
        text=''.join(e['text'] for e in events if e['event']=='text')
        metrics=dict(t.last_metrics) if action=='chat' and not error else {}
        c=[check('request_completed',error is None,error or '')]
        if action=='chat' and not error:
            c += [check('nonempty_reply',bool(text.strip())),
                  check('no_board_errors',metrics.get('board_errors')==0,str(metrics.get('board_diagnostics',[]))),
                  check('generation_finished',metrics.get('llm_finish_reason')=='stop' or metrics.get('direct_vocabulary') is True or metrics.get('direct_course') is True or metrics.get('direct_lesson') is True,str(metrics.get('llm_finish_reason'))),
                  check('no_protocol_in_visible_text',not re.search(r'</?ui>|(?m:^\s*exercise:[a-z_]+\s*$)',text)),
                  check('chat_did_not_grade',before['answers']==after['answers'])]
            if step.get('direct_lesson'):
                c.append(check('authored_lesson_used',metrics.get('direct_lesson') is True,str(metrics.get('direct_lesson'))))
            if step.get('reply_contains'):
                c.append(check('expected_teaching_content',all(v in text for v in step['reply_contains']),text[:400]))
            if step.get('required_event'):
                wanted={step['required_event'],step.get('alternative_event')}
                c.append(check('requested_component',bool(wanted & set(kinds)),str(kinds)))
            if step.get('no_offer'):
                c.append(check('no_unrelated_course_offer','course_offer' not in kinds and 'exercise' not in kinds,str(kinds)))
                c.append(check('no_unrelated_course_context',metrics.get('context_scope')!='course' and not metrics.get('direct_lesson'),str(metrics.get('orchestrator_action'))))
            if step.get('practice_only'):
                c.append(check('practice_not_course',bool(after['pending'] and after['pending'].get('practice_only')),str(after['pending'])))
                c.append(check('practice_preserves_course',before['lesson']==after['lesson']))
            if before['pending']:
                c.append(check('pending_exercise_preserved',before['pending']==after['pending']))
        if action=='answer' and not error:
            grade=next((e['data'] for e in events if e['event']=='result' and e['action']=='answer'),{})
            c.append(check('expected_grade',grade.get('result')==step['expected_grade'],str(grade.get('result'))))
            if step.get('expected_method'):
                c.append(check('expected_grading_method',grade.get('method')==step['expected_method'],str(grade.get('method'))))
        if 'expected_block' in step:
            current=after['lesson']['current'] or {}
            c.append(check('expected_block',current.get('id')==step['expected_block'],str(current)))
        if 'expected_phase' in step:
            current=after['lesson']['current'] or {}
            c.append(check('expected_phase',current.get('phase')==step['expected_phase'],str(current)))
        if 'expected_kind' in step:
            c.append(check('expected_kind',bool(after['pending'] and after['pending']['kind']==step['expected_kind']),str(after['pending'])))
        if 'expected_prompt' in step:
            c.append(check('expected_prompt',bool(after['pending'] and after['pending']['prompt']==step['expected_prompt']),str(after['pending'])))
        if 'max_llm_calls' in step:
            c.append(check('llm_call_budget',trace is not None and len(trace)<=step['max_llm_calls'],str(len(trace) if trace is not None else None)))
        if case['mode']=='free':
            c.append(check('free_talk_learning_state_unchanged',before==after))
        if action=='exercise' and not error:
            ex=after['pending']
            c.append(check('exercise_created',bool(ex)))
            if ex and case['level'] in ('A0','A1','A2'):
                # Presence of Cyrillic is a minimal signal; adequacy is a human criterion.
                c.append(check('beginner_instruction_contains_russian',bool(re.search('[А-Яа-яЁё]',ex['prompt']))))
        turns.append({'step':i,'input':step,'reply':text,'board':board,'pending':after['pending'],
                      'metrics':metrics,'llm_calls':list(trace) if trace is not None else [],'wall_s':round(elapsed,4),'error':error,'checks':c})
        checks.extend(c)
        if error: break
    return {'id':case['id'],'kind':'dialog','language':case['language'],'level':case['level'],'mode':case['mode'],
            'checks':checks,'turns':turns,'semantic_status':'needs_human_review'}


def run_grade(case,llm):
    from ai_tutor.inference.guided import grade_schema
    from ai_tutor.tutor.exercise import grading_prompt, RESULTS, validate_exercise, obj
    ex=validate_exercise({'kind':'free_response','prompt':case['prompt'],'items':[],'options':[],
        'answers':case['answers'],'hint':'Вспомни значение фразы.','criterion':case['criterion']})
    start=perf_counter(); raw=None; value=None; error=None
    try:
        raw=llm.extract_structured(grading_prompt(case['language']),json.dumps({'language':case['language'],'exercise':ex,'answer':case['answer']},ensure_ascii=False),grade_schema(RESULTS))
        value=obj(raw)
        valid=(set(value)=={'result','feedback','evidence'} and value['result'] in RESULTS and isinstance(value['feedback'],str) and bool(value['feedback'].strip()) and isinstance(value['evidence'],str) and bool(value['evidence'].strip()) and value['evidence'] in case['answer'])
    except Exception as exc:
        valid=False; error=f'{type(exc).__name__}: {exc}'
    checks=[check('grade_contract',valid,error or ''),check('expected_grade',valid and value['result']==case['expected'],f"expected={case['expected']}; actual={value.get('result') if isinstance(value,dict) else None}")]
    return {'id':case['id'],'kind':'grade','language':case['language'],'input':case,'output':value,'raw':raw,
            'wall_s':round(perf_counter()-start,4),'error':error,'checks':checks,'semantic_status':'feedback_needs_human_review'}


def summary(results):
    return {'cases':len(results),'cases_passing_automatic_checks':sum(all(c['pass'] for c in r['checks']) for r in results),
            'checks_passed':sum(c['pass'] for r in results for c in r['checks']),
            'checks_total':sum(len(r['checks']) for r in results),
            'semantic_review_pending':len(results),
            'failed_cases':[r['id'] for r in results if not all(c['pass'] for c in r['checks'])]}


def write_report(path, report):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+'.tmp')
    tmp.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str)+'\n',encoding='utf-8')
    tmp.replace(path)


def fingerprint(suite_path=SUITE):
    files=sorted(p for p in (ROOT/'src/ai_tutor').rglob('*.py'))
    files+=sorted((ROOT/'resources/knowledge').glob('*.json'))+sorted((ROOT/'resources/curriculum').glob('*.json'))+sorted((ROOT/'resources/pedagogy').glob('*.json'))+[suite_path,Path(__file__).resolve()]
    h=hashlib.sha256()
    for p in files:
        h.update(str(p.relative_to(ROOT)).encode()+b'\0'+p.read_bytes()+b'\0')
    return h.hexdigest()


def main():
    from ai_tutor.config import Config, MODELS
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--model',choices=MODELS,default=Config().model)
    p.add_argument('--provider', choices=('local','deepseek'), default='local')
    p.add_argument('--deepseek-model', choices=('deepseek-flash','deepseek-v4-pro'), default='deepseek-flash')
    p.add_argument('--deepseek-budget-usd', default='1.00')
    p.add_argument('--case',action='append',help='Run only this case ID (repeatable)')
    p.add_argument('--list',action='store_true',help='List cases without loading MLX')
    p.add_argument('--language',choices=('en','es'),help='Only evaluate the chosen language')
    p.add_argument('--orchestrator',action='store_true',help='Use separated turn planning and card generation')
    p.add_argument('--pedagogy',action='store_true',help='Enable the authored English A0 objective pilot')
    p.add_argument('--suite',choices=('baseline','pedagogy','model-comparison'),default='baseline')
    p.add_argument('--prompt-profile', choices=('v1','compact-v2'), default='v1')
    p.add_argument('--seed',type=int,default=42)
    p.add_argument('--output',type=Path)
    args=p.parse_args()
    suite_path={'baseline':SUITE,'pedagogy':ROOT/'benchmarks/pedagogy_cases.json','model-comparison':ROOT/'benchmarks/model_comparison_cases.json'}[args.suite]
    if args.suite in ('pedagogy','model-comparison') and not args.pedagogy: p.error('This suite requires --pedagogy')
    if args.suite=='model-comparison' and not args.orchestrator: p.error('Model comparison requires --orchestrator')
    suite=load_suite(suite_path)
    known={c['id'] for c in suite['cases']+suite['grades'] if not args.language or c['language']==args.language}
    if args.list:
        print('\n'.join(sorted(known)));return 0
    if args.case and not set(args.case)<=known:p.error('Unknown case: '+str(set(args.case)-known))
    os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1';os.environ['AI_TUTOR_GUIDED']='1'
    os.environ['AI_TUTOR_HOME']=str(ROOT)
    os.environ['AI_TUTOR_PROMPT_PROFILE']=args.prompt_profile
    os.environ['AI_TUTOR_ORCHESTRATOR']='1' if args.orchestrator else '0'
    os.environ['AI_TUTOR_PEDAGOGY']='1' if args.pedagogy else '0'
    from ai_tutor.desktop import DesktopSession
    from ai_tutor.memory.storage import Storage
    from ai_tutor.memory.extraction import Memory
    from ai_tutor.tutor.engine import Tutor
    from ai_tutor.tutor.knowledge import KnowledgeBase
    from ai_tutor.tutor.curriculum import Curriculum
    from ai_tutor.tutor.lexicon import LearningLexicon
    from ai_tutor.inference.provider import create_provider
    import random
    mx = None
    if args.provider == 'local':
        import mlx.core as mx
    elif not os.environ.get('DEEPSEEK_API_KEY', '').strip():
        p.error('Set DEEPSEEK_API_KEY before starting cloud evaluation')
    os.environ['AI_TUTOR_PROVIDER'] = args.provider
    os.environ['AI_TUTOR_DEEPSEEK_MODEL'] = args.deepseek_model
    os.environ['AI_TUTOR_DEEPSEEK_BUDGET_USD'] = args.deepseek_budget_usd
    config=replace(Config(), model=args.model,provider=args.provider,deepseek_model=args.deepseek_model,
                   deepseek_budget_usd=args.deepseek_budget_usd,max_tokens=768,knowledge=ROOT/'resources/knowledge')
    model_name = args.model if mx is not None else args.deepseek_model
    model_id = MODELS[args.model] if mx is not None else args.deepseek_model
    now=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    output=args.output or ROOT/'reports'/f'quality-{model_name}-{now}.json'
    if output.exists():p.error('Report already exists: '+str(output))
    packages={}
    for name in ('mlx','mlx-lm','llguidance','fsrs','mlx-optiq'):
        try: packages[name]=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError: packages[name]=None
    resources={}
    for path in (ROOT/'data/dictionary.db',ROOT/'data/learning_lexicon.db'):
        resources[path.name]={'present':path.is_file(),'bytes':path.stat().st_size if path.is_file() else None}
    if (mx is not None and packages['llguidance'] is None) or packages['fsrs'] is None:p.error('Install llguidance and fsrs in the existing environment before evaluation')
    report={'suite_version':suite['version'],'fingerprint':fingerprint(suite_path),'model':model_name,'model_id':model_id,'provider':args.provider,
        'structured_decoding':'local_guided' if mx is not None else 'api_json_with_validation',
        'seed_applied_to_model':mx is not None,
        'language_filter':args.language,'orchestrator':args.orchestrator,'pedagogy':args.pedagogy,'suite':args.suite,
        'prompt_profile':args.prompt_profile,'seed':args.seed,'context_tokens':config.context_tokens,'max_tokens':config.max_tokens,'guided':True,
        'prefix_cache_disabled':os.environ.get('AI_TUTOR_DISABLE_PREFIX_CACHE')=='1',
        'platform':platform.platform(),'packages':packages,'resources':resources,'results':[], 'complete':False}
    print('Loading',report['model_id'],flush=True)
    if mx is not None:
        mx.set_cache_limit(config.cache_bytes)
        mx.reset_peak_memory()
    llm=create_provider(config)
    report['mlx_peak_bytes_load']=int(mx.get_peak_memory()) if mx is not None else None
    knowledge=KnowledgeBase(config.knowledge); curriculum=Curriculum(config.knowledge.parent/'curriculum',config.knowledge)
    lexpath=ROOT/'data/learning_lexicon.db';lexicon=LearningLexicon(lexpath) if lexpath.is_file() else None
    write_report(output,report)
    for case in suite['cases']+suite['grades']:
        if args.language and case['language'] != args.language:continue
        if args.case and case['id'] not in args.case:continue
        # Same seed per case independent of which preceding cases were selected.
        case_seed=(args.seed+int(hashlib.sha256(case['id'].encode()).hexdigest()[:8],16))%(2**32)
        if mx is not None:
            mx.random.seed(case_seed)
            mx.reset_peak_memory()
        random.seed(case_seed);llm.reset()
        case_start=perf_counter()
        traced=TraceModel(llm)
        events=[]
        print('Running',case['id'],flush=True)
        try:
            with tempfile.TemporaryDirectory(prefix='ai-tutor-eval-') as tmp:
                storage=Storage(Path(tmp)/'test.db')
                try:
                    with redirect_stdout(sys.stderr):
                        if 'steps' in case:
                            def factory(a,s,profile,c):
                                # Match DesktopSession's text-mode settings; shared model only.
                                return Tutor(s,profile,traced,None,knowledge,Memory(s,traced),new=a.new,play=False,curriculum=curriculum,mode=a.mode,input_mode=a.input_mode,lexicon=lexicon,board_enabled=True,board_exercises=True,adaptive=True)
                            result=run_dialog(case,DesktopSession(storage,events.append,factory),events)
                        else:result=run_grade(case,traced)
                finally:storage.close()
        except Exception as exc:
            result={'id':case['id'],'kind':'dialog' if 'steps' in case else 'grade','error':f'{type(exc).__name__}: {exc}',
                    'checks':[check('case_executed',False,str(exc))],'semantic_status':'needs_human_review'}
        result['case_seed']=case_seed
        result['case_wall_s']=round(perf_counter()-case_start,4)
        result['mlx_active_bytes']=int(mx.get_active_memory()) if mx is not None else None
        result['mlx_peak_bytes_case']=int(mx.get_peak_memory()) if mx is not None else None
        if args.provider == 'deepseek':
            report['llm_usage']=llm.usage_snapshot()
        # On macOS ru_maxrss is bytes; on Linux it is KiB. RSS is not additive with MLX.
        import resource
        rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        report['peak_process_rss_bytes']=int(rss if sys.platform=='darwin' else rss*1024)
        report['results'].append(result);report['summary']=summary(report['results']);write_report(output,report)
        print('  '+('PASS automatic checks' if all(c['pass'] for c in result['checks']) else 'FAIL automatic checks'),flush=True)
    report['complete']=True;write_report(output,report)
    print(json.dumps(report['summary'],ensure_ascii=False,indent=2));print('Report:',output)
    return 0 if not report['summary']['failed_cases'] else 1


if __name__=='__main__':raise SystemExit(main())
