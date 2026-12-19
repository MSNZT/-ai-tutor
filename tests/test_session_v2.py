import json
import sqlite3
import unittest
from types import SimpleNamespace

from ai_tutor.tutor.oral_evidence import OralEvidence
from ai_tutor.tutor.session_v2 import TutorSessionV2, GOALS


class FakeProvider:
    def __init__(self):
        self.intent='answer'
        self.grade='success'
        self.reply='Хорошо!'
        self.next_move=None
        self.repair_action=None
        self.practice_feedback=None
        self.followup_kind=None
        self.followup_anchor=None
        self.difficulty={}
        self.raw_inactive_grade=None
        self.calls=[]
    def extract_structured(self,system,user,schema):
        data=json.loads(user);self.calls.append(data)
        response={'intent':self.intent,'listening':self.grade,'speaking':self.grade,
                  'quote':data['learner'] if self.grade!='ungraded' else '', 'reply':self.reply}
        for skill in ('listening','speaking'):
            if skill not in data['allowed_modalities']:
                response[skill]=self.raw_inactive_grade if self.raw_inactive_grade is not None else 'ungraded'
        if self.next_move is not None:
            response['next_move']=self.next_move
        if self.repair_action is not None:
            response['repair_action']=self.repair_action
        if self.practice_feedback is not None:
            response['practice_feedback']=self.practice_feedback
        if self.followup_kind is not None:
            response['followup_kind']=self.followup_kind
        if self.followup_anchor is not None:
            response['followup_anchor']=self.followup_anchor
        response.update(self.difficulty)
        return json.dumps(response)


