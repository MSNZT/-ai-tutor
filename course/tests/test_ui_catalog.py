import sys
import sqlite3
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ui_catalog import public_dashboard,change_profile,DEFAULT_PROFILE
from session_lock import session_lock
from course_session import CourseSession

def create_legacy_profile(db):
    public_dashboard(db,ROOT)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO ui_profiles(id,name,language,study_level) VALUES (?,?,?,?)",(DEFAULT_PROFILE,"Legacy learner","en","A0"))
        conn.execute("UPDATE ui_profile_state SET active=? WHERE singleton=1",(DEFAULT_PROFILE,))

class UIContractTests(unittest.TestCase):
    def test_fresh_database_requires_profile_choice(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            data=public_dashboard(db,ROOT)
            self.assertIsNone(data["profile"])
            self.assertEqual(data["profiles"],[])
            self.assertEqual(data["current"],{})
            self.assertIsNone(data["a0_assessment"])
            created=change_profile(db,ROOT,"create",name="Learner",level="A1")
            self.assertEqual(created["level"],"A1")
            self.assertIsNone(created["a0_assessment"])
            self.assertEqual(len(created["profiles"]),1)
            self.assertEqual(public_dashboard(db,ROOT)["profile"],created["profile"])

    def test_dashboard_actual_route_and_progress(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            create_legacy_profile(db)
            a=public_dashboard(db,ROOT)
            self.assertEqual(a["totals"]["lessons"],95)
            self.assertEqual(a["totals"]["steps"],603)
            self.assertEqual(a["totals"]["completed_steps"],0)
            self.assertEqual(a["current"]["lesson"]["id"],"greetings")
            self.assertEqual(a["vocabulary"],[])
            self.assertEqual(a["current"]["topics"],[])
            self.assertEqual(a["learning"]["introduced_skills"],0)
            self.assertEqual(a["a0_assessment"]["totals"]["outcomes"],57)
            self.assertEqual(a["a0_assessment"]["totals"]["paired_candidates"],0)
            self.assertIsNone(a["a0_assessment"]["next_check"])
            self.assertEqual(a["a0_assessment"]["remediation"]["status"],"no_gaps")
            self.assertEqual(a["a0_assessment"]["remediation"]["lessons"],[])
            self.assertTrue(all(not any(m[k] for k in ("verified","unverified","needs_review","recovery_due")) for m in a["learning"]["modes"]))
            session=CourseSession(db,ROOT,allow_draft=True)
            p=session.guided_planner(DEFAULT_PROFILE)
            self.assertTrue(p.observe("greetings.01",transcript="Hello",confirmed=True))
            b=public_dashboard(db,ROOT)
            self.assertEqual(b["totals"]["completed_steps"],1)
            self.assertGreater(b["learning"]["introduced_skills"],0)
            self.assertTrue(all(m["verified"]==0 for m in b["learning"]["modes"]))
            self.assertEqual(b["mastery_status"],"not_validated")
            self.assertEqual(b["a0_assessment"]["totals"]["initial_candidates"],0)
            self.assertIsNone(b["a0_assessment"]["level_awarded"])
            self.assertFalse(any("criterion" in str(lesson) for phase in b["phases"] for lesson in phase["lessons"]))
    def test_completed_last_step_waits_for_tutor_reply_before_next_lesson(self):
        from guided_test_fixtures import complete_step_fixture
        from ui_catalog import completed_replay_lesson
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            create_legacy_profile(db)
            session=CourseSession(db,ROOT,allow_draft=True)
            planner=session.guided_planner(DEFAULT_PROFILE)
            while (action:=planner.next())["action"]=="guided_step":
                complete_step_fixture(self,planner,action["step"])
            planner=session.guided_planner(DEFAULT_PROFILE,phase="a0.phase.02")
            while planner.next()["step"]["id"]!="name_questions.06":
                complete_step_fixture(self,planner,planner.next()["step"])
            self.assertTrue(planner.observe("name_questions.06",transcript="And you?",
                                            confirmed=True,queue_reply=True))
            before=public_dashboard(db,ROOT)
            self.assertEqual(before["current"]["lesson"]["id"],"name_questions")
            self.assertEqual(before["current"]["lesson"]["status"],"current")
            self.assertEqual(before["current"]["lesson"]["completed_steps"],before["current"]["lesson"]["steps"])
            with self.assertRaises(ValueError):
                completed_replay_lesson(session,"A0","a0.phase.02","name_questions")
            self.assertTrue(planner.acknowledge_reply("name_questions.06"))
            after=public_dashboard(db,ROOT)
            self.assertNotEqual(after["current"]["lesson"]["id"],"name_questions")
            self.assertEqual(after["totals"]["completed_lessons"],before["totals"]["completed_lessons"]+1)
            self.assertEqual(after["totals"]["completed_steps"],before["totals"]["completed_steps"])

    def test_learning_progress_distinguishes_assistance_and_verified_recall(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            create_legacy_profile(db)
            public_dashboard(db,ROOT)
            session=CourseSession(db,ROOT,allow_draft=True)
            p=session.guided_planner(DEFAULT_PROFILE)
            for sid,answer in (("greetings.01","Hello"),("greetings.02","Hi")):
                self.assertTrue(p.observe(sid,transcript=answer,confirmed=True))
            self.assertTrue(p.adaptation.note("greetings.03","help_requested",confirmed=True))
            self.assertTrue(p.observe("greetings.03",transcript="Hi",confirmed=True,
                                      assisted=True,transcript_reviewed=True))
            get_modes=lambda: {m["id"]:m for m in public_dashboard(db,ROOT)["learning"]["modes"]}
            speech=get_modes()["spoken_production"]
            self.assertGreater(speech["needs_review"],0)
            self.assertEqual(speech["verified"],0)
            for sid,answer in (("greetings.04","Bye"),("greetings.05","Bye"),("greetings.06","Hi")):
                self.assertTrue(p.observe(sid,transcript=answer,confirmed=True,
                                          transcript_reviewed=True))
            speech=get_modes()["spoken_production"]
            self.assertGreater(speech["verified"],0)
            self.assertEqual(speech["needs_review"],0)
            self.assertTrue(all(m["verified"]==0 for key,m in get_modes().items() if key!="spoken_production"))
            other=change_profile(db,ROOT,"create",name="Другой")["learning"]
            self.assertEqual(other["introduced_skills"],0)
            self.assertTrue(all(m["verified"]==m["needs_review"]==0 for m in other["modes"]))

    def test_one_worker_per_database(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            with session_lock(db):
                with self.assertRaises(RuntimeError):
                    with session_lock(db):self.fail("Concurrent session admitted")
            with session_lock(db):pass
    def test_profile_create_switch_rename_logout_and_delete(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            create_legacy_profile(db)
            a=public_dashboard(db,ROOT)
            self.assertEqual(a["profile"],DEFAULT_PROFILE)
            session=CourseSession(db,ROOT,allow_draft=True)
            p=session.guided_planner(DEFAULT_PROFILE)
            self.assertTrue(p.observe("greetings.01",transcript="hello",confirmed=True))
            b=change_profile(db,ROOT,"create",name="Другой")
            pid=b["profile"]
            self.assertNotEqual(pid,DEFAULT_PROFILE)
            self.assertEqual(b["totals"]["completed_steps"],0)
            b=change_profile(db,ROOT,"rename",profile_id=pid,name="Второй")
            self.assertEqual(next(p["name"] for p in b["profiles"] if p["id"]==pid),"Второй")
            b=change_profile(db,ROOT,"logout")
            self.assertIsNone(b["profile"])
            self.assertEqual(b["totals"]["completed_steps"],0)
            self.assertEqual(len(b["profiles"]),2)
            b=change_profile(db,ROOT,"select",profile_id=DEFAULT_PROFILE)
            self.assertEqual(b["totals"]["completed_steps"],1)
            b=change_profile(db,ROOT,"delete",profile_id=pid)
            self.assertEqual(len(b["profiles"]),1)
            self.assertEqual(b["totals"]["completed_steps"],1)
            b=change_profile(db,ROOT,"delete",profile_id=DEFAULT_PROFILE)
            self.assertEqual(b["profiles"],[])
            self.assertIsNone(b["profile"])
            self.assertEqual(session.guided_planner(DEFAULT_PROFILE).completed(),set())

    def test_select_a1_does_not_award_level_or_erase_a0(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            create_legacy_profile(db)
            a=public_dashboard(db,ROOT)
            self.assertEqual(a["available_levels"],["A0","A1","A2","B1","B2","C1"])
            self.assertEqual(a["level"],"A0")
            session=CourseSession(db,ROOT,allow_draft=True)
            a0=session.guided_planner(DEFAULT_PROFILE)
            self.assertTrue(a0.observe("greetings.01",transcript="hello",confirmed=True))
            before=public_dashboard(db,ROOT)
            self.assertTrue(before["vocabulary"])
            b=public_dashboard(db,ROOT,level="A1")
            self.assertEqual(b["level"],"A1")
            self.assertEqual(b["phase"],"a1.phase.01")
            self.assertEqual(b["totals"]["lessons"],66)
            self.assertEqual(b["totals"]["steps"],259)
            self.assertEqual(b["totals"]["completed_steps"],0)
            self.assertEqual(b["current"]["lesson"]["id"],"a1_routine")
            self.assertEqual(b["current"]["topics"],[])
            self.assertEqual(b["diagnostic_pairs"],66)
            self.assertEqual(b["mastery_status"],"not_validated")
            self.assertEqual(b["vocabulary"],before["vocabulary"])
            self.assertEqual(public_dashboard(db,ROOT)["totals"]["completed_steps"],1)

    def test_level_selection_and_profile_actions_are_independent(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            create_legacy_profile(db)
            a=public_dashboard(db,ROOT)
            with self.assertRaises(ValueError):
                public_dashboard(db,ROOT,level="C2")
            with self.assertRaises(ValueError):
                change_profile(db,ROOT,"create",name="Invalid",level="C2")
            self.assertEqual(public_dashboard(db,ROOT)["profiles"],a["profiles"])
            b=change_profile(db,ROOT,"create",name="A1 learner",level="A1")
            self.assertEqual(b["level"],"A1")
            self.assertNotEqual(b["profile"],DEFAULT_PROFILE)
            self.assertEqual(b["current"]["lesson"]["id"],"a1_routine")
            c=change_profile(db,ROOT,"logout",level="A1")
            self.assertIsNone(c["profile"])
            self.assertEqual(c["level"],"A1")
            self.assertEqual(c["current"],{})
            self.assertEqual(c["vocabulary"],[])
            self.assertTrue(all(l["status"]=="locked" for p in c["phases"] for l in p["lessons"]))
            d1=change_profile(db,ROOT,"select",profile_id=DEFAULT_PROFILE,level="A1")
            self.assertEqual(d1["profile"],DEFAULT_PROFILE)
            self.assertEqual(d1["phase"],"a0.phase.01")
            self.assertEqual(public_dashboard(db,ROOT)["level"],"A0")
            b2=change_profile(db,ROOT,"select",profile_id=b["profile"])
            self.assertEqual(b2["level"],"A1")
            c2=change_profile(db,ROOT,"set_level",profile_id=b["profile"],level="A2")
            self.assertEqual(c2["phase"],"a2.phase.01")
            self.assertEqual(public_dashboard(db,ROOT)["level"],"A2")
            self.assertEqual(public_dashboard(db,ROOT,level="C1")["level"],"C1")
            self.assertEqual(public_dashboard(db,ROOT)["level"],"A2")
            with self.assertRaises(ValueError):
                change_profile(db,ROOT,"set_level",profile_id=DEFAULT_PROFILE,level="B2")
            with self.assertRaises(ValueError):
                change_profile(db,ROOT,"set_level",profile_id=b["profile"],level="C2")
            self.assertEqual(public_dashboard(db,ROOT)["level"],"A2")
            self.assertEqual(change_profile(db,ROOT,"select",profile_id=DEFAULT_PROFILE)["level"],"A0")

    def test_suspended_check_blocks_training_but_not_profile_recovery(self):
        from ui_vocabulary import action as vocab
        from ui_contextual_recall import action as context
        from ui_catalog import skip_pending_a0_check
        from course.ui_pronunciation import action as pronunciation
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            create_legacy_profile(db)
            session=CourseSession(db,ROOT,allow_draft=True,capabilities=("written_response",))
            oid=session.practice.course.trajectory["A0"][0]["outcomes"][0]
            attempt=session.diagnostics.present(DEFAULT_PROFILE,oid,"initial")
            dash=public_dashboard(db,ROOT)
            token=dash["pending_a0_check_token"]
            self.assertTrue(dash["pending_a0_check"])
            self.assertNotEqual(token,attempt["attempt_id"])
            self.assertNotIn(attempt["task"]["id"],str(dash["a0_assessment"]))
            for kind in ("next","reveal","rate","skip"):
                with self.assertRaisesRegex(ValueError,"независимой проверке"):
                    vocab(db,ROOT,kind,expected=DEFAULT_PROFILE,token="fixture",rating="good")
            for kind in ("next","answer","skip"):
                fields={} if kind=="next" else {"token":"manual/fixture"}
                if kind=="answer":fields["answer"]="hello"
                with self.assertRaisesRegex(ValueError,"независимой проверке"):
                    context(db,ROOT,kind,expected=DEFAULT_PROFILE,**fields)
            with self.assertRaisesRegex(ValueError,"независимой проверке"):
                pronunciation(db,ROOT,"start",expected=DEFAULT_PROFILE,unit_id="fixture")
            with self.assertRaisesRegex(ValueError,"независимой проверке"):
                change_profile(db,ROOT,"set_level",profile_id=DEFAULT_PROFILE,level="A1")
            # Reproduce an older profile which had switched away before
            # this guard existed. It must still be able to return to A0.
            with sqlite3.connect(db) as con:
                con.execute("UPDATE ui_profiles SET study_level='A1' WHERE id=?",(DEFAULT_PROFILE,))
            old=public_dashboard(db,ROOT)
            self.assertEqual(old["level"],"A1")
            self.assertTrue(old["pending_a0_check"])
            self.assertEqual(old["pending_a0_check_token"],token)
            self.assertTrue(change_profile(db,ROOT,"set_level",profile_id=DEFAULT_PROFILE,level="A0")["pending_a0_check"])
            other=change_profile(db,ROOT,"create",name="Other",level="A1")
            self.assertFalse(other["pending_a0_check"])
            with self.assertRaises(ValueError):
                skip_pending_a0_check(db,ROOT,expected=DEFAULT_PROFILE,token=token)
            with self.assertRaises(ValueError):
                skip_pending_a0_check(db,ROOT,expected=other["profile"],token=token)
            change_profile(db,ROOT,"select",profile_id=DEFAULT_PROFILE)
            self.assertEqual(skip_pending_a0_check(db,ROOT,expected=DEFAULT_PROFILE,token=token),{"ok":True})
            closed=public_dashboard(db,ROOT)
            self.assertFalse(closed["pending_a0_check"])
            self.assertIsNone(closed["pending_a0_check_token"])
            self.assertEqual(closed["a0_assessment"]["totals"]["initial_candidates"],0)
            self.assertEqual(closed["a0_assessment"]["totals"]["language_gaps"],0)
            self.assertEqual(change_profile(db,ROOT,"set_level",profile_id=DEFAULT_PROFILE,level="A1")["level"],"A1")

    def test_existing_profile_schema_migrates_without_reset(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            with sqlite3.connect(db) as conn:
                conn.executescript("""CREATE TABLE ui_profiles(id TEXT PRIMARY KEY,name TEXT NOT NULL,language TEXT NOT NULL CHECK(language='en'));
                    CREATE TABLE ui_profile_state(singleton INTEGER PRIMARY KEY CHECK(singleton=1),active TEXT REFERENCES ui_profiles(id));
                    INSERT INTO ui_profiles VALUES ('legacy','Legacy learner','en');
                    INSERT INTO ui_profile_state VALUES (1,'legacy');""")
            session=CourseSession(db,ROOT,allow_draft=True)
            self.assertTrue(session.guided_planner("legacy").observe("greetings.01",transcript="hello",confirmed=True))
            a=public_dashboard(db,ROOT)
            self.assertEqual(a["profile"],"legacy")
            self.assertEqual(a["profiles"][0]["study_level"],"A0")
            self.assertEqual(a["totals"]["completed_steps"],1)
            change_profile(db,ROOT,"set_level",profile_id="legacy",level="A1")
            self.assertEqual(public_dashboard(db,ROOT)["level"],"A1")
            self.assertEqual(public_dashboard(db,ROOT,level="A0")["totals"]["completed_steps"],1)

    def test_select_c1_draft_does_not_award_or_complete_other_levels(self):
        with tempfile.TemporaryDirectory() as d:
            db=Path(d)/"p.sqlite"
            create_legacy_profile(db)
            before=public_dashboard(db,ROOT)
            c=public_dashboard(db,ROOT,level="C1")
            self.assertEqual(c["phase"],"c1.phase.01")
            self.assertEqual(c["totals"]["lessons"],65)
            self.assertEqual(c["totals"]["steps"],197)
            self.assertEqual(c["totals"]["completed_steps"],0)
            self.assertEqual(c["mastery_status"],"not_validated")
            self.assertEqual(c["current"]["lesson"]["id"],"c1_precision_fairness")
            self.assertEqual(c["current"]["topics"],[])
            self.assertEqual(c["vocabulary"],before["vocabulary"])
            self.assertEqual(public_dashboard(db,ROOT)["totals"],before["totals"])
