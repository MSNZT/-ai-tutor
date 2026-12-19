import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from ai_tutor.tutor.oral_evidence import OralEvidence, Pilot


class OralEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.conn=sqlite3.connect(':memory:')
        self.addCleanup(self.conn.close)
        self.conn.row_factory=sqlite3.Row
        self.conn.execute('pragma foreign_keys=on')
        self.conn.execute('create table profiles(id integer primary key,target_language text)')
        self.conn.executemany('insert into profiles values(?,?)',[(1,'en'),(2,'en'),(3,'es')])
        self.conn.commit()
        self.storage=SimpleNamespace(conn=self.conn)
        self.now=datetime(2026,1,1,tzinfo=timezone.utc)
        self.core=OralEvidence(self.storage,1,clock=lambda:self.now)
        self.goal='en.pilot.goal.greet'
        self.session=self.core.begin_core([self.goal])
        self.contexts=self.core.pilot.contexts(self.goal)

    def event(self, event_id, *, skill='speaking', context=0, result='success', support='none', confidence='confirmed', goal=None, session=None, difficulty_tag=None):
        goal=goal or self.goal
        return self.core.record(session or self.session,goal_id=goal,modality=skill,
            context_id=self.core.pilot.contexts(goal)[context],event_id=event_id,
            result=result,support=support,confidence=confidence,assessor='human',evidence='Observed learner response',difficulty_tag=difficulty_tag)

    def demonstrate(self,goal,skill,session):
        self.event('exposure',goal=goal,skill=skill,session=session,result='exposure')
        self.event('first',goal=goal,skill=skill,session=session)
        self.event('second',goal=goal,skill=skill,session=session,context=1)

    def test_requires_exposure(self):
        with self.assertRaises(ValueError):self.event('premature')

    def test_distinct_contexts_and_idempotence(self):
        self.event('intro',result='exposure')
        self.assertTrue(self.event('first'))
        self.assertFalse(self.event('first'))
        with self.assertRaises(ValueError):self.event('first',context=1)
        self.event('another')
        self.assertFalse(self.core.status(self.goal,'speaking')['demonstrated'])
        self.event('second',context=1)
        self.assertTrue(self.core.status(self.goal,'speaking')['demonstrated'])
        self.assertFalse(self.core.status(self.goal,'listening')['demonstrated'])

    def test_support_and_uncertainty(self):
        self.event('intro',result='exposure')
        self.event('hinted',support='hint')
        self.event('modelled',support='model',context=1)
        with self.assertRaises(ValueError):self.event('uncertain',confidence='uncertain')
        self.event('uncertain',confidence='uncertain',result='ungraded')
        self.assertFalse(self.core.status(self.goal,'speaking')['demonstrated'])
        self.event('intro-listen',skill='listening',result='exposure')
        self.event('heard',skill='listening',support='replay')
        self.event('read',skill='listening',support='transcript',context=1)
        self.assertEqual(self.core.status(self.goal,'listening')['independent_contexts'],1)

    def test_delayed_and_repair(self):
        self.demonstrate(self.goal,'speaking',self.session)
        self.event('too-early',context=2)
        self.assertFalse(self.core.status(self.goal,'speaking')['retained'])
        self.now+=timedelta(days=1)
        self.assertTrue(self.core.status(self.goal,'speaking')['delayed_due'])
        self.event('next-day',context=2)
        self.assertTrue(self.core.status(self.goal,'speaking')['retained'])
        self.event('mistake',result='difficulty')
        status=self.core.status(self.goal,'speaking')
        self.assertTrue(status['demonstrated'])
        self.assertTrue(status['retained'])
        self.assertTrue(status['repair_due'])

    def test_marathon_scope(self):
        mid='en.pilot.marathon.01'
        with self.assertRaises(ValueError):self.core.begin_marathon(mid,'speaking_marathon')
        required=self.core.pilot.marathons[mid]['required_for_speaking']
        session=self.core.begin_core(required)
        for g in required:self.demonstrate(g,'speaking',session)
        scope=self.core.marathon_scope(mid,'speaking_marathon')
        self.assertTrue(scope['ready'])
        self.assertEqual(set(scope['goal_ids']),set(required))
        self.assertNotIn('en.pilot.goal.origin',scope['goal_ids'])
        self.assertFalse(self.core.marathon_scope(mid,'immersion_marathon')['ready'])
        marathon=self.core.begin_marathon(mid,'speaking_marathon')
        with self.assertRaises(ValueError):self.event('new-topic',goal='en.pilot.goal.origin',session=marathon)
        with self.assertRaises(ValueError):self.event('new-modality',skill='listening',session=marathon)
        with self.assertRaises(ValueError):self.event('new-material',result='exposure',session=marathon)
        with self.assertRaises(ValueError):self.event('transfer',session=marathon)
        with self.assertRaises(ValueError):self.event('delayed',context=2,session=marathon)
        self.assertTrue(self.core.record(marathon,goal_id=self.goal,modality='speaking',context_id=self.goal+':conversation:01',event_id='practice',result='success',support='none',confidence='confirmed',assessor='human',evidence='Observed greeting'))
        for g in required:self.demonstrate(g,'listening',session)
        self.assertTrue(self.core.marathon_scope(mid,'immersion_marathon')['ready'])

    def test_isolation_close_and_delete(self):
        self.demonstrate(self.goal,'speaking',self.session)
        other=OralEvidence(self.storage,2)
        self.assertFalse(other.status(self.goal,'speaking')['introduced'])
        with self.assertRaises(ValueError):other.end(self.session)
        with self.assertRaises(ValueError):OralEvidence(self.storage,3)
        self.core.end(self.session)
        with self.assertRaises(ValueError):self.event('late')
        with self.conn:self.conn.execute('delete from profiles where id=1')
        self.assertEqual(self.conn.execute('select count(*) from v2_oral_observations').fetchone()[0],0)


    def test_learning_focus_persists_and_is_profile_and_modality_scoped(self):
        self.event('intro',result='exposure')
        self.event('first',result='difficulty',difficulty_tag='grammar')
        self.event('again',result='difficulty',difficulty_tag='grammar')
        self.core.end(self.session)
        next_session=self.core.begin_core([self.goal])
        self.event('third',result='difficulty',difficulty_tag='grammar',session=next_session)
        self.event('supported',support='hint',session=next_session)
        reopened=OralEvidence(self.storage,1,clock=lambda:self.now)
        focus=reopened.learning_focus(self.goal,'speaking')
        self.assertEqual(focus['difficulty_observations'],3)
        self.assertEqual(focus['difficulty_sessions'],2)
        self.assertEqual(focus['supported_successes'],1)
        self.assertEqual(focus['tags'],[{'tag':'grammar','observations':3,'sessions':2,'repeated_across_sessions':True}])
        self.assertEqual(reopened.learning_focus(self.goal,'listening')['tags'],[])
        self.assertEqual(OralEvidence(self.storage,2).learning_focus(self.goal,'speaking')['tags'],[])
        self.assertNotIn('Observed learner response',str(focus))
        self.assertTrue(reopened.status(self.goal,'speaking')['repair_due'])
        self.event('recovered',context=1,session=next_session)
        self.assertFalse(reopened.status(self.goal,'speaking')['repair_due'])
        self.assertEqual(reopened.learning_focus(self.goal,'speaking')['difficulty_observations'],0)

    def test_difficulty_tags_atomic_idempotent_and_cascade(self):
        self.event('intro',result='exposure')
        with self.assertRaises(ValueError):
            self.event('success-tag',difficulty_tag='grammar')
        with self.assertRaises(ValueError):
            self.event('wrong-modality',result='difficulty',difficulty_tag='main_idea')
        self.assertTrue(self.event('mistake',result='difficulty',difficulty_tag='grammar'))
        self.assertFalse(self.event('mistake',result='difficulty',difficulty_tag='grammar'))
        with self.assertRaises(ValueError):
            self.event('mistake',result='difficulty',difficulty_tag='vocabulary')
        self.assertEqual(self.conn.execute('select count(*) from v2_oral_difficulty_tags').fetchone()[0],1)
        with self.conn:self.conn.execute('delete from profiles where id=1')
        self.assertEqual(self.conn.execute('select count(*) from v2_oral_difficulty_tags').fetchone()[0],0)

    def test_conversation_success_does_not_clear_independent_repair(self):
        from ai_tutor.tutor.pilot_dialogues_v2 import CONVERSATIONS, goals_for
        plan=next(p for p in CONVERSATIONS if self.goal in goals_for(p))
        self.demonstrate(self.goal,'speaking',self.session)
        self.event('mistake',result='difficulty',difficulty_tag='grammar')
        self.core.record(self.session,goal_id=self.goal,modality='speaking',
                         context_id=self.goal+':conversation:'+plan[0],event_id='practice',
                         result='success',support='none',confidence='confirmed',
                         assessor='human',evidence='Observed learner response')
        self.assertTrue(self.core.status(self.goal,'speaking')['repair_due'])
        self.assertEqual(self.core.learning_focus(self.goal,'speaking')['difficulty_observations'],1)
        self.event('repair',context=1)
        self.assertFalse(self.core.status(self.goal,'speaking')['repair_due'])
        self.assertEqual(self.core.learning_focus(self.goal,'speaking')['tags'],[])


if __name__=='__main__':
    unittest.main()
