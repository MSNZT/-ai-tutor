"""Stateful journeys using a real temporary SQLite file and a fake LLM.

These tests verify controller invariants, not actual language competence,
model judgment, STT accuracy, TTS quality or production database migrations.
"""
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace

from ai_tutor.inference.provider import ProviderUnavailable
from ai_tutor.tutor.oral_evidence import OralEvidence
from ai_tutor.tutor.session_v2 import TutorSessionV2, GOALS
from test_session_v2 import FakeProvider


class FaultProvider(FakeProvider):
    fault=None
    def extract_structured(self,system,user,schema):
        if self.fault=='unavailable':
            raise ProviderUnavailable('offline')
        if self.fault=='malformed':
            return '{'
        if self.fault=='foreign_quote':
            raw=json.loads(super().extract_structured(system,user,schema))
            raw['quote']='not present in the learner utterance'
            return json.dumps(raw)
        if self.fault=='invalid_intent':
            raw=json.loads(super().extract_structured(system,user,schema))
            raw['intent']='unlock_level'
            return json.dumps(raw)
        return super().extract_structured(system,user,schema)


class SessionJourneyTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db=Path(self.folder.name)/'learning.db'
        self.conn=None
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.provider=FaultProvider()
        self._open()
        self.addCleanup(self._close)
        self.conn.execute('create table profiles(id integer primary key,target_language text)')
        self.conn.executemany('insert into profiles values(?,?)',[(1,'en'),(2,'en')])
        self.conn.commit()
        self._core()

    def _open(self):
        self.conn=sqlite3.connect(self.db)
        self.conn.row_factory=sqlite3.Row
        self.conn.execute('pragma foreign_keys=on')

    def _close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn=None

    def _core(self,profile=1,**kwargs):
        self.e=OralEvidence(SimpleNamespace(conn=self.conn),profile,clock=lambda:self.now)
        self.s=TutorSessionV2(self.e,self.provider,**kwargs)

    def _restart(self,*,graceful=True,profile=1,**kwargs):
        if graceful:
            self.s.finish()
        self._close()
        self._open()
        self._core(profile,**kwargs)

    def _task(self):
        state=self.s.next()
        while state['stage']=='introduce':
            state=self.s.intro_delivered(state['goal'])
        self.assertEqual(state['stage'],'dialogue')
        self.s.task_delivered(self.s.task.id)
        return self.s.task

    def _answer(self,task,**kwargs):
        # Deliberately fake judgments: correctness is not under test.
        text='Это приветствие' if task.kind=='listening' else 'Hello, my name is Alex.'
        return self.s.submit(task.id,text,confirmed=True,**kwargs)

    def _count(self):
        return self.conn.execute('select count(*) from v2_oral_observations').fetchone()[0]

    def test_crash_after_help_does_not_make_same_context_independent(self):
        task=self._task()
        self.assertEqual(task.kind,'listening')
        before=self._count()
        self.s.submit(task.id,'/help',confirmed=True)
        self.assertEqual(self._count(),before)
        self._restart(graceful=False)
        self.assertEqual(self.e.recent_assistance(task.goal,task.kind,task.context),'hint')
        fresh=self._task()
        self.assertNotEqual((fresh.kind,fresh.context),(task.kind,task.context))
        self.assertEqual(self.s.support,'none')
        self.assertEqual(self.e.status(task.goal,task.kind)['independent_contexts'],0)
        # A caller cannot accidentally record an independent success on the
        # recently disclosed slot, even outside the normal scheduler.
        with self.assertRaises(ValueError):
            self.e.record(self.s.session,goal_id=task.goal,modality=task.kind,
                          context_id=task.context,event_id='unsafe',result='success',
                          support='none',confidence='confirmed',assessor='human',evidence='Observed')
        self.assertEqual(self._count(),before)
        self._answer(fresh)
        self.assertEqual(self.e.status(fresh.goal,fresh.kind)['independent_contexts'],1)

    def test_assistance_is_isolated_and_expires_at_explicit_boundary(self):
        task=self._task()
        self.s.reveal_transcript(task.id)
        self._restart(profile=2)
        self.assertEqual(self.e.recent_assistance(task.goal,task.kind,task.context),'none')
        independent=self._task()
        self.assertEqual((independent.goal,independent.kind,independent.context),(task.goal,task.kind,task.context))
        self._answer(independent)
        self._restart(profile=1)
        self.assertEqual(self.e.recent_assistance(task.goal,task.kind,task.context),'transcript')
        self.assertEqual(self.e.status(task.goal,task.kind)['independent_contexts'],0)
        self.now+=timedelta(hours=23,minutes=59)
        self.assertEqual(self.e.recent_assistance(task.goal,task.kind,task.context),'transcript')
        self.now+=timedelta(minutes=1)
        self.assertEqual(self.e.recent_assistance(task.goal,task.kind,task.context),'none')
        self._restart()
        fresh=self._task()
        self.assertEqual((fresh.goal,fresh.kind,fresh.context),(task.goal,task.kind,task.context))
        self._answer(fresh)
        self.assertEqual(self.e.status(task.goal,task.kind)['independent_contexts'],1)

    def test_assistance_survives_restart_and_profile_deletion_cascades(self):
        task=self._task()
        self.s.submit(task.id,'/help',confirmed=True)
        self.s.reveal_transcript(task.id)
        self._restart()
        self.assertEqual(self.e.recent_assistance(task.goal,task.kind,task.context),'transcript')
        self.s.finish()
        with self.conn:
            self.conn.execute('delete from profiles where id=1')
        self.assertEqual(self.conn.execute('select count(*) from v2_oral_assistance').fetchone()[0],0)
        self.assertEqual(self._count(),0)

    def test_faults_pause_recovery_and_stale_event_in_one_session(self):
        task=self._task()
        before=self._count()
        for fault,error in (('malformed',ValueError),('foreign_quote',ValueError),
                            ('invalid_intent',ValueError),('unavailable',ProviderUnavailable)):
            with self.subTest(fault=fault):
                self.provider.fault=fault
                with self.assertRaises(error):
                    self._answer(task)
                self.assertEqual(self.s.task.id,task.id)
                self.assertEqual(self.s.support,'none')
                self.assertEqual(self.s.turn_count,0)
                self.assertEqual(self._count(),before)
        self.provider.fault=None
        self.s.submit(task.id,'/pause',confirmed=True)
        with self.assertRaises(ValueError):
            self._answer(task)
        self.assertEqual(self.s.resume()['task']['id'],task.id)
        self._answer(task)
        self.assertEqual(self._count(),before+1)
        with self.assertRaises(ValueError):
            self._answer(task)
        self.assertEqual(self._count(),before+1)
        self._restart()
        fresh=self._task()
        self.assertNotEqual(fresh.id,task.id)
        self.assertNotEqual((fresh.kind,fresh.context),(task.kind,task.context))
        self.assertEqual(self.e.status(task.goal,task.kind)['independent_contexts'],1)

    def test_combined_learning_journey_across_four_sessions(self):
        # Four separate launches, with mixed success, assistance, skips,
        # pauses and a transient model error. Track all event identities.
        ids=set()
        for index in range(4):
            if index:
                self.now+=timedelta(days=1)
                self._restart(max_turns=10)
            else:
                self.s.max_turns=10
            for turn in range(10):
                state=self.s.next()
                while state['stage']=='introduce':
                    self.assertIn(state['goal'],GOALS)
                    state=self.s.intro_delivered(state['goal'])
                if state['stage']=='complete_or_deferred':
                    break
                task=self._task()
                self.assertNotIn(task.id,ids)
                ids.add(task.id)
                self.assertIn(task.goal,GOALS)
                if turn==1:
                    self.s.submit(task.id,'/help',confirmed=True)
                    self.s.submit(task.id,'/pause',confirmed=True)
                    self.s.resume()
                    self.assertEqual(self.s.support,'hint')
                elif turn==3:
                    self.s.submit(task.id,'/next',confirmed=True)
                    continue
                elif turn==5:
                    self.provider.fault='malformed'
                    before=self._count()
                    with self.assertRaises(ValueError):
                        self._answer(task)
                    self.assertEqual(self._count(),before)
                    self.provider.fault=None
                self._answer(task)
            self.assertLessEqual(self.s.turn_count,10)
            self.assertFalse(self.e.level_unlocked('A1'))
            self.assertEqual(self.conn.execute('pragma foreign_key_check').fetchall(),[])
            self.assertEqual(self.conn.execute('pragma integrity_check').fetchone()[0],'ok')
        self.assertGreaterEqual(len(ids),20)
        self.assertTrue(self.e.status(GOALS[0],'listening')['introduced'])
        self.assertTrue(self.e.status(GOALS[0],'speaking')['introduced'])
        self.assertGreater(self._count(),20)


if __name__=='__main__':
    unittest.main()
