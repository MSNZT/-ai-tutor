"""Harness tests only: no DeepSeek, no macOS voices, no real learner profile."""
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from voice_beta_journal import Journal,MARKER,read_rows,run_directory,sync_bytes,sync_json,wav_bytes
from voice_beta_audio import CONDITIONS,transform,samples,metrics,decode,quantize
from voice_beta_student import Student,load_custom,ACOUSTIC
from voice_beta_tester import Run,StopRun,read_report,normalized,word_distance
import numpy as np

class VoiceBetaTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        sync_bytes(self.root/MARKER,b"synthetic-only\n")
        sync_json(self.root/"manifest.json",{"mode":"pcm","scenario":"stress"})

    def test_journal_recovers_after_torn_last_line_and_redacts(self):
        log=self.root/"actions.jsonl"
        j=Journal(log,"synthetic-api-secret")
        j.write("one",nested={"value":"synthetic-api-secret"})
        j.write("two",text="Hello")
        with log.open("ab") as out:out.write(b'{"kind":"partial"')
        rows=read_rows(log)
        self.assertEqual([r["kind"] for r in rows],["one","two"])
        self.assertNotIn("synthetic-api-secret",log.read_text())
        self.assertEqual(rows[0]["nested"]["value"],"[REDACTED]")
        self.assertEqual(run_directory(self.root),self.root.resolve())

    def test_run_dir_rejects_unmarked_or_symlink_database(self):
        other=self.root/"other"
        other.mkdir()
        with self.assertRaises(ValueError):run_directory(other)
        original=self.root/"not-a-real-db"
        original.write_bytes(b"fixture")
        (self.root/"learner.sqlite").symlink_to(original)
        with self.assertRaises(ValueError):run_directory(self.root)
        self.assertEqual(original.read_bytes(),b"fixture")

    def test_acoustic_conditions_reproducible_and_wave_valid(self):
        x=quantize(np.sin(np.arange(16000)*2*np.pi*220/16000)*.3)
        output={}
        for condition in CONDITIONS:
            with self.subTest(condition=condition):
                raw=transform(x,condition,42)
                self.assertEqual(raw,transform(x,condition,42))
                self.assertGreater(len(raw),0)
                self.assertLessEqual(metrics(raw)["peak"],1)
                path=self.root/(condition+".wav")
                sync_bytes(path,wav_bytes(raw))
                self.assertEqual(decode(path),raw)
                output[condition]=raw
        self.assertEqual(metrics(output["silence"])["peak"],0.)
        self.assertLess(metrics(output["quiet"])["rms"],metrics(output["clean"])["rms"]/10)
        self.assertGreater(len(output["pause"]),len(output["clean"]))
        self.assertNotEqual(output["noise10"],transform(x,"noise10",43))

    def test_student_errors_and_clean_recovery(self):
        steps={"name.04":{"id":"name.04","kind":"personal","accept":["i'm"]}}
        s=Student(steps,"stress")
        s.task_event({"id":"task.guided.name.04"})
        self.assertEqual(s.spoken()["expected"],"reject")
        self.assertEqual(s.spoken()["text"],"My name is Victoria Anne.")
        self.assertEqual(s.spoken()["text"],"i'm Alex")
        self.assertEqual(s.spoken()["label"],"clean_recovery")

    def test_acoustic_sequence_covers_silence_and_all_conditions(self):
        steps={f"step.{i}":{"kind":"model","accept":["hello"]} for i in range(len(ACOUSTIC))}
        s=Student(steps,"acoustic")
        seen=[]
        for sid in steps:
            s.task_event({"id":"task.guided."+sid})
            probe=s.spoken()
            seen.append(probe["condition"])
            if probe["condition"] in ("silence","noise_only"):
                self.assertEqual(probe["text"],"")
                self.assertEqual(probe["expected"],"no_advance")
        self.assertEqual(tuple(seen),ACOUSTIC)

    def test_dialogue_custom_probes_do_not_replace_other_turns(self):
        sid="clarify_location.01"
        step={"kind":"conversation","cues":["Where are you?","Are you here?"],"max_turns":2}
        custom=self.root/"custom.json"
        sync_json(custom,{sid:[{"text":"No, I'm not here.","dialogue_turn":2,"expected":"reject"}]})
        s=Student({sid:step},"clean",load_custom(custom,{sid:step}))
        s.task_event({"id":"task.guided."+sid})
        s.tutor_event("Where are you?")
        self.assertEqual(s.spoken()["text"],"I don't understand.")
        s.tutor_event("Are you here?")
        self.assertEqual(s.spoken()["text"],"No, I'm not here.")
        self.assertEqual(s.spoken()["text"],"Yes, I am.")

    def test_stop_file_interrupts_helper_without_requiring_mac(self):
        r=Run(SimpleNamespace(max_minutes=1),self.root,None)
        timer=threading.Timer(.25,lambda:(self.root/"STOP").touch())
        timer.start()
        self.addCleanup(timer.join)
        start=time.monotonic()
        with self.assertRaises(StopRun):
            r.utility([sys.executable,"-c","import time;time.sleep(30)"],timeout=35)
        self.assertLess(time.monotonic()-start,10)
        self.assertEqual(r.stop_reason,"stop_file")

    def test_partial_summary_distinguishes_prepared_and_delivered(self):
        a=Journal(self.root/"actions.jsonl")
        p=Journal(self.root/"protocol.jsonl")
        p.write("protocol",session=1,event_data={"event":"guided_progress","completed":0})
        p.write("protocol",session=1,event_data={"event":"task","id":"task.guided.name.04"})
        a.write("probe",session=1,turn=1,task="name.04",condition="clean",text="I'm tired.",expected="reject")
        a.write("audio_delivered",session=1,turn=1)
        p.write("protocol",session=1,event_data={"event":"beta_step","status":"completed","task_id":"task.guided.name.04"})
        a.write("probe",session=1,turn=2,task="name.05",condition="quiet",text="Hello",expected="accept")
        result=read_report(self.root)
        self.assertEqual(result["status"],"partial_or_running")
        self.assertEqual(result["probes_prepared"],2)
        self.assertEqual(result["probes_delivered"],1)
        self.assertEqual(result["prepared_but_not_delivered"],1)
        self.assertEqual(result["delivered_without_asr_event"],1)
        self.assertEqual(len(result["review_candidates"]),1)

    def test_optional_lexical_echo_uses_visible_example(self):
        s=Student({},"acceptance")
        s.task_event({"id":"task.lexical.sample","options":["Послушать пример","Пропустить"]})
        self.assertEqual(s.board({"kind":"answer","actions":["answer","skip"]}),("answer","Послушать пример"))
        s.task_event({"id":"task.lexical.sample","options":["Повторить за репетитором","Понятно, продолжим"]})
        self.assertEqual(s.board({"kind":"answer","actions":["answer","skip"]}),("answer","Повторить за репетитором"))
        s.task_event({"id":"task.lexical.sample","oral":True,"stimulus":"Hello, Sam."})
        self.assertEqual(s.spoken()["text"],"Hello, Sam.")
        self.assertEqual(s.board({"kind":"answer","actions":["answer","skip"]}),("answer","Понятно, продолжим"))

    def test_route_coverage_requires_final_summary_and_every_step(self):
        sync_json(self.root/"manifest.json",{"mode":"pcm","scenario":"acceptance",
                                            "expected_guided_steps":["a.1","a.2"]})
        p=Journal(self.root/"protocol.jsonl")
        p.write("protocol",session=1,event_data={"event":"beta_step","status":"completed","task_id":"task.guided.a.1"})
        p.write("protocol",session=1,event_data={"event":"summary","reason":"guided_route_complete","next_phase_title":"Next"})
        self.assertFalse(read_report(self.root)["route_coverage"]["route_accounted"])
        p.write("protocol",session=2,event_data={"event":"beta_step","status":"skipped","task_id":"task.guided.a.2"})
        p.write("protocol",session=2,event_data={"event":"summary","reason":"guided_route_complete","next_phase_title":None})
        coverage=read_report(self.root)["route_coverage"]
        self.assertTrue(coverage["route_accounted"])
        self.assertEqual(coverage["completed"],1)
        self.assertEqual(coverage["adaptively_skipped"],1)

    def test_bounded_recovery_never_acknowledges_unspoken_model(self):
        s=Student({},"acceptance")
        event={"kind":"guided_recovery","actions":["retry","accept_model","stop"]}
        self.assertEqual([s.board(event)[0] for _ in range(3)],["retry","retry","stop"])

    def test_short_model_phrase_includes_contrast_pairs(self):
        from course.short_transcript import short_model_phrase
        for phrase in ("Come.","Ship, sheep.","Shit she","West, vest.","I am Sam."):
            self.assertTrue(short_model_phrase(phrase),phrase)
        for phrase in ("Can you help?","Что это?","I cannot remember this word",""):
            self.assertFalse(short_model_phrase(phrase),phrase)

    def test_resume_budget_debits_reserved_unknown_usage(self):
        from voice_beta_tester import provider_accounting
        from decimal import Decimal
        log=Journal(self.root/"provider-050.jsonl")
        log.write("request",call=1)
        log.write("usage",call=1,attempts={"local":0,"deepseek":2},
                  usage={"unknown_requests":1,"estimated_peak_usd":.000311736,
                         "unknown_reserve_usd":.0028314})
        result=provider_accounting(self.root)
        self.assertTrue(result["cost_incomplete_or_unknown"])
        self.assertTrue(result["budget_accounting_complete"])
        self.assertEqual(result["recorded_provider_attempts"],2)
        self.assertEqual(Decimal(result["budget_accounted_usd"]),Decimal("0.003143136"))
        log.write("request",call=2)
        self.assertFalse(provider_accounting(self.root)["budget_accounting_complete"])
        log.write("usage",call=2,attempts={"local":0,"deepseek":3},
                  usage={"unknown_requests":1,"estimated_peak_usd":.001})
        self.assertFalse(provider_accounting(self.root)["budget_accounting_complete"])

    def test_spoken_dialect_spelling_not_homophone_or_written_credit(self):
        from course.lesson_planner import LessonPlan,spoken_normalize,written_normalize
        plan=SimpleNamespace(response_aliases={})
        step={"kind":"model","id":"colour","accept":["what colour is it"]}
        self.assertEqual(LessonPlan.matched_answer(plan,step,"What color is it?"),step["accept"][0])
        self.assertNotEqual(spoken_normalize("eat"),spoken_normalize("8"))
        self.assertNotEqual(spoken_normalize("write"),spoken_normalize("right"))
        self.assertNotEqual(written_normalize("colour"),written_normalize("color"))

    def test_acoustic_comparison_preserves_negative_controls(self):
        from check_a0_voice_gaps import comparison_voices,matrix_summary
        listing="Samantha en_US # hello\nDaniel en_GB # hello\nAlex en_US # hello\nMilena ru_RU # hello"
        self.assertEqual(comparison_voices(listing,"Samantha"),["Samantha","Daniel","Alex"])
        common={"voice":"Samantha","task":"word_sound.03","render_style":"bare","asr_matches_target":False}
        summary=matrix_summary([{**common,"positive":True,"phone_status":"match"},
                                {**common,"positive":False,"phone_status":"match"}])[0]
        self.assertEqual(summary["phone_positive"],1)
        self.assertEqual(summary["phone_false_match"],1)
        self.assertEqual(summary["negative"],1)

    def test_compact_export_keeps_gap_audio_and_original_logs(self):
        from voice_beta_export import export_diagnostic
        from zipfile import ZipFile
        (self.root/"audio").mkdir()
        sync_json(self.root/"summary.json",{"route_coverage":{"diagnostic_model_unverified":["x"]}})
        journal=Journal(self.root/"actions.jsonl")
        journal.write("probe",session=1,turn=1,task="x")
        journal.write("student_audio",session=1,turn=1,file="student-001-00001.wav")
        (self.root/"audio"/"student-001-00001.wav").write_bytes(b"fixture")
        (self.root/"learner.sqlite").write_bytes(b"private-db")
        dest=self.root/"compact.zip"
        export_diagnostic(self.root,dest)
        with ZipFile(dest) as z:
            self.assertIn("audio/student-001-00001.wav",z.namelist())
            self.assertIn("actions.jsonl",z.namelist())
            self.assertNotIn("learner.sqlite",z.namelist())
        self.assertEqual((self.root/"learner.sqlite").read_bytes(),b"private-db")

    def test_capture_signal_diagnostics_do_not_retain_audio_or_grade(self):
        from types import SimpleNamespace
        from course.beta_report import BetaReport
        import struct
        course=SimpleNamespace(package=SimpleNamespace(root=self.root/"course"),
                               trajectory={"A0":{}},version="fixture",manifest_hash="fixture")
        path=self.root/"signal.jsonl"
        report=BetaReport(path,course,"A0",None,db=self.root/"learner.sqlite")
        try:
            report.record_capture_signal(None)
            report.record_capture_signal(struct.pack("<h",0)*1600+struct.pack("<h",16384)*1600)
        finally:
            report.close()
        missing,signal=[json.loads(line) for line in path.read_text().splitlines()][1:]
        self.assertFalse(missing["received"])
        self.assertTrue(signal["received"])
        self.assertEqual(signal["samples"],3200)
        self.assertEqual(signal["duration_ms"],200)
        self.assertEqual(signal["head_rms"],0)
        self.assertEqual(signal["tail_rms"],.5)
        self.assertEqual(signal["peak"],.5)
        self.assertFalse(signal["flat"])
        self.assertEqual(signal["clipped_samples"],0)
        self.assertEqual(set(signal),{"type","elapsed_ms","received","samples","duration_ms",
                         "rms","head_rms","tail_rms","rms_p85","peak","clipped_samples","flat"})

    def test_short_model_asr_uses_real_report_contract(self):
        from types import SimpleNamespace
        from course.beta_report import BetaReport
        from course.desktop_lesson import DesktopLesson
        course=SimpleNamespace(package=SimpleNamespace(root=self.root/"course"),
                               trajectory={"A0":{}},version="fixture",manifest_hash="fixture")
        path=self.root/"short-model.jsonl"
        report=BetaReport(path,course,"A0",None,db=self.root/"learner.sqlite")
        try:
            host=SimpleNamespace(report=report,current_task="task.guided.word_sound.03")
            for misses in (1,2,3):
                DesktopLesson.event(host,"short_model_asr","ungraded",repeated=misses>1)
        finally:
            report.close()
        events=[json.loads(line) for line in path.read_text().splitlines()][1:]
        self.assertEqual(len(events),3)
        self.assertTrue(all(e["stage"]=="short_model_asr" and e["status"]=="ungraded" for e in events))
        self.assertEqual([e["repeated"] for e in events],[False,True,True])

    def test_diagnostic_model_ack_requires_delivered_model(self):
        step={"kind":"model","cue":"Come.","accept":["come"]}
        student=Student({"x":step},"acceptance",diagnostic_continue=True)
        student.task_event({"id":"task.guided.x"})
        student.spoken()
        request={"kind":"guided_recovery","actions":["retry","accept_model","stop"]}
        student.tutor_event("Come.")
        self.assertEqual(student.board(request)[0],"retry")
        student.playback_ack()
        self.assertEqual(student.board(request)[0],"accept_model")
        student.reset_session()
        student.task_event({"id":"task.guided.x"})
        self.assertNotEqual(student.board(request)[0],"accept_model")

    def test_diagnostic_model_is_not_strict_route_pass(self):
        sync_json(self.root/"manifest.json",{"mode":"pcm","scenario":"stress","expected_guided_steps":["x"]})
        p=Journal(self.root/"protocol.jsonl")
        p.write("protocol",session=1,event_data={"event":"beta_step","status":"completed","task_id":"task.guided.x"})
        p.write("protocol",session=1,event_data={"event":"summary","reason":"guided_route_complete","next_phase_title":None})
        Journal(self.root/"actions.jsonl").write("diagnostic_model_unverified",session=1,task="x")
        c=read_report(self.root)["route_coverage"]
        self.assertTrue(c["route_accounted"])
        self.assertFalse(c["strict_route_passed"])
        self.assertEqual(c["diagnostic_model_unverified"],["x"])

    def test_confirmation_does_not_normalize_away_actual_word_errors(self):
        self.assertEqual(normalized("I don’t understand."),"i don't understand")
        self.assertEqual(word_distance("I'm twenty","I'm eighteen"),(1,2))
        self.assertEqual(word_distance("Hello",""),(1,1))

    def test_resume_archive_matches_exact_local_journal(self):
        import zipfile
        from voice_beta_resume import locate_resume_archive
        source=self.root/"original"
        source.mkdir()
        (source/MARKER).write_text("synthetic-only")
        (source/"learner.sqlite").write_bytes(b"fixture")
        (source/"manifest.json").write_text('{"commit":"fixture"}')
        (source/"actions.jsonl").write_text('{"kind":"run_end"}\n')
        archive=self.root/"export.zip"
        with zipfile.ZipFile(archive,"w") as z:
            for name in ("manifest.json","actions.jsonl"):
                z.write(source/name,name)
        self.assertEqual(locate_resume_archive(archive,self.root),source.resolve())
        (source/"actions.jsonl").write_text('{"kind":"changed"}\n')
        with self.assertRaises(ValueError):
            locate_resume_archive(archive,self.root)

    def test_numeric_metric_is_separate_from_raw_confirmation(self):
        from voice_beta_tester import numeric_exact
        self.assertTrue(numeric_exact("I'm eighteen","I'm 18"))
        self.assertFalse(numeric_exact("I'm eighteen","I'm 80"))
        self.assertNotEqual(normalized("I'm eighteen"),normalized("I'm 18"))
        self.assertTrue(numeric_exact("June ninth","June 9th"))
        self.assertFalse(numeric_exact("June ninth","June 8th"))
        self.assertFalse(numeric_exact("June ninth","June 9"))
        self.assertFalse(numeric_exact("June ninth","June 9st"))

    def test_spoken_ordinals_keep_dates_values_and_writing_distinct(self):
        from course.lesson_planner import LessonPlan,spoken_normalize,written_normalize
        words=("first second third fourth fifth sixth seventh eighth ninth tenth "
               "eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth "
               "eighteenth nineteenth twentieth twenty-first twenty-second twenty-third "
               "twenty-fourth twenty-fifth twenty-sixth twenty-seventh twenty-eighth "
               "twenty-ninth thirtieth thirty-first").split()
        suffixes=("st nd rd th th th th th th th th th th th th th th th th th "
                  "st nd rd th th th th th th th st").split()
        for n,(word,suffix) in enumerate(zip(words,suffixes),1):
            with self.subTest(day=n):
                self.assertEqual(spoken_normalize(f"June {n}{suffix}"),"june "+word.replace("-"," "))
        for numeral,word in (("40th","fortieth"),("50th","fiftieth"),("60th","sixtieth"),
                             ("70th","seventieth"),("80th","eightieth"),("90th","ninetieth"),
                             ("99th","ninety ninth"),("100th","one hundredth")):
            self.assertEqual(spoken_normalize(numeral),word)
        for malformed in ("0th","11st","12nd","13rd","21th","101st","09th"):
            self.assertEqual(spoken_normalize(malformed),malformed)
        plan=SimpleNamespace(response_aliases={})
        for step_id,expected,spoken in (("bridge_dates.01","may sixth","May 6th"),
                                        ("bridge_dates.02","june second","June 2nd"),
                                        ("bridge_dates.03","june ninth","June 9th")):
            step={"id":step_id,"kind":"model","accept":[expected]}
            self.assertEqual(LessonPlan.matched_answer(plan,step,spoken),expected)
            self.assertIsNone(LessonPlan.matched_answer(plan,step,"June 8th"))
        self.assertEqual(written_normalize("June 9th"),"June 9th")
        written={"id":"written","kind":"dictation","accept":["June ninth"]}
        self.assertIsNone(LessonPlan.matched_answer(plan,written,"June 9th"))

    def test_spelling_recovery_never_inserts_missing_letter(self):
        from dataclasses import dataclass
        from course.short_transcript import spelling_candidate,spelling_task
        @dataclass
        class Transcript:
            text:str
            language:str="en"
            auto_acceptable:bool=True
            diagnostics:dict|None=None
        class Recognizer:
            language=None
            def __init__(self,words):self.words=iter(words)
            def transcribe(self,audio):return Transcript(next(self.words))
        tone=np.ones(3200,dtype=np.float32)*.3
        gap=np.zeros(8000,dtype=np.float32)
        audio=np.concatenate((tone,gap,tone,gap,tone))
        original=Transcript("SM")
        measure=lambda stage,op:op()
        self.assertTrue(spelling_task({"kind":"model","accept":["s a m"]}))
        self.assertFalse(spelling_task({"kind":"model","accept":["i am"]}))
        rec=Recognizer(["ess","ay","em"])
        result=spelling_candidate(rec,audio,original,measure)
        self.assertEqual(result.text,"s a m")
        self.assertFalse(result.auto_acceptable)
        self.assertIsNone(rec.language)
        result=spelling_candidate(Recognizer(["ess","bee","em"]),audio,original,measure)
        self.assertEqual(result.text,"s b m")
        # A same-length but wrong full transcript must still be decoded.
        result=spelling_candidate(Recognizer(["ess","ay","em"]),audio,Transcript("S I M"),measure)
        self.assertEqual(result.text,"s a m")
        result=spelling_candidate(Recognizer(["ess","eye","em"]),audio,Transcript("S A M"),measure)
        self.assertEqual(result.text,"s i m")
        self.assertIs(spelling_candidate(Recognizer(["ess","unknown","em"]),audio,original,measure),original)

if __name__=="__main__":
    unittest.main()
