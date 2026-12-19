"""Versioned local snapshots for ordinary native V2 lessons.

Evidence remains authoritative. Never replay an assessment whose event was
already committed, even if the worker died before writing its next snapshot.
No model/provider objects, raw audio, secrets, or Python callbacks are stored.
"""
import json
from dataclasses import asdict

VERSION = 1
SCHEMA = """
create table if not exists v2_lesson_resume (
    profile_id integer primary key references profiles(id) on delete cascade,
    session_id integer not null unique references v2_oral_sessions(id) on delete cascade,
    version integer not null,
    payload text not null,
    updated_at text not null
)
"""
SCALARS = ('current_level','turn_count','prior_level_review_turns','conversation_index',
           'dialogue_budget','marathon_followup','delivered','support','last_goal',
           'pending_intro','feedback','practice_preference','explanation_preference')
LISTS = ('history','conversation_history','conversation_results','recent_tutor_replies')
SETS = ('conversation_seen','dialogue_move_ids','deferred')
KEYSETS = ('attempted','tainted','guided_retries','skipped_contexts','cooldown_contexts')
VIEW = ('draft','draft_source','reply','last_feedback','last_feedback_goal','note','transcript','scene','goal_title','visible_task',
        'history','last_practice','pronunciation_result')


class LessonResume:
    def __init__(self,evidence):
        self.evidence=evidence
        self.conn=evidence.conn
        self.profile=evidence.profile_id
        with self.conn:
            self.conn.execute(SCHEMA)

    def load(self):
        row=self.conn.execute(
            """select r.session_id,r.version,r.payload from v2_lesson_resume r
               join v2_oral_sessions s on s.id=r.session_id
               where r.profile_id=? and s.profile_id=? and s.closed_at is null
                 and s.mode='core'""",(self.profile,self.profile)).fetchone()
        if row is None:
            return None
        if row[1]!=VERSION:
            raise ValueError('Несовместимая версия сохранённого урока.')
        data=json.loads(row[2])
        if not isinstance(data,dict):
            raise ValueError('Некорректное сохранение урока.')
        return row[0],data

    def load_for_start_level(self):
        saved=self.load()
        if saved is None:
            return None
        sid,data=saved
        scope=json.loads(self.evidence._session(sid)['scope'])
        # Legacy scopes implicitly began at A0. They may be wrong for an
        # advanced profile. Close only the obsolete visit, keep observations.
        if scope.get('start_level','A0')!=self.evidence.start_level:
            with self.conn:
                self.conn.execute('update v2_oral_sessions set closed_at=? where id=? and profile_id=?',
                                  (self.evidence._now().isoformat(),sid,self.profile))
                self.conn.execute('delete from v2_lesson_resume where profile_id=? and session_id=?',
                                  (self.profile,sid))
            return None
        return saved

    def save(self,adapter):
        s=adapter.session
        if s.closed:
            self.clear(s.session)
            return
        if s.marathon or s.checkpoint:
            raise ValueError('Only ordinary lessons can be saved here')
        self.evidence._session(s.session)
        core={k:getattr(s,k) for k in SCALARS+LISTS}
        core.update({k:sorted(getattr(s,k)) for k in SETS+KEYSETS})
        core.update(task=asdict(s.task) if s.task else None,goals=list(s.goals),
            conversation=s.conversation,last_review_turn=s.last_review_turn,attempt_counts=[[list(k),v] for k,v in s.attempt_counts.items()],
            help_counts=s.help_counts,last_conversation_report=s.last_conversation_report)
        if s.tiles:
            core['tiles']={'public':s.tiles.public(),'answer':s.tiles._answer}
        else:
            core['tiles']=None
        view={k:getattr(adapter,k) for k in VIEW}
        view['teaching_card']=adapter.teaching_card if adapter._board_allowed() else None
        view['board_result']=adapter.board_result if adapter._board_exercise() else None
        view['board_interlude']=adapter.board_interlude and adapter._board_exercise()
        # Never persist raw audio or retry callbacks. A saved transcript is
        # only a draft; a fresh confirmation is required after restart.
        payload={'core':core,'view':view,'phase':adapter.phase,
                 'resume_phase':adapter.resume_phase,'reviewed':sorted(adapter.reviewed)}
        with self.conn:
            self.conn.execute("""insert into v2_lesson_resume(profile_id,session_id,version,payload,updated_at)
                values(?,?,?,?,?) on conflict(profile_id) do update set
                session_id=excluded.session_id,version=excluded.version,
                payload=excluded.payload,updated_at=excluded.updated_at""",
                (self.profile,s.session,VERSION,json.dumps(payload,ensure_ascii=False),self.evidence._now().isoformat()))

    def clear(self,session_id):
        with self.conn:
            self.conn.execute('delete from v2_lesson_resume where profile_id=? and session_id=?',
                              (self.profile,session_id))