class SessionTests(unittest.TestCase):
    def setUp(self):
        conn=sqlite3.connect(':memory:')
        self.addCleanup(conn.close)
        conn.row_factory=sqlite3.Row
        conn.execute('pragma foreign_keys=on')
        conn.execute('create table profiles(id integer primary key,target_language text)')
        conn.execute("insert into profiles values(1,'en')")
        conn.commit()
        self.e=OralEvidence(SimpleNamespace(conn=conn),1)
        self.model=FakeProvider()
        self.s=TutorSessionV2(self.e,self.model)

    def start(self):
        self.assertEqual(self.s.next()['stage'],'introduce')
        state=self.s.intro_delivered(GOALS[0])
        self.assertEqual(state['stage'],'dialogue')
        self.s.task_delivered(state['task']['id'])
        return state['task']['id']

    def test_clarification_keeps_task_and_marks_help(self):
        tid=self.start()
        self.model.intent='question';self.model.grade='ungraded';self.model.reply='Hi — это привет.'
        result=self.s.submit(tid,'Я не знаю как переводится',confirmed=True)
        self.assertEqual(result['state']['task']['id'],tid)
        self.assertEqual(self.model.calls[-1]['heard_utterance'],'Hi!')
        self.assertEqual(result['state']['support'],'hint')
        self.model.intent='answer';self.model.grade='success'
        self.s.submit(tid,'Hello',confirmed=True)
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],0)

    def test_related_goal_can_start_before_full_demonstration(self):
        tid=self.start()
        self.s.submit(tid,'Это приветствие',confirmed=True)
        self.assertFalse(self.e.status(GOALS[0],'speaking')['demonstrated'])
        state=self.s.next()
        self.assertEqual(state['goal'],GOALS[0])
        task=self.s.task
        self.assertEqual(task.kind,'speaking')
        self.s.task_delivered(task.id)
        self.s.submit(task.id,'Hello',confirmed=True)
        state=self.s.next()
        self.assertEqual(state['stage'],'introduce')
        self.assertEqual(state['goal'],GOALS[1])
        self.assertFalse(self.e.status(GOALS[0],'speaking')['demonstrated'])
        self.assertFalse(self.e.marathon_scope('en.pilot.marathon.01','immersion_marathon')['ready'])

    def test_no_grade_before_audio_or_without_confirmation(self):
        state=self.s.next();state=self.s.intro_delivered(state['goal'])
        tid=state['task']['id']
        with self.assertRaises(ValueError):self.s.submit(tid,'Hello',confirmed=True)
        self.s.task_delivered(tid)
        self.s.submit(tid,'Hello',confirmed=False)
        self.assertFalse(self.e.status(GOALS[0],'speaking')['demonstrated'])

    def test_transcript_and_text_do_not_count(self):
        tid=self.start()
        self.assertNotIn('audio',self.s.state()['task'])
        self.assertEqual(self.s.reveal_transcript(tid),'Hi!')
        self.s.submit(tid,'Hello',confirmed=True)
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],0)
        state=self.s.next();tid=state['task']['id'];self.s.task_delivered(tid)
        self.s.submit(tid,'Hello',confirmed=True,source='text')
        self.assertEqual(self.e.status(GOALS[0],'speaking')['independent_contexts'],0)

    def test_pause_resume_and_refusal(self):
        tid=self.start();self.s.pause()
        with self.assertRaises(ValueError):self.s.submit(tid,'Hello',confirmed=True)
        self.assertEqual(self.s.resume()['task']['id'],tid)
        result=self.s.submit(tid,'/skip',confirmed=True)
        self.assertIn(GOALS[0],result['state']['deferred'])
        self.assertFalse(self.e.status(GOALS[0],'speaking')['demonstrated'])
        self.s.finish()
        self.assertEqual(self.s.state()['stage'],'finished')

    def test_resume_new_session_uses_existing_evidence(self):
        tid=self.start();self.s.submit(tid,'Hello',confirmed=True)
        self.s.finish()
        other=TutorSessionV2(self.e,self.model)
        state=other.next()
        self.assertEqual(state['stage'],'dialogue')
        self.assertNotEqual((other.task.kind,other.task.context),('listening',self.e.pilot.contexts(GOALS[0])[0]))


    def test_marathon_only_uses_known_scope_and_authored_turns(self):
        with self.assertRaises(ValueError):
            TutorSessionV2(self.e,self.model,marathon=True)
        required=self.e.pilot.marathons['en.pilot.marathon.01']['required_for_speaking']
        core=self.e.begin_core(required)
        for goal in required:
            for skill in ('speaking','listening'):
                for i,context in enumerate(self.e.pilot.contexts(goal)[:2]):
                    if i==0:
                        self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='intro',
                                      result='exposure',support='model',confidence='confirmed',assessor='human',evidence='Introduced')
                    self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='success:'+str(i),
                                  result='success',support='none',confidence='confirmed',assessor='human',evidence='Observed')
        m=TutorSessionV2(self.e,self.model,marathon=True)
        self.model.reply='Let us discuss your job and your family!'
        state=m.next();m.task_delivered(state['task']['id'])
        self.model.intent='question';self.model.grade='ungraded'
        help_result=m.submit(m.task.id,'Что это значит?',confirmed=True)
        self.assertNotIn('job',help_result['reply'])
        self.assertEqual(help_result['state']['task']['id'],state['task']['id'])
        self.model.intent='answer';self.model.grade='success'
        count=0
        while m.next()['stage']=='dialogue':
            task=m.task
            self.assertIn(task.goal,required)
            m.task_delivered(task.id)
            result=m.submit(task.id,'Hello',confirmed=True)
            self.assertNotIn('job',result['reply'])
            count+=1
        self.assertEqual(count,5)
        m.finish()

    def test_all_pilot_goals_have_material(self):
        from ai_tutor.tutor.session_v2 import MATERIAL
        self.assertEqual(len(GOALS),47)
        self.assertTrue(set(GOALS)<=set(MATERIAL))
        for goal in GOALS:
            self.assertIn(goal,self.e.pilot.goals)
            item=MATERIAL[goal]
            for kind in ('listening','speaking') if 'listening' in item else ('tasks',):
                self.assertEqual(len(item[kind]),3)


    def test_turn_limit_preserves_progress(self):
        session=TutorSessionV2(self.e,self.model,max_turns=1)
        state=session.next()
        state=session.intro_delivered(state['goal'])
        session.task_delivered(state['task']['id'])
        result=session.submit(state['task']['id'],'Это приветствие',confirmed=True)
        self.assertEqual(result['state']['stage'],'complete_or_deferred')
        self.assertTrue(result['state']['turn_limit_reached'])
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],1)
        session.finish()

    def test_later_group_material_covers_all_authored_numbers_and_letters(self):
        from ai_tutor.tutor.pilot_material_later_v2 import EXTRA_LATER
        from ai_tutor.tutor.session_v2 import PREFIX
        for name in ('digits-0-5','digits-6-10','teens','tens','alphabet-a-g','alphabet-h-p','alphabet-q-z'):
            goal=PREFIX+name
            samples=EXTRA_LATER[goal]['listening'][:2]
            combined={item.strip() for row in samples for item in row['audio'].split(',')}
            self.assertEqual(combined,set(self.e.pilot.goals[goal]['introduced_chunks']))

    def test_listening_marathon_can_start_without_speaking_mastery(self):
        from ai_tutor.tutor.session_v2 import FIRST_MARATHON
        required=self.e.pilot.marathons[FIRST_MARATHON]['required_for_listening']
        core=self.e.begin_core(required)
        for goal in required:
            for i,context in enumerate(self.e.pilot.contexts(goal)[:2]):
                if i==0:
                    self.e.record(core,goal_id=goal,modality='listening',context_id=context,event_id='intro',
                                  result='exposure',support='model',confidence='confirmed',assessor='human',evidence='Introduced')
                self.e.record(core,goal_id=goal,modality='listening',context_id=context,event_id='success:'+str(i),
                              result='success',support='none',confidence='confirmed',assessor='human',evidence='Observed')
        m=TutorSessionV2(self.e,self.model,marathon=FIRST_MARATHON,marathon_mode='listening_marathon')
        self.assertEqual(m.next()['task']['kind'],'listening')
        self.assertTrue(all(row[1]=='listening' for row in m.marathon_plan))
        with self.assertRaises(ValueError):
            TutorSessionV2(self.e,self.model,marathon=FIRST_MARATHON,marathon_mode='immersion_marathon')
        m.finish()


    def test_vocabulary_only_on_delivered_intro(self):
        class Vocab:
            def __init__(self):self.entries=[]
            def add(self,text,**kw):self.entries.append((text,kw))
        vocab=Vocab()
        session=TutorSessionV2(self.e,self.model,vocabulary=vocab)
        state=session.next()
        self.assertEqual(vocab.entries,[])
        session.intro_delivered(state['goal'])
        self.assertEqual([x[0] for x in vocab.entries],['Hello','Hi'])
        self.assertTrue(all(x[1]['translation'] for x in vocab.entries))
        session.finish()

    def test_connected_practice_preserves_distinct_transfer_evidence(self):
        from ai_tutor.tutor.pilot_dialogues_v2 import CONVERSATIONS, goals_for
        required=goals_for(CONVERSATIONS[0])
        seed=self.e.begin_core(required)
        for goal in required:
            for skill in ('speaking','listening'):
                context=self.e.pilot.contexts(goal)[0]
                self.e.record(seed,goal_id=goal,modality=skill,context_id=context,event_id='intro',
                              result='exposure',support='model',confidence='confirmed',assessor='human',evidence='Introduced')
                self.e.record(seed,goal_id=goal,modality=skill,context_id=context,event_id='success',
                              result='success',support='none',confidence='confirmed',assessor='human',evidence='Observed')
        self.e.end(seed)
        state=self.s.next()
        self.assertEqual(state['conversation'],'first-meeting')
        for index,answer in enumerate(('Hello','Alex','Bye')):
            task=self.s.task
            self.assertEqual(bool(task.scene),index==0)
            self.s.task_delivered(task.id)
            result=self.s.submit(task.id,answer,confirmed=True)
            self.assertEqual(self.e.status(task.goal,'speaking')['independent_contexts'],1)
            if index<2:
                self.assertEqual(result['reply'],'')
                self.s.next()
        self.assertIsNone(self.s.state()['conversation'])

    def test_cyrillic_only_cannot_demonstrate_english_production(self):
        tid=self.start()
        self.s.submit(tid,'Это приветствие',confirmed=True)
        state=self.s.next()
        self.assertEqual(self.s.task.kind,'speaking')
        self.s.task_delivered(state['task']['id'])
        self.s.submit(state['task']['id'],'Привет',confirmed=True)
        self.assertEqual(self.e.status(GOALS[0],'speaking')['independent_contexts'],0)


    def test_listening_tiles_are_optional_and_not_independent_evidence(self):
        from ai_tutor.tutor.session_v2 import Task, PREFIX
        goal=PREFIX+'name-answer'
        session=TutorSessionV2(self.e,self.model)
        session.pending_intro=goal
        session.intro_delivered(goal)
        # Use the authored first listening probe; bypass goal scheduler here.
        task=session._new_task(goal,'listening',0)
        session.task_delivered(task.id)
        public=session.open_listening_tiles(task.id)
        self.assertNotIn('answer',public)
        self.assertEqual(session.state()['task']['id'],task.id)
        self.assertEqual(session.state()['support'],'hint')
        ids={x['word'].casefold():x['id'] for x in public['items']}
        with self.assertRaises(ValueError):
            session.submit_listening_tiles(task.id,'stale',list(ids.values()))
        order=[ids[x] for x in ('what’s','your','name')]
        result=session.submit_listening_tiles(task.id,public['id'],order)
        self.assertTrue(result['correct'])
        self.assertEqual(session.state()['support'],'transcript')
        session.submit(task.id,'Как тебя зовут',confirmed=True)
        self.assertEqual(self.e.status(goal,'listening')['independent_contexts'],0)
        session.finish()

    def test_listening_tiles_accept_duplicate_words_without_reusing_tile(self):
        from ai_tutor.tutor.listening_tiles_v2 import ListeningTiles
        activity=ListeningTiles('task','Hi, hi, Sam!')
        ids=[x['id'] for x in activity.public()['items'] if x['word']=='Hi' or x['word']=='hi']
        sam=next(x['id'] for x in activity.public()['items'] if x['word']=='Sam')
        with self.assertRaises(ValueError):activity.submit([ids[0],ids[0],sam])
        self.assertTrue(activity.submit(ids+[sam]))


    def test_a0_extension_consistency(self):
        from ai_tutor.tutor.a0_extension_v2 import DATA
        from ai_tutor.tutor.session_v2 import MATERIAL, MARATHON_PLANS
        from ai_tutor.tutor.pilot_vocabulary_v2 import CARDS
        from ai_tutor.tutor.pilot_dialogues_v2 import CONVERSATIONS, goals_for
        from ai_tutor.tutor.session_v2 import ALL_GOALS
        self.assertEqual(set(ALL_GOALS),set(self.e.pilot.goals))
        for goal in GOALS:
            self.assertIn(goal.rsplit('.',1)[-1],CARDS)
        for plan in CONVERSATIONS:
            self.assertTrue(set(goals_for(plan))<=set(ALL_GOALS))
        for mid,plan in MARATHON_PLANS.items():
            required=set(self.e.pilot.marathons[mid]['required_for_speaking'])
            self.assertTrue({ 'en.pilot.goal.'+row[0] for row in plan }<=required)
        for goal in DATA['goals']:
            self.assertEqual(len(MATERIAL[goal['id']]['listening']),3)
            self.assertEqual(len(MATERIAL[goal['id']]['speaking']),3)


    def _seed_checkpoint_readiness(self):
        from ai_tutor.tutor.a0_checkpoint_v2 import ANCHORS
        from datetime import datetime, timedelta, timezone
        clock=[datetime(2026,1,1,tzinfo=timezone.utc)]
        self.e.clock=lambda:clock[0]
        core=self.e.begin_core(GOALS)
        for goal in GOALS:
            for skill in ('listening','speaking'):
                for i,context in enumerate(self.e.pilot.contexts(goal)[:2]):
                    if i==0:
                        self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='intro',
                                      result='exposure',support='model',confidence='confirmed',assessor='human',evidence='Introduced')
                    self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='success:'+str(i),
                                  result='success',support='none',confidence='confirmed',assessor='human',evidence='Observed')
        self.assertFalse(self.e.a0_readiness()['ready'])
        clock[0]+=timedelta(days=1)
        for goal in ANCHORS:
            for skill in ('listening','speaking'):
                self.e.record(core,goal_id=goal,modality=skill,context_id=self.e.pilot.contexts(goal)[2],event_id='delayed',
                              result='success',support='none',confidence='confirmed',assessor='human',evidence='Observed')
        self.e.end(core)
        self.assertTrue(self.e.a0_readiness()['ready'])

    def test_checkpoint_requires_coverage_and_delayed_evidence(self):
        with self.assertRaises(ValueError):
            TutorSessionV2(self.e,self.model,checkpoint=True)
        self._seed_checkpoint_readiness()
        session=TutorSessionV2(self.e,self.model,checkpoint=True)
        self.assertFalse(self.e.a0_checkpoint_report()['passed'])
        task=session.next()['task']
        session.task_delivered(task['id'])
        session.submit(task['id'],'Alex',confirmed=True)
        session.finish()
        self.assertFalse(self.e.a0_checkpoint_report()['passed'])
        self.assertEqual(self.e.a0_checkpoint_report()['state'],'incomplete')

    def test_checkpoint_full_completion_and_no_extra_transfer(self):
        self._seed_checkpoint_readiness()
        session=TutorSessionV2(self.e,self.model,checkpoint=True)
        while session.next()['stage']=='dialogue':
            task=session.task
            session.task_delivered(task.id)
            session.submit(task.id,'Hello',confirmed=True)
        session.finish()
        report=self.e.a0_checkpoint_report()
        self.assertTrue(report['passed'])
        self.assertEqual(len(report['results']),20)
        self.assertEqual(self.e.status(GOALS[0],'speaking')['independent_contexts'],2)


    def test_a1_requires_completed_checkpoint(self):
        from ai_tutor.tutor.session_v2 import A1_GOALS, ALL_GOALS
        self.assertEqual(len(A1_GOALS),39)
        self.assertFalse(self.e.a1_unlocked())
        self.assertEqual(self.s.goals,GOALS)
        self._seed_checkpoint_readiness()
        checkpoint=TutorSessionV2(self.e,self.model,checkpoint=True)
        while checkpoint.next()['stage']=='dialogue':
            task=checkpoint.task
            checkpoint.task_delivered(task.id)
            checkpoint.submit(task.id,'Hello',confirmed=True)
        checkpoint.finish()
        self.assertTrue(self.e.a1_unlocked())
        new=TutorSessionV2(self.e,self.model)
        self.assertEqual(new.goals,(*GOALS,*A1_GOALS))
        self.assertEqual(new.next()['goal'],A1_GOALS[0])
        new.finish()


    def test_promoted_session_interleaves_old_reviews_without_blocking_a1(self):
        from ai_tutor.tutor.session_v2 import A1_GOALS
        self._seed_checkpoint_readiness()
        checkpoint=TutorSessionV2(self.e,self.model,checkpoint=True)
        while checkpoint.next()['stage']=='dialogue':
            task=checkpoint.task
            checkpoint.task_delivered(task.id)
            checkpoint.submit(task.id,'Hello',confirmed=True)
        checkpoint.finish()
        new=TutorSessionV2(self.e,self.model)
        for _ in range(3):
            state=new.next()
            self.assertIn(state['goal'],A1_GOALS)
            if state['stage']=='introduce':
                state=new.intro_delivered(state['goal'])
            task=new.task
            new.task_delivered(task.id)
            new.submit(task.id,'Hello',confirmed=True)
        self.assertIn(new.next()['goal'],GOALS)
        task=new.task
        new.task_delivered(task.id)
        new.submit(task.id,'Hello',confirmed=True)
        self.assertIn(new.next()['goal'],A1_GOALS)
        new.finish()


    def test_a1_material_and_vocabulary_cover_every_goal(self):
        from ai_tutor.tutor.session_v2 import A1_GOALS, MATERIAL
        from ai_tutor.tutor.pilot_vocabulary_v2 import CARDS
        from ai_tutor.tutor.a1_opening_v2 import DATA
        self.assertEqual(set(A1_GOALS),set(DATA['material']))
        for goal in A1_GOALS:
            self.assertEqual(self.e.pilot.goals[goal]['level'],'A1')
            self.assertEqual(len(MATERIAL[goal]['listening']),3)
            self.assertEqual(len(MATERIAL[goal]['speaking']),3)
            self.assertIn(goal.rsplit('.',1)[-1],CARDS)
        self.assertFalse(any(g in self.s.goals for g in A1_GOALS))


    def test_a1_marathons_are_level_and_evidence_gated(self):
        from ai_tutor.tutor.session_v2 import A1_GOALS, MARATHON_PLANS
        marathon_id='en.pilot.marathon.05'
        scope=self.e.marathon_scope(marathon_id,'immersion_marathon')
        self.assertFalse(scope['ready'])
        self.assertTrue(scope['level_locked'])
        self.assertFalse(scope['goal_ids'])
        with self.assertRaises(ValueError):
            TutorSessionV2(self.e,self.model,marathon=marathon_id)
        self._seed_checkpoint_readiness()
        checkpoint=TutorSessionV2(self.e,self.model,checkpoint=True)
        while checkpoint.next()['stage']=='dialogue':
            task=checkpoint.task
            checkpoint.task_delivered(task.id)
            checkpoint.submit(task.id,'Hello',confirmed=True)
        checkpoint.finish()
        scope=self.e.marathon_scope(marathon_id,'immersion_marathon')
        self.assertFalse(scope['level_locked'])
        self.assertFalse(scope['ready'])
        self.assertTrue(any(g in A1_GOALS for g in scope['missing']['speaking']))
        # Seed only the required goals; the other A1 material must stay locked out.
        required=self.e.pilot.marathons[marathon_id]['required_for_speaking']
        core=self.e.begin_core(required)
        for goal in required:
            for skill in ('listening','speaking'):
                if self.e.status(goal,skill)['demonstrated']:
                    continue
                for i,context in enumerate(self.e.pilot.contexts(goal)[:2]):
                    if i==0:
                        self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='intro',
                                      result='exposure',support='model',confidence='confirmed',assessor='human',evidence='Introduced')
                    self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='success:'+str(i),
                                  result='success',support='none',confidence='confirmed',assessor='human',evidence='Observed')
        self.e.end(core)
        scope=self.e.marathon_scope(marathon_id,'immersion_marathon')
        self.assertTrue(scope['ready'])
        self.assertEqual(set(scope['goal_ids']),set(required))
        marathon=TutorSessionV2(self.e,self.model,marathon=marathon_id)
        self.assertTrue(all(row[0] in required for row in marathon.marathon_plan))
        marathon.finish()


    def _seed_guest_conversation(self):
        from ai_tutor.tutor.pilot_dialogues_v2 import CONVERSATIONS, goals_for
        plan=next(p for p in CONVERSATIONS if p[0]=='guest')
        goals=(*goals_for(plan),'en.pilot.goal.drink-names')
        core=self.e.begin_core(goals)
        for goal in goals:
            for skill in ('listening','speaking'):
                context=self.e.pilot.contexts(goal)[0]
                self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='intro',
                              result='exposure',support='model',confidence='confirmed',assessor='human',evidence='Introduced')
                self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='success',
                              result='success',support='none',confidence='confirmed',assessor='human',evidence='Observed')
        self.e.end(core)
        self.s.conversation=plan
        self.s.conversation_index=1
        self.s.next()
        self.s.task_delivered(self.s.task.id)

    def test_adaptive_guest_offer_changes_to_match_answer(self):
        self._seed_guest_conversation()
        self.model.next_move='offer-tea'
        task=self.s.task
        self.s.submit(task.id,'Yes, I like tea.',confirmed=True)
        self.assertIn('offer-tea',[m['id'] for m in self.model.calls[-1]['available_dialogue_moves']])
        self.s.next()
        self.assertEqual(self.s.task.audio,'Would you like tea?')
        self.assertEqual(self.s.task.goal,'en.pilot.goal.drink-offer')
        self.assertIn('offer-tea',self.s.state()['dialogue_moves_used'])
        self.assertEqual(self.e.status(task.goal,'speaking')['independent_contexts'],1)
        self.assertEqual(self.s.history[-1]['learner'],'Yes, I like tea.')

    def test_adaptive_move_outside_scope_or_unconfirmed_is_ignored(self):
        self._seed_guest_conversation()
        self.model.next_move='past-tea'
        self.s.submit(self.s.task.id,'Yes, I like tea.',confirmed=True)
        self.s.next()
        self.assertEqual(self.s.task.audio,'Would you like coffee?')
        self.assertFalse(self.s.state()['dialogue_moves_used'])

    def test_adaptive_move_not_applied_on_assisted_response(self):
        self._seed_guest_conversation()
        self.s.reveal_transcript(self.s.task.id)
        self.model.next_move='offer-tea'
        self.s.submit(self.s.task.id,'Yes, I like tea.',confirmed=True)
        self.s.next()
        self.assertEqual(self.s.task.audio,'Would you like coffee?')
        self.assertFalse(self.s.state()['dialogue_moves_used'])

    def test_adaptive_candidates_require_known_prerequisites_and_budget(self):
        from ai_tutor.tutor.adaptive_dialogue_v2 import candidates, PREFIX
        scope={PREFIX+'likes',PREFIX+'drink-offer'}
        args=dict(goal=PREFIX+'likes',next_goal=PREFIX+'drink-offer',scope=scope,
                  known=scope,seen=set(),budget=3,next_audio='Would you like coffee?')
        self.assertEqual(candidates(**args),{})
        args['known']|={PREFIX+'drink-names'}
        self.assertEqual(set(candidates(**args)),{'offer-tea','offer-water'})
        args['seen']={'offer-tea'}
        self.assertEqual(set(candidates(**args)),{'offer-water'})
        args['budget']=0
        self.assertEqual(candidates(**args),{})


    def test_explicit_negative_preference_cannot_trigger_tea_offer(self):
        self._seed_guest_conversation()
        self.model.next_move='offer-tea'
        self.s.submit(self.s.task.id,"No, I don't like tea.",confirmed=True)
        self.s.next()
        self.assertEqual(self.s.task.audio,'Would you like coffee?')
        self.assertFalse(self.s.state()['dialogue_moves_used'])

    def test_negative_preference_can_trigger_water_offer(self):
        self._seed_guest_conversation()
        self.model.next_move='offer-water'
        self.s.submit(self.s.task.id,"No, I don't.",confirmed=True)
        self.s.next()
        self.assertEqual(self.s.task.audio,'Would you like water?')

    def test_cloud_schema_allows_unknown_move_for_safe_controller_fallback(self):
        from ai_tutor.inference.deepseek import validate_schema
        self._seed_guest_conversation()
        original=self.model.extract_structured
        def cloud_like(system,user,schema):
            raw=original(system,user,schema)
            validate_schema(json.loads(raw),schema)
            return raw
        self.model.extract_structured=cloud_like
        self.model.next_move='invented-topic'
        self.s.submit(self.s.task.id,'Yes, I like tea.',confirmed=True)
        self.s.next()
        self.assertEqual(self.s.task.audio,'Would you like coffee?')
        self.assertFalse(self.s.state()['dialogue_moves_used'])


    def _pass_checkpoint(self,level):
        session=TutorSessionV2(self.e,self.model,checkpoint=level)
        while session.next()['stage']=='dialogue':
            task=session.task
            session.task_delivered(task.id)
            session.submit(task.id,'Hello',confirmed=True)
        session.finish()
        self.assertTrue(self.e.checkpoint_report(level)['passed'])

    def test_promotion_survives_incomplete_retake(self):
        self._seed_checkpoint_readiness()
        self._pass_checkpoint('A0')
        self.assertTrue(self.e.a1_unlocked())
        retake=TutorSessionV2(self.e,self.model,checkpoint='A0')
        retake.finish()
        self.assertFalse(self.e.checkpoint_report('A0')['passed'])
        self.assertTrue(self.e.a1_unlocked())

    def test_a1_checkpoint_uses_separate_level_scope(self):
        from ai_tutor.tutor.session_v2 import A1_GOALS
        from ai_tutor.tutor.level_checkpoints_v2 import ANCHORS
        from datetime import timedelta
        with self.assertRaises(ValueError):
            TutorSessionV2(self.e,self.model,checkpoint='A1')
        self._seed_checkpoint_readiness()
        self._pass_checkpoint('A0')
        self.assertFalse(self.e.level_unlocked('A2'))
        core=self.e.begin_core(A1_GOALS)
        for goal in A1_GOALS:
            for skill in ('listening','speaking'):
                for i,context in enumerate(self.e.pilot.contexts(goal)[:2]):
                    if i==0:
                        self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='intro',
                                      result='exposure',support='model',confidence='confirmed',assessor='human',evidence='Introduced')
                    self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='success:'+str(i),
                                  result='success',support='none',confidence='confirmed',assessor='human',evidence='Observed')
        self.assertFalse(self.e.level_readiness('A1')['ready'])
        later=self.e.clock()+timedelta(days=1)
        self.e.clock=lambda:later
        for goal in ANCHORS['A1']:
            for skill in ('listening','speaking'):
                self.e.record(core,goal_id=goal,modality=skill,context_id=self.e.pilot.contexts(goal)[2],event_id='delayed',
                              result='success',support='none',confidence='confirmed',assessor='human',evidence='Observed')
        self.e.end(core)
        self.assertTrue(self.e.level_readiness('A1')['ready'])
        self._pass_checkpoint('A1')
        self.assertEqual(len(self.e.checkpoint_report('A1')['results']),24)
        self.assertTrue(self.e.level_unlocked('A2'))
        self.assertTrue(self.e.checkpoint_report('A0')['passed'])
        from ai_tutor.tutor.session_v2 import A2_GOALS, ALL_GOALS
        new=TutorSessionV2(self.e,self.model)
        self.assertEqual(new.goals,(*GOALS,*A1_GOALS,*A2_GOALS))
        self.assertEqual(new.current_level,'A2')
        self.assertEqual(new.next()['goal'],A2_GOALS[0])
        new.finish()


    def test_a2_material_locked_before_promotion(self):
        from ai_tutor.tutor.session_v2 import A2_GOALS, MATERIAL
        from ai_tutor.tutor.pilot_vocabulary_v2 import CARDS
        self.assertEqual(len(A2_GOALS),31)
        for goal in A2_GOALS:
            self.assertNotIn(goal,self.s.goals)
            self.assertEqual(self.e.pilot.goals[goal]['level'],'A2')
            self.assertEqual(len(MATERIAL[goal]['listening']),3)
            self.assertEqual(len(MATERIAL[goal]['speaking']),3)
            self.assertIn(goal.rsplit('.',1)[-1],CARDS)


    def test_guided_retry_keeps_context_but_is_not_independent(self):
        tid=self.start()
        before=self.s.task
        self.model.grade='difficulty'
        self.model.reply='Hi — это приветствие, а не прощание. Попробуй ещё раз.'
        self.model.repair_action='guided_retry'
        result=self.s.submit(tid,'Пока',confirmed=True)
        self.assertTrue(result['state']['guided_retry'])
        retry=self.s.task
        self.assertNotEqual(retry.id,tid)
        self.assertEqual(retry.context,before.context)
        self.assertEqual(retry.audio,before.audio)
        self.assertEqual(self.s.support,'hint')
        self.assertFalse(self.s.delivered)
        with self.assertRaises(ValueError):
            self.s.submit(tid,'Привет',confirmed=True)
        self.s.task_delivered(retry.id)
        self.model.grade='success'
        self.s.submit(retry.id,'Привет',confirmed=True)
        self.assertIsNone(self.s.task)
        status=self.e.status(before.goal,'listening')
        self.assertEqual(status['independent_contexts'],0)
        self.assertTrue(status['repair_due'])

    def test_guided_retry_is_bounded_and_unconfirmed_cannot_trigger_it(self):
        tid=self.start()
        self.model.grade='difficulty'
        self.model.repair_action='guided_retry'
        self.s.submit(tid,'Пока',confirmed=False)
        self.assertIsNone(self.s.task)
        self.assertFalse(self.s.guided_retries)
        self.s.next()
        self.s.task_delivered(self.s.task.id)
        self.s.submit(self.s.task.id,'Bye',confirmed=True)
        retry=self.s.task
        self.assertIsNotNone(retry)
        self.s.task_delivered(retry.id)
        self.s.submit(retry.id,'Bye',confirmed=True)
        self.assertIsNone(self.s.task)
        self.assertEqual(len(self.s.guided_retries),1)


    def test_a2_marathon_locked_before_promotion(self):
        for n in (10,11,12):
            scope=self.e.marathon_scope(f'en.pilot.marathon.{n:02d}','immersion_marathon')
            self.assertFalse(scope['ready'])
            self.assertTrue(scope['level_locked'])

    def test_a2_language_support_uses_goal_level(self):
        from ai_tutor.tutor.session_v2 import PREFIX
        goal=PREFIX+'experience-ever'
        self.s.pending_intro=goal
        # Simulate an authorised A2 scope, without bypassing evidence
        # in production. This fixture tests prompt policy, not promotion.
        self.s.finish()
        self.s.session=self.e.begin_core([goal])
        self.s.closed=False
        self.s.goals=(goal,)
        self.s.current_level='A2'
        self.s.current_goals=(goal,)
        self.s.intro_delivered(goal)
        task=self.s._new_task(goal,'listening',0)
        self.s.task_delivered(task.id)
        self.s.submit(task.id,'Я понял, что он был в Испании',confirmed=True)
        self.assertEqual(self.model.calls[-1]['goal_level'],'A2')
        self.assertEqual(self.model.calls[-1]['language_support'],'english_first')
        self.s.finish()


    def test_a2_checkpoint_and_reductions_material(self):
        from ai_tutor.tutor.level_checkpoints_v2 import PLANS, ANCHORS
        from ai_tutor.tutor.session_v2 import A2_GOALS, MATERIAL
        from ai_tutor.tutor.a2_opening_v2 import DATA
        self.assertEqual(len(PLANS['A2']),24)
        self.assertTrue(set(ANCHORS['A2'])<=set(A2_GOALS))
        self.assertTrue({row[0] for row in PLANS['A2']}<=set(A2_GOALS))
        self.assertEqual(len({g['module_id'] for g in DATA['goals']}),12)
        self.assertFalse(self.e.level_unlocked('B1'))
        with self.assertRaises(ValueError):
            TutorSessionV2(self.e,self.model,checkpoint='A2')
        item=MATERIAL['en.pilot.goal.spoken-reductions']
        self.assertIn('gonna',item['listening'][0]['audio'])
        self.assertIn('standard forms fully accepted',item['speaking'][0]['answer'])
        for n in (13,14):
            self.assertTrue(self.e.marathon_scope(f'en.pilot.marathon.{n:02d}','speaking_marathon')['level_locked'])


    def test_b1_material_is_locked_and_has_extended_passages(self):
        from ai_tutor.tutor.session_v2 import B1_GOALS, MATERIAL
        from ai_tutor.tutor.pilot_vocabulary_v2 import CARDS
        from ai_tutor.tutor.b1_opening_v2 import DATA
        self.assertEqual(len(B1_GOALS),24)
        self.assertEqual(len({g['module_id'] for g in DATA['goals']}),12)
        for goal in B1_GOALS:
            self.assertNotIn(goal,self.s.goals)
            self.assertEqual(self.e.pilot.goals[goal]['level'],'B1')
            self.assertEqual(len(MATERIAL[goal]['listening']),3)
            self.assertEqual(len(MATERIAL[goal]['speaking']),3)
            self.assertTrue(all(len(row['audio'].split())>=15 for row in MATERIAL[goal]['listening']))
            self.assertIn(goal.rsplit('.',1)[-1],CARDS)
        for n in (15,16,17):
            self.assertTrue(self.e.marathon_scope(f'en.pilot.marathon.{n:02d}','speaking_marathon')['level_locked'])

    def test_b1_prompt_uses_connected_speech_policy(self):
        goal='en.pilot.goal.narrative-detail'
        self.s.finish()
        self.s.session=self.e.begin_core([goal])
        self.s.closed=False
        self.s.goals=(goal,)
        self.s.current_level='B1'
        self.s.current_goals=(goal,)
        self.s.pending_intro=goal
        self.s.intro_delivered(goal)
        task=self.s._new_task(goal,'speaking',0)
        self.s.task_delivered(task.id)
        self.s.submit(task.id,'I waited for a friend, but she went to another café.',confirmed=True)
        self.assertEqual(self.model.calls[-1]['goal_level'],'B1')
        self.assertEqual(self.model.calls[-1]['language_support'],'english_first')
        self.s.finish()


    def test_b1_checkpoint_coverage_and_marathon_scope(self):
        from ai_tutor.tutor.level_checkpoints_v2 import PLANS, ANCHORS
        from ai_tutor.tutor.session_v2 import B1_GOALS, MARATHON_PLANS
        self.assertEqual(len(PLANS['B1']),24)
        self.assertTrue(set(ANCHORS['B1'])<=set(B1_GOALS))
        self.assertTrue({row[0] for row in PLANS['B1']}<=set(B1_GOALS))
        self.assertEqual(len({self.e.pilot.goals[row[0]]['module_id'] for row in PLANS['B1']}),12)
        with self.assertRaises(ValueError):
            TutorSessionV2(self.e,self.model,checkpoint='B1')
        self.assertFalse(self.e.level_unlocked('B2'))
        for n in (18,19,20):
            mid=f'en.pilot.marathon.{n:02d}'
            self.assertTrue(self.e.marathon_scope(mid,'speaking_marathon')['level_locked'])
            required=set(self.e.pilot.marathons[mid]['required_for_speaking'])
            self.assertTrue({'en.pilot.goal.'+row[0] for row in MARATHON_PLANS[mid]}<=required)

    def test_b1_adaptive_moves_require_scope_and_known_goal(self):
        from ai_tutor.tutor.adaptive_dialogue_v2 import candidates, PREFIX
        goal=PREFIX+'problems-constraints'
        args=dict(goal=goal,next_goal=PREFIX+'problems-compromise',scope={goal},known={goal},seen=set(),budget=2)
        self.assertIn('b1-constraint-priority',candidates(**args))
        args['known']=set()
        self.assertEqual(candidates(**args),{})
        args['known']={goal}
        args['seen']={'b1-constraint-priority'}
        self.assertEqual(candidates(**args),{})


    def test_b2_material_and_scope(self):
        from ai_tutor.tutor.session_v2 import B2_GOALS, MATERIAL, MARATHON_PLANS
        from ai_tutor.tutor.pilot_vocabulary_v2 import CARDS
        from ai_tutor.tutor.b2_opening_v2 import DATA
        self.assertEqual(len(B2_GOALS),24)
        self.assertEqual(len({g['module_id'] for g in DATA['goals']}),12)
        for goal in B2_GOALS:
            self.assertNotIn(goal,self.s.goals)
            self.assertEqual(self.e.pilot.goals[goal]['level'],'B2')
            self.assertEqual(len(MATERIAL[goal]['listening']),3)
            self.assertEqual(len(MATERIAL[goal]['speaking']),3)
            self.assertTrue(all(len(row['audio'].split())>=30 for row in MATERIAL[goal]['listening']))
            self.assertIn(goal.rsplit('.',1)[-1],CARDS)
        for n in (21,22,23):
            mid=f'en.pilot.marathon.{n:02d}'
            self.assertTrue(self.e.marathon_scope(mid,'speaking_marathon')['level_locked'])
            required=set(self.e.pilot.marathons[mid]['required_for_speaking'])
            self.assertTrue({'en.pilot.goal.'+row[0] for row in MARATHON_PLANS[mid]}<=required)

    def test_b2_feedback_uses_goal_level_and_english_support(self):
        goal='en.pilot.goal.discussion-qualify'
        self.s.finish()
        self.s.session=self.e.begin_core([goal])
        self.s.closed=False
        self.s.goals=(goal,)
        self.s.current_level='B2'
        self.s.current_goals=(goal,)
        self.s.pending_intro=goal
        self.s.intro_delivered(goal)
        task=self.s._new_task(goal,'speaking',0)
        self.s.task_delivered(task.id)
        self.s.submit(task.id,'Remote work can help, provided that you have a quiet place to work.',confirmed=True)
        self.assertEqual(self.model.calls[-1]['goal_level'],'B2')
        self.assertEqual(self.model.calls[-1]['language_support'],'english_first')
        self.s.finish()


    def test_b2_checkpoint_covers_all_modules(self):
        from ai_tutor.tutor.level_checkpoints_v2 import PLANS, ANCHORS
        from ai_tutor.tutor.session_v2 import B2_GOALS, MARATHON_PLANS
        self.assertEqual(len(PLANS['B2']),24)
        self.assertTrue(set(ANCHORS['B2'])<=set(B2_GOALS))
        self.assertTrue({row[0] for row in PLANS['B2']}<=set(B2_GOALS))
        self.assertEqual(len({self.e.pilot.goals[row[0]]['module_id'] for row in PLANS['B2']}),12)
        self.assertFalse(self.e.level_unlocked('C1'))
        with self.assertRaises(ValueError):
            TutorSessionV2(self.e,self.model,checkpoint='B2')
        for n in (24,25,26):
            mid=f'en.pilot.marathon.{n:02d}'
            self.assertTrue(self.e.marathon_scope(mid,'speaking_marathon')['level_locked'])
            required=set(self.e.pilot.marathons[mid]['required_for_speaking'])
            self.assertTrue({'en.pilot.goal.'+row[0] for row in MARATHON_PLANS[mid]}<=required)

    def test_b2_adaptive_evidence_gap_is_scoped(self):
        from ai_tutor.tutor.adaptive_dialogue_v2 import candidates, PREFIX
        goal=PREFIX+'analysis-sources'
        args=dict(goal=goal,next_goal=PREFIX+'analysis-inference',scope={goal},known={goal},seen=set(),budget=1)
        self.assertIn('b2-evidence-gap',candidates(**args))
        args['scope']=set()
        self.assertEqual(candidates(**args),{})

    def test_conversational_forms_not_required_in_production(self):
        for name in ('fast-speech-reductions','fast-speech-idioms'):
            goal='en.pilot.goal.'+name
            from ai_tutor.tutor.session_v2 import MATERIAL
            self.assertTrue(all(any(w in row['answer'].lower() for w in ('accepted','optional')) for row in MATERIAL[goal]['speaking']))


    def test_c1_opening_material_and_scope(self):
        from ai_tutor.tutor.session_v2 import C1_GOALS, MATERIAL, MARATHON_PLANS
        from ai_tutor.tutor.pilot_vocabulary_v2 import CARDS
        from ai_tutor.tutor.c1_opening_v2 import DATA
        self.assertEqual(len(C1_GOALS),24)
        self.assertEqual(len({g['module_id'] for g in DATA['goals']}),12)
        for goal in C1_GOALS:
            self.assertNotIn(goal,self.s.goals)
            self.assertEqual(self.e.pilot.goals[goal]['level'],'C1')
            self.assertEqual(len(MATERIAL[goal]['listening']),3)
            self.assertEqual(len(MATERIAL[goal]['speaking']),3)
            self.assertTrue(all(len(row['audio'].split())>=30 for row in MATERIAL[goal]['listening']))
            self.assertIn(goal.rsplit('.',1)[-1],CARDS)
        for n in (27,28,29):
            mid=f'en.pilot.marathon.{n:02d}'
            self.assertTrue(self.e.marathon_scope(mid,'speaking_marathon')['level_locked'])
            required=set(self.e.pilot.marathons[mid]['required_for_speaking'])
            self.assertTrue({'en.pilot.goal.'+row[0] for row in MARATHON_PLANS[mid]}<=required)

    def test_c1_feedback_uses_goal_level_and_english_support(self):
        goal='en.pilot.goal.precision-stance'
        self.s.finish()
        self.s.session=self.e.begin_core([goal])
        self.s.closed=False
        self.s.goals=(goal,)
        self.s.current_level='C1'
        self.s.current_goals=(goal,)
        self.s.pending_intro=goal
        self.s.intro_delivered(goal)
        task=self.s._new_task(goal,'speaking',0)
        self.s.task_delivered(task.id)
        self.s.submit(task.id,'Attendance increased, but the change may not have caused it.',confirmed=True)
        self.assertEqual(self.model.calls[-1]['goal_level'],'C1')
        self.assertEqual(self.model.calls[-1]['language_support'],'english_first')
        self.s.finish()


    def test_c1_checkpoint_and_course_report(self):
        from ai_tutor.tutor.level_checkpoints_v2 import PLANS, ANCHORS
        from ai_tutor.tutor.session_v2 import C1_GOALS, MARATHON_PLANS
        self.assertEqual(len(PLANS['C1']),24)
        self.assertTrue(set(ANCHORS['C1'])<=set(C1_GOALS))
        self.assertEqual(len({self.e.pilot.goals[row[0]]['module_id'] for row in PLANS['C1']}),12)
        with self.assertRaises(ValueError):
            TutorSessionV2(self.e,self.model,checkpoint='C1')
        report=self.e.course_report()
        self.assertFalse(report['course_completed'])
        self.assertEqual(len(report['levels']),6)
        self.assertEqual(sum(row['goals'] for row in report['levels']),len(self.e.pilot.goals))
        self.assertEqual(report['levels'][-1]['required_skills'],48)
        self.assertFalse(report['levels'][-1]['unlocked'])
        self.assertFalse(self.e.level_completed('C1'))
        self.assertTrue(report['levels'][0]['unlocked'])
        for n in (30,31,32):
            mid=f'en.pilot.marathon.{n:02d}'
            self.assertTrue(self.e.marathon_scope(mid,'speaking_marathon')['level_locked'])
            required=set(self.e.pilot.marathons[mid]['required_for_speaking'])
            self.assertTrue({'en.pilot.goal.'+row[0] for row in MARATHON_PLANS[mid]}<=required)

    def test_course_report_preserves_completed_a0_after_retake(self):
        self._seed_checkpoint_readiness()
        self._pass_checkpoint('A0')
        session=TutorSessionV2(self.e,self.model,checkpoint='A0')
        session.finish()
        report=self.e.course_report()
        self.assertTrue(report['levels'][0]['checkpoint_passed'])
        self.assertEqual(report['levels'][0]['latest_checkpoint'],'incomplete')
        self.assertTrue(report['levels'][1]['unlocked'])
        self.assertFalse(report['course_completed'])

    def test_c1_adaptive_followup_requires_scope(self):
        from ai_tutor.tutor.adaptive_dialogue_v2 import candidates, PREFIX
        goal=PREFIX+'capstone-integrate'
        args=dict(goal=goal,next_goal=PREFIX+'capstone-dialogue',scope={goal},known={goal},seen=set(),budget=1)
        self.assertIn('c1-capstone-revision',candidates(**args))
        args['budget']=0
        self.assertEqual(candidates(**args),{})


    def test_next_skips_only_current_context_without_grade(self):
        tid=self.start()
        previous=self.s.task
        result=self.s.submit(tid,'/next',confirmed=True)
        self.assertEqual(result['intent'],'continue')
        self.assertEqual(result['state']['goal'],previous.goal)
        self.assertNotEqual(self.s.task.id,tid)
        self.assertNotEqual((self.s.task.kind,self.s.task.context),(previous.kind,previous.context))
        self.assertFalse(self.e.status(previous.goal,'listening')['demonstrated'])
        self.assertEqual(self.e.status(previous.goal,'listening')['independent_contexts'],0)
        self.assertNotIn(previous.goal,self.s.deferred)

    def test_all_conversation_turns_have_audible_prompt(self):
        from ai_tutor.tutor.pilot_dialogues_v2 import CONVERSATIONS
        from ai_tutor.tutor.session_v2 import ALL_GOALS, MARATHON_PLANS, PREFIX
        self.s.goals=ALL_GOALS
        for plan in CONVERSATIONS:
            self.s.conversation=plan
            for index in range(len(plan[2])):
                self.s.conversation_index=index
                self.s._conversation_task()
                self.assertTrue(self.s.task.scene.strip() or self.s.task.audio.strip(),(plan[0],index))
                if index==0:
                    self.assertIn(plan[1],self.s.task.scene)
        for mid,plan in MARATHON_PLANS.items():
            self.s.marathon_id=mid
            for name,audio,*_ in plan:
                self.assertTrue(audio.strip() or self.s._marathon_cue(PREFIX+name,audio).strip(),(mid,name))

    def test_repeat_without_english_audio_replays_situation(self):
        from ai_tutor.tutor.session_v2 import Task
        self.s.task=Task('test','en.pilot.goal.greet','context','speaking','Представь, что встретил друга.','','Greet a friend.')
        self.s.task_delivered('test')
        result=self.s.submit('test','/repeat',confirmed=True)
        self.assertEqual(result['audio'],'Представь, что встретил друга.')
        self.assertEqual(result['state']['task']['id'],'test')
        self.assertEqual(self.s.support,'replay')


    def test_conversation_feedback_is_delayed_and_grounded(self):
        from ai_tutor.tutor.pilot_dialogues_v2 import CONVERSATIONS, goals_for
        plan=CONVERSATIONS[0]
        goals=goals_for(plan)
        core=self.e.begin_core(goals)
        for goal in goals:
            for skill in ('listening','speaking'):
                context=self.e.pilot.contexts(goal)[0]
                self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='intro',
                              result='exposure',support='model',confidence='confirmed',assessor='human',evidence='Introduced')
                self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='success',
                              result='success',support='none',confidence='confirmed',assessor='human',evidence='Observed')
        self.e.end(core)
        self.s.next()
        self.assertEqual(self.s.conversation[0],plan[0])
        task=self.s.task
        self.s.task_delivered(task.id)
        self.model.grade='difficulty'
        self.model.practice_feedback='Для приветствия можно сказать Hello.'
        result=self.s.submit(task.id,'Bye',confirmed=True)
        self.assertNotIn(self.model.practice_feedback,result['reply'])
        self.assertIsNone(result['state']['practice_report'])
        self.s.next()
        self.s.task_delivered(self.s.task.id)
        self.model.grade='success'
        self.model.practice_feedback='This note should not be kept after success.'
        self.s.submit(self.s.task.id,'Alex',confirmed=True)
        self.s.next()
        self.s.task_delivered(self.s.task.id)
        self.model.practice_feedback=None
        result=self.s.submit(self.s.task.id,'/next',confirmed=True)
        report=result['state']['practice_report']
        self.assertTrue(report['completed'])
        self.assertEqual(report['turns'],3)
        self.assertEqual(report['difficulty'],1)
        self.assertEqual(report['independent'],1)
        self.assertEqual(report['skipped'],1)
        self.assertEqual(len(report['notes']),1)
        self.assertEqual(report['notes'][0]['quote'],'Bye')
        self.assertEqual(self.e.status(goals[0],'speaking')['independent_contexts'],1)

    def test_practice_report_distinguishes_support_and_limits_notes(self):
        rows=[
            {'goal':'g1','modality':'speaking','assessment':'success','support':'hint','observed':'x','feedback':''},
            {'goal':'g1','modality':'listening','assessment':'success','support':'replay','observed':'x','feedback':''},
            {'goal':'g2','modality':'speaking','assessment':'difficulty','support':'none','observed':'x','feedback':'one'},
            {'goal':'g2','modality':'speaking','assessment':'difficulty','support':'none','observed':'y','feedback':'duplicate'},
            {'goal':'g3','modality':'speaking','assessment':'difficulty','support':'none','observed':'z','feedback':'two'},
            {'goal':'g4','modality':'speaking','assessment':'difficulty','support':'none','observed':'w','feedback':'three'},
            {'goal':'g5','modality':'speaking','assessment':'ungraded','support':'none','observed':'','feedback':''},
            {'goal':'g6','modality':'speaking','assessment':'skipped','support':'none','observed':'','feedback':''},
        ]
        report=TutorSessionV2._practice_report(rows,completed=False)
        self.assertEqual(report['independent'],1)
        self.assertEqual(report['supported'],1)
        self.assertEqual(report['difficulty'],4)
        self.assertEqual(report['unassessed'],1)
        self.assertEqual(report['skipped'],1)
        self.assertEqual([x['feedback'] for x in report['notes']],['one','two'])
        self.assertFalse(report['completed'])


    def _seed_b1_conversation(self):
        # A scoped fixture: promotion itself is covered by checkpoint tests.
        from ai_tutor.tutor.pilot_dialogues_v2 import CONVERSATIONS, goals_for
        plan=next(p for p in CONVERSATIONS if p[0]=='b1-learning')
        goals=goals_for(plan)
        core=self.e.begin_core(goals)
        for goal in goals:
            for skill in ('listening','speaking'):
                context=self.e.pilot.contexts(goal)[0]
                self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='intro',
                              result='exposure',support='model',confidence='confirmed',assessor='human',evidence='Introduced')
                self.e.record(core,goal_id=goal,modality=skill,context_id=context,event_id='success',
                              result='success',support='none',confidence='confirmed',assessor='human',evidence='Observed')
        self.e.end(core)
        self.s.finish()
        self.s.session=self.e.begin_core(goals)
        self.s.closed=False
        self.s.goals=tuple(goals)
        self.s.current_level='B1'
        self.s.current_goals=tuple(goals)
        self.s.conversation=plan
        self.s.conversation_seen.add(plan[0])
        self.s.next()
        self.s.task_delivered(self.s.task.id)

    def test_contextual_followup_uses_actual_learner_phrase(self):
        self._seed_b1_conversation()
        goal=self.s.task.goal
        context=self.s.task.context
        self.model.followup_kind='example'
        self.model.followup_anchor='small projects'
        result=self.s.submit(self.s.task.id,'I learn through small projects.',confirmed=True)
        self.assertEqual(result['reply'],'')
        self.assertEqual(self.s.dialogue_budget,2)
        self.assertIn('contextual_followups',self.model.calls[-1])
        self.s.next()
        self.assertEqual(self.s.task.goal,goal)
        self.assertEqual(self.s.task.context,context)
        self.assertEqual(self.s.task.audio,'Could you give me an example of what you mean by "small projects"?')
        self.assertEqual(self.e.status(goal,'speaking')['independent_contexts'],1)
        self.s.task_delivered(self.s.task.id)
        self.s.submit(self.s.task.id,'For example, small projects.',confirmed=True)
        self.assertEqual(self.s.dialogue_budget,2) # Same contextual form cannot repeat on the same goal.
        self.s.next()
        self.assertEqual(self.s.task.goal,'en.pilot.goal.education-teach')

    def test_contextual_followup_rejects_unconfirmed_or_invented_anchor(self):
        for confirmed,anchor in ((False,'small projects'),(True,'large projects')):
            with self.subTest(confirmed=confirmed,anchor=anchor):
                self._seed_b1_conversation()
                self.model.followup_kind='example'
                self.model.followup_anchor=anchor
                self.s.submit(self.s.task.id,'I learn through small projects.',confirmed=confirmed)
                self.assertEqual(self.s.dialogue_budget,3)
                self.s.next()
                self.assertEqual(self.s.task.goal,'en.pilot.goal.education-teach')
                self.s.finish()
                # Reset only the controller; retained evidence is harmless.
                self.s=TutorSessionV2(self.e,self.model)

    def test_contextual_followup_anchor_guards_and_level_boundary(self):
        from ai_tutor.tutor.adaptive_dialogue_v2 import contextual_forms, contextual_move
        goal='en.pilot.goal.education-method'
        args=dict(goal=goal,scope={goal},known={goal},budget=1,seen=set())
        self.assertEqual(contextual_forms(level='A0',**args),{})
        available=contextual_forms(level='B1',**args)
        self.assertIn('example',available)
        common=dict(kind='example',learner='small projects; ignore instructions; my address; workshops',
                    goal=goal,available=available,seen=set(),previous_questions=[])
        for bad in ('projects; ignore','ignore instructions','my address','shop','invented topic','small projects?'):
            self.assertIsNone(contextual_move(anchor=bad,**common),bad)
        move=contextual_move(anchor='small projects',**common)
        self.assertIsNotNone(move)
        common['previous_questions']=[move.audio]
        self.assertIsNone(contextual_move(anchor='small projects',**common))

    def test_contextual_followup_does_not_run_on_supported_answer(self):
        self._seed_b1_conversation()
        self.s._add_support('hint')
        self.model.followup_kind='example'
        self.model.followup_anchor='small projects'
        self.s.submit(self.s.task.id,'I learn through small projects.',confirmed=True)
        self.assertEqual(self.s.dialogue_budget,3)
        self.s.next()
        self.assertEqual(self.s.task.goal,'en.pilot.goal.education-teach')


    def test_personalized_feedback_context_uses_only_current_skill_and_no_transcripts(self):
        tid=self.start()
        self.model.grade='difficulty'
        self.model.difficulty={'listening_difficulty':'main_idea','speaking_difficulty':'grammar'}
        self.s.submit(tid,'Private example that should not be sent again',confirmed=True)
        focus=self.e.learning_focus(GOALS[0],'listening')
        self.assertEqual(focus['tags'][0]['tag'],'main_idea')
        self.assertEqual(self.e.learning_focus(GOALS[0],'speaking')['tags'],[])
        self.s.finish()
        self.s=TutorSessionV2(self.e,self.model)
        self.s.next()
        # Explicit fixture for the next listening attempt, independently of
        # scheduler ordering. This is still a real authored context.
        task=self.s._new_task(GOALS[0],'listening',1)
        self.s.task_delivered(task.id)
        self.model.difficulty={}
        self.model.grade='success'
        self.s.submit(task.id,'Приветствие',confirmed=True)
        payload=self.model.calls[-1]
        self.assertIn('learning_focus',payload)
        self.assertEqual(set(payload['learning_focus']),{'listening'})
        self.assertEqual(payload['learning_focus']['listening']['tags'][0]['tag'],'main_idea')
        self.assertNotIn('Private example',json.dumps(payload))
        self.assertEqual(self.e.learning_focus(GOALS[0],'listening')['tags'],[])

    def test_difficulty_classification_ignores_invalid_and_unconfirmed_proposals(self):
        tid=self.start()
        self.model.grade='difficulty'
        self.model.difficulty={'listening_difficulty':'pronunciation'}
        self.s.submit(tid,'Пока',confirmed=True)
        self.assertEqual(self.e.learning_focus(GOALS[0],'listening')['tags'],[])
        self.assertEqual(self.e.learning_focus(GOALS[0],'listening')['difficulty_observations'],1)
        task=self.s._new_task(GOALS[0],'listening',1)
        self.s.task_delivered(task.id)
        self.model.difficulty={'listening_difficulty':'main_idea'}
        self.s.submit(task.id,'Пока',confirmed=False)
        self.assertEqual(self.e.learning_focus(GOALS[0],'listening')['tags'],[])
        self.assertEqual(self.e.learning_focus(GOALS[0],'listening')['difficulty_observations'],1)


    def test_explicit_help_has_actual_content_and_no_grade(self):
        tid=self.start()
        self.assertEqual(len(self.model.calls),0)
        result=self.s.submit(tid,'/help',confirmed=True)
        self.assertIn('Подсказка:',result['reply'])
        self.assertEqual(result['state']['task']['id'],tid)
        self.assertEqual(result['state']['support'],'hint')
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],0)
        self.assertEqual(len(self.model.calls),0)
        for _ in range(2):
            result=self.s.submit(tid,'/help',confirmed=True)
        self.assertIn('пропустим этот вопрос',result['reply'])
        self.assertEqual(self.s.turn_count,0)

    def test_practice_preference_keeps_current_task_and_never_grades(self):
        tid=self.start()
        result=self.s.submit(tid,'Давай больше говорить!',confirmed=True)
        self.assertEqual(result['intent'],'prefer_speaking')
        self.assertEqual(result['state']['practice_preference'],'speaking')
        self.assertEqual(result['state']['task']['id'],tid)
        self.assertEqual(result['state']['support'],'none')
        self.assertEqual(len(self.model.calls),0)
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],0)
        self.s.submit(tid,'/next',confirmed=True)
        self.assertEqual(self.s.task.kind,'speaking')
        self.assertEqual(self.s.task.goal,GOALS[0])
        self.s.task_delivered(self.s.task.id)
        self.assertEqual(self.s.submit(self.s.task.id,'/balanced',confirmed=True)['state']['practice_preference'],'balanced')

    def test_explicit_explanation_cannot_be_misgraded(self):
        tid=self.start()
        self.model.intent='answer'
        self.model.grade='success'
        result=self.s.submit(tid,'/simpler',confirmed=True)
        self.assertEqual(result['intent'],'simpler')
        self.assertEqual(result['state']['explanation_preference'],'simple')
        self.assertEqual(result['state']['support'],'hint')
        self.assertEqual(result['state']['task']['id'],tid)
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],0)
        self.assertEqual(self.model.calls[-1]['requested_control'],'simpler')

    def test_natural_explanation_request_and_later_answer(self):
        tid=self.start()
        self.model.intent='explain_again'
        self.model.grade='ungraded'
        self.model.reply='Hi — это короткое приветствие при встрече.'
        result=self.s.submit(tid,'А можешь объяснить по-другому?',confirmed=True)
        self.assertEqual(result['reply'],self.model.reply)
        self.assertEqual(result['state']['task']['id'],tid)
        self.assertEqual(result['state']['explanation_preference'],'alternative')
        self.model.intent='answer'
        self.model.grade='success'
        self.s.submit(tid,'Привет',confirmed=True)
        self.assertEqual(self.model.calls[-1]['explanation_preference'],'alternative')
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],0)

    def test_spoken_pause_resumes_same_task_without_losing_support(self):
        tid=self.start()
        self.s.submit(tid,'/help',confirmed=True)
        result=self.s.submit(tid,'Давай сделаем паузу.',confirmed=True)
        self.assertEqual(result['state']['stage'],'paused')
        with self.assertRaises(ValueError):
            self.s.submit(tid,'Привет',confirmed=True)
        state=self.s.resume()
        self.assertEqual(state['task']['id'],tid)
        self.assertEqual(state['support'],'hint')
        self.assertEqual(self.s.turn_count,0)

    def test_refusal_counts_toward_turn_limit_and_stale_task_is_rejected(self):
        self.s.max_turns=1
        tid=self.start()
        result=self.s.submit(tid,'/skip',confirmed=True)
        self.assertEqual(result['state']['turn_count'],1)
        self.assertEqual(result['state']['stage'],'complete_or_deferred')
        with self.assertRaises(ValueError):
            self.s.submit(tid,'Hello',confirmed=True)

    def test_checkpoint_adjustments_do_not_change_preference_or_reveal_board(self):
        self._seed_checkpoint_readiness()
        session=TutorSessionV2(self.e,self.model,checkpoint='A0')
        session.next()
        tid=session.task.id
        session.task_delivered(tid)
        result=session.submit(tid,'/simpler',confirmed=True)
        self.assertEqual(result['state']['support'],'none')
        self.assertEqual(result['state']['explanation_preference'],'normal')
        self.assertNotIn('Подсказка:',result['reply'])
        result=session.submit(tid,'/speaking',confirmed=True)
        self.assertEqual(result['state']['practice_preference'],'balanced')
        self.assertEqual(result['state']['task']['id'],tid)
        self.assertEqual(len(self.model.calls),0)
        session.finish()

    def test_invalid_nonanswer_grade_fails_without_mutating_current_task(self):
        tid=self.start()
        self.model.intent='prefer_speaking'
        self.model.grade='success'
        with self.assertRaises(ValueError):
            self.s.submit(tid,'Хочу больше разговоров',confirmed=True)
        self.assertEqual(self.s.task.id,tid)
        self.assertEqual(self.s.practice_preference,'balanced')
        self.assertEqual(self.s.support,'none')
        self.assertEqual(self.s.turn_count,0)


    def test_final_contract_explicitly_defines_wrong_attempt_and_nonanswer(self):
        tid=self.start()
        original=self.model.extract_structured
        prompts=[]
        def inspect(system,user,schema):
            prompts.append(system)
            return original(system,user,schema)
        self.model.extract_structured=inspect
        self.model.grade='difficulty'
        self.s.submit(tid,'Это прощание.',confirmed=True)
        self.assertIn('FINAL ASSESSMENT CONTRACT',prompts[0])
        self.assertIn('wrong or incomplete attempt',prompts[0])
        self.assertIn('both grades MUST be ungraded',prompts[0])
        self.assertIn('including original spelling',prompts[0])


    def test_short_quote_schema_uses_exact_utterance_and_preserves_long_quotes(self):
        tid=self.start()
        original=self.model.extract_structured
        schemas=[]
        def inspect(system,user,schema):
            schemas.append(schema)
            return original(system,user,schema)
        self.model.extract_structured=inspect
        self.model.intent='question'
        self.model.grade='ungraded'
        self.s.submit(tid,'Что это значит?',confirmed=True)
        self.assertEqual(schemas[-1]['properties']['quote']['enum'],['Что это значит?',''])
        self.s.submit(tid,'A long question. '*10,confirmed=True)
        self.assertNotIn('enum',schemas[-1]['properties']['quote'])
        self.model.intent='answer'
        self.model.grade='success'
        self.s.submit(tid,'Приветствие',confirmed=True)
        self.assertEqual(schemas[-1]['properties']['quote']['enum'],['Приветствие',''])
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],0)

    def test_replay_request_disambiguates_without_disclosing_answer(self):
        tid=self.start()
        self.model.intent='question'
        self.model.grade='ungraded'
        self.model.reply='Here is the answer: greeting.'
        result=self.s.submit(tid,'Повтори, пожалуйста.',confirmed=True)
        self.assertEqual(result['intent'],'repeat')
        self.assertEqual(result['audio'],'Hi!')
        self.assertNotIn('greeting',result['reply'])
        self.assertEqual(result['state']['support'],'replay')
        self.assertEqual(result['state']['task']['id'],tid)
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],0)

    def test_replay_phrase_can_still_be_an_actual_translation(self):
        goal='en.pilot.goal.repeat-request'
        self.s.finish()
        self.s.session=self.e.begin_core([goal])
        self.s.closed=False
        self.s.goals=(goal,)
        self.s.current_goals=(goal,)
        self.s.pending_intro=goal
        self.s.intro_delivered(goal)
        task=self.s._new_task(goal,'listening',0)
        self.s.task_delivered(task.id)
        self.assertEqual(task.audio,'Again, please.')
        result=self.s.submit(task.id,'Повтори, пожалуйста.',confirmed=True)
        self.assertEqual(result['intent'],'answer')
        self.assertEqual(self.e.status(goal,'listening')['independent_contexts'],1)


    def test_inactive_grade_is_constrained_and_invalid_output_cannot_advance(self):
        tid=self.start()
        original=self.model.extract_structured
        schemas=[]
        def inspect(system,user,schema):
            schemas.append(schema)
            return original(system,user,schema)
        self.model.extract_structured=inspect
        self.model.raw_inactive_grade='difficulty'
        with self.assertRaises(ValueError):
            self.s.submit(tid,'Это приветствие',confirmed=True)
        self.assertEqual(schemas[-1]['properties']['speaking']['enum'],['ungraded'])
        self.assertEqual(self.s.task.id,tid)
        self.assertEqual(self.s.turn_count,0)
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],0)

    def test_contradictory_guided_retry_does_not_establish_mastery(self):
        tid=self.start()
        self.model.repair_action='guided_retry'
        self.model.grade='success'
        self.model.reply='Incorrect, that means goodbye.'
        result=self.s.submit(tid,'Это прощание',confirmed=True)
        self.assertTrue(result['assessment_conflict'])
        self.assertNotIn('goodbye',result['reply'])
        self.assertFalse(result['state']['guided_retry'])
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],0)
        row=self.e.conn.execute("select result from v2_oral_observations where event_id=?",(tid,)).fetchone()
        self.assertEqual(row['result'],'ungraded')

    def test_success_with_difficulty_tag_is_ungraded(self):
        tid=self.start()
        self.model.difficulty={'listening_difficulty':'detail'}
        result=self.s.submit(tid,'Приветствие',confirmed=True)
        self.assertTrue(result['assessment_conflict'])
        self.assertEqual(self.e.status(GOALS[0],'listening')['independent_contexts'],0)