def restore_core(session,data):
    from .session_v2 import Task, LEVEL_GOALS, SUPPORT_ORDER
    from .listening_tiles_v2 import ListeningTiles
    core=data['core']
    row=session.evidence._session(session.session)
    scope=json.loads(row['scope'])
    if row['mode']!='core' or scope.get('checkpoint') or core['goals']!=scope['goal_ids'] or scope.get('start_level','A0')!=session.evidence.start_level:
        raise ValueError('Сохранённый урок не соответствует учебному курсу.')
    if core['current_level'] not in LEVEL_GOALS or not set(core['goals'])<=session.evidence.pilot.goals.keys():
        raise ValueError('Сохранённый урок использует неизвестные учебные цели.')
    for k in SCALARS+LISTS:
        setattr(session,k,core[k])
    for k in SETS:
        setattr(session,k,set(core[k]))
    for k in KEYSETS:
        setattr(session,k,{tuple(x) for x in core[k]})
    session.goals=tuple(core['goals'])
    session.current_goals=LEVEL_GOALS[session.current_level]
    session.last_review_turn=core.get('last_review_turn',-3)
    session.attempt_counts={tuple(k):v for k,v in core['attempt_counts']}
    session.help_counts=core['help_counts']
    session.last_conversation_report=core['last_conversation_report']
    plan=core['conversation']
    session.conversation=(plan[0],plan[1],tuple(tuple(x) for x in plan[2])) if plan else None
    session.task=Task(**core['task']) if core['task'] else None
    session.paused=False
    session.tiles=None
    interrupted=False
    task=session.task
    if task:
        if task.goal not in session.goals or task.kind not in ('listening','speaking','dialogue'):
            raise ValueError('Сохранённое задание не соответствует учебному курсу.')
        if task.review:
            if session.vocabulary_review is None or session.vocabulary_review.completed(task):
                session.task=None
                session.delivered=False
                return True
            return False
        # A committed observation wins over a stale in-flight snapshot.
        rows=list(session.evidence.conn.execute(
            """select modality,result,support,evidence from v2_oral_observations
               where session_id=? and event_id=? and result!='exposure'""",(session.session,task.id)))
        if rows:
            interrupted=True
            session.turn_count+=1
            if task.goal not in session.current_goals:
                session.prior_level_review_turns+=1
            if session.conversation:
                row=rows[0]
                session.conversation_results.append({'goal':task.goal,'modality':row[0],
                    'assessment':row[1],'support':row[2],'observed':row[3],'feedback':''})
                session.conversation_history.append({'tutor_question':task.audio or task.scene,
                    'learner':row[3],'tutor_followup':session.marathon_followup})
                session.conversation_index+=1
                if session.conversation_index>=len(session.conversation[2]):
                    session._close_conversation(completed=True)
            else:
                key=(task.goal,task.kind,task.context)
                session.attempted.add(key)
                session.attempt_counts[key]=session.attempt_counts.get(key,0)+1
            session.task=None
            session.tiles=None
            session.delivered=False
        else:
            # Assistance may have been committed immediately before a crash.
            if not session.conversation:
                skills=('listening','speaking') if task.kind=='dialogue' else (task.kind,)
                support=max((session.evidence.recent_assistance(task.goal,skill,task.context) for skill in skills),
                            key=SUPPORT_ORDER.__getitem__,default='none')
                session.support=max(session.support,support,key=SUPPORT_ORDER.__getitem__)
            tile=core.get('tiles')
            if tile and tile['public']['task_id']==task.id:
                pub=tile['public']
                restored=ListeningTiles(task.id,task.audio)
                restored.id=pub['id']
                restored.items=pub['items']
                restored.attempts=pub['attempts']
                restored.solved=pub['solved']
                restored._answer=tile['answer']
                session.tiles=restored
    return interrupted


def restore_view(adapter,data,interrupted):
    view=data['view']
    for k in VIEW:
        setattr(adapter,k,view.get(k,'') if k=='last_feedback' else view.get(k) if k=='last_feedback_goal' else view[k])
    from .board_v2 import restore_card
    adapter.teaching_card=restore_card(view.get('teaching_card'))
    adapter.board_interlude=bool(view.get('board_interlude') is True and not interrupted and not adapter.session.task and adapter.teaching_card and adapter.teaching_card['type'] in ('practice_choice','practice_reorder'))
    adapter.board_result=None
    if adapter._board_exercise():
        result=view.get('board_result')
        if isinstance(result,dict) and set(result)=={'correct','answer','explanation'} and type(result['correct']) is bool and isinstance(result['answer'],str) and isinstance(result['explanation'],str):
            adapter.board_result=result
    adapter.reviewed=set(data['reviewed'])
    if interrupted or (not adapter.board_interlude and (not adapter.session.task or adapter.visible_task!=adapter.session.task.id)):
        adapter.draft=''
        adapter.draft_source='text'
        adapter.visible_task=None
        adapter._clear_board()
        adapter.transcript=''
        if interrupted:
            adapter.reply='Последний ответ уже сохранён. Продолжим со следующего задания.'
    # Even a previously confirmed, but uncommitted response is shown for
    # confirmation rather than silently issuing another paid model call.
    if adapter._board_exercise() and (adapter.board_interlude or adapter.session.delivered):
        return 'board_result' if adapter.board_result is not None else 'board_practice'
    if adapter.draft and adapter.session.task and adapter.session.delivered:
        return 'draft'
    if adapter.session.tiles and not adapter.session.tiles.solved:
        return 'tiles'
    if adapter.session.task:
        adapter.session.delivered=False
    return 'advance'
