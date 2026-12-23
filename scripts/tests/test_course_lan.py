"""Model-free HTTP transport contracts and remote playback tests."""
import io
import json
from pathlib import Path
import tempfile
import threading
import subprocess
import unittest
from unittest.mock import patch
from urllib.request import Request,urlopen
from urllib.error import HTTPError
import wave
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
from course_lan import Server,Worker
from course_remote_audio import RemoteAudio

class FakeProcess:
    def __init__(self):self.stdin=io.StringIO()

class ReviewedAudioRootTests(unittest.TestCase):
    def test_explicit_audio_root_does_not_fall_back_to_legacy(self):
        from course_lan import reviewed_a0_audio
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            legacy=root/"data/course-beta-audio45"
            legacy.mkdir(parents=True)
            (legacy/"reviewed.json").write_text("{}",encoding="utf-8")
            chosen=root/"data/course-audio-draft52-qwen"
            with patch("course_lan.ROOT",root),patch.dict("os.environ",{"AI_TUTOR_A0_AUDIO_ROOT":str(chosen)},clear=False):
                with patch("course.reviewed_audio.ReviewedAudio") as adapter:
                    self.assertEqual(reviewed_a0_audio(),(None,None))
                    adapter.assert_not_called()
                    chosen.mkdir(parents=True)
                    (chosen/"reviewed.json").write_text("{}",encoding="utf-8")
                    adapter.side_effect=ValueError("Invalid reviewed index")
                    self.assertEqual(reviewed_a0_audio(),(None,None))
                    adapter.assert_called_once()
                    self.assertEqual(adapter.call_args.args[1],chosen.resolve())
                    adapter.side_effect=None
                    self.assertEqual(reviewed_a0_audio(),(chosen.resolve(),adapter.return_value))

class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dist=Path(self.temp.name)/"dist"
        self.dist.mkdir()
        (self.dist/"index.html").write_text("<html>AI Tutor — Svelte</html>",encoding="utf-8")
        (self.dist/"assets").mkdir()
        (self.dist/"assets/main-123.js").write_text("export const ready=true;")
        web_patch=patch("course_lan.WEB_DIST",self.dist)
        web_patch.start();self.addCleanup(web_patch.stop)
        self.worker=Worker(ROOT,provider="deepseek")
        self.worker.spool=self.temp
        self.worker.process=FakeProcess()
        self.worker.running=True
        self.worker.generation=1
        self.server=Server(("127.0.0.1",0),self.worker,"secret-test-token",pairing_code="012345")
        self.addCleanup(self.server.server_close)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.server.shutdown)
        self.url="http://127.0.0.1:"+str(self.server.server_address[1])

    def request(self,path,body=None,token="secret-test-token"):
        headers={"Authorization":"Bearer "+token} if token else {}
        if isinstance(body,dict):
            body=json.dumps(body).encode()
            headers["Content-Type"]="application/json"
        with urlopen(Request(self.url+path,data=body,headers=headers),timeout=4) as r:
            return r.read()

    def status(self,code,path,body=None,token="secret-test-token"):
        with self.assertRaises(HTTPError) as cm:self.request(path,body,token)
        self.assertEqual(cm.exception.code,code)
        cm.exception.close()

    def test_pairing_code_is_not_api_key(self):
        self.status(401,"/api/events?generation=1&after=0",token="012345")
        self.status(401,"/api/pair",{"code":"999999"},token=None)
        result=json.loads(self.request("/api/pair",{"code":"012345"},token=None))
        self.assertEqual(result["token"],"secret-test-token")
        self.worker.emit({"event":"phase","phase":"thinking"})
        self.assertEqual(json.loads(self.request("/api/events?generation=1&after=0",token=result["token"]))["events"][0]["phase"],"thinking")

    def test_pairing_throttles_even_correct_code_after_five_failures(self):
        for _ in range(4):self.status(401,"/api/pair",{"code":"111111"},token=None)
        self.status(429,"/api/pair",{"code":"111111"},token=None)
        self.status(429,"/api/pair",{"code":"012345"},token=None)
        self.server.pairing_locked_until=0
        self.assertEqual(json.loads(self.request("/api/pair",{"code":"012345"},token=None))["token"],"secret-test-token")

    def test_public_shell_private_events(self):
        self.assertIn(b"AI Tutor",self.request("/",token=None))
        self.status(401,"/api/events?generation=1&after=0",token=None)
        self.status(401,"/api/command",{"action":"finish"},token="wrong")
        self.worker.emit({"event":"phase","phase":"thinking"})
        data=json.loads(self.request("/api/events?generation=1&after=0"))
        self.assertEqual(data["events"][0]["phase"],"thinking")
        self.assertTrue(json.loads(self.request("/api/events?generation=2&after=0"))["reset"])

    def test_recovery_status_is_private_and_does_not_renew_old_session(self):
        self.worker.emit({"event":"request","kind":"guided_answer","id":9,"actions":["answer"]})
        before=self.worker.last_seen
        self.status(401,"/api/session",token=None)
        state=json.loads(self.request("/api/session"))
        self.assertEqual(state,{"running":True,"generation":1,"seq":1})
        self.assertEqual(self.worker.last_seen,before)
        self.assertIsNotNone(self.worker.request)
        self.status(400,"/api/command",{"action":"finish","generation":0})
        self.assertEqual(self.worker.process.stdin.getvalue(),"")
        self.request("/api/command",{"action":"finish","generation":state["generation"]})
        self.assertEqual(json.loads(self.worker.process.stdin.getvalue()),{"action":"finish"})
        self.worker.running=False
        self.assertFalse(json.loads(self.request("/api/session"))["running"])

    def test_running_worker_blocks_profile_changes_before_opening_database(self):
        from unittest.mock import patch
        with patch("course_lan.change_profile") as change:
            for body in ({"action":"logout"},{"action":"set_level","profile_id":"p","level":"A1"},
                         {"action":"delete","profile_id":"p"},{"action":"create","name":"Other"}):
                self.status(400,"/api/profile",body)
            change.assert_not_called()

    def test_context_review_private_and_blocked_during_lesson(self):
        body={"action":"next","profile_id":"p"}
        self.status(401,"/api/vocabulary/context",body,token=None)
        with patch("course.ui_contextual_recall.action",return_value={"card":None}) as action:
            self.status(400,"/api/vocabulary/context",body)
            action.assert_not_called()
            self.worker.running=False
            self.status(400,"/api/vocabulary/context",dict(body,rating="good"))
            action.assert_not_called()
            self.assertEqual(json.loads(self.request("/api/vocabulary/context",body)),{"card":None})
            self.assertEqual(action.call_args.kwargs,{"expected":"p","token":None,"answer":None})

    def test_vocabulary_and_local_skip_serialized_with_worker(self):
        vocab={"action":"next","profile_id":"p"}
        skip={"profile_id":"p","token":"opaque"}
        with patch("course.ui_vocabulary.action",return_value={"card":None}) as vocab_action, \
                patch("course.ui_catalog.skip_pending_a0_check",return_value={"ok":True}) as skip_action, \
                patch("course_lan.reviewed_a0_audio",side_effect=AssertionError("not needed")) as audio:
            self.status(401,"/api/a0/skip-pending",skip,token=None)
            self.status(400,"/api/vocabulary",vocab)
            self.status(400,"/api/a0/skip-pending",skip)
            vocab_action.assert_not_called()
            skip_action.assert_not_called()
            self.worker.running=False
            self.status(400,"/api/a0/skip-pending",dict(skip,task_id="untrusted"))
            skip_action.assert_not_called()
            self.assertEqual(json.loads(self.request("/api/vocabulary",vocab)),{"card":None})
            self.assertEqual(json.loads(self.request("/api/a0/skip-pending",skip)),{"ok":True})
            self.assertEqual(skip_action.call_args.kwargs,{"expected":"p","token":"opaque"})
            audio.assert_not_called()

    def test_only_built_svelte_client_is_public(self):
        self.assertIn(b"Svelte",self.request("/",token=None))
        self.assertIn(b"ready=true",self.request("/ui/assets/main-123.js",token=None))
        self.status(404,"/lesson-ui.js",token=None)
        self.status(404,"/ui/assets/missing.js",token=None)
        self.status(401,"/ui/src/App.svelte",token=None)

    def test_pwa_assets_public_but_api_still_private(self):
        for name,expected in (("manifest.webmanifest","application/manifest+json"),
                              ("service-worker.js","application/javascript"),("icon-192.png","image/png")):
            (self.dist/name).write_bytes(b"fixture")
            with urlopen(self.url+"/ui/"+name) as response:
                self.assertEqual(response.headers.get_content_type(),expected)
                self.assertEqual(response.headers["Cache-Control"],"no-store")
        self.status(401,"/api/dashboard",token=None)
        self.status(401,"/ui/other.json",token=None)

    def test_legacy_client_language_parameter_cannot_select_decoder(self):
        self.worker.emit({"event":"request","kind":"remote_capture","id":9,
                          "actions":["upload","discard"],"max_seconds":2})
        pcm=b"\x04\x00"*1600
        self.assertTrue(json.loads(self.request("/api/voice?id=9&generation=1&language_mode=en",pcm))["ok"])
        sent=json.loads(self.worker.process.stdin.getvalue())
        self.assertRegex(sent["text"],r"^[a-f0-9]{32}\.pcm$")
        self.assertEqual((Path(self.temp.name)/sent["text"]).read_bytes(),pcm)

    def test_typed_reply_requires_explicit_request_capability(self):
        self.worker.emit({"event":"request","kind":"remote_capture","id":9,
                          "actions":["upload","discard","question_text"],"max_seconds":2})
        self.status(400,"/api/command",{"action":"answer_text","id":9,"text":"Hi","generation":1})
        self.status(400,"/api/command",{"action":"question_text","id":9,"text":" ","generation":1})
        self.status(400,"/api/command",{"action":"question_text","id":9,"text":"a"*1001,"generation":1})

    def test_independent_transcript_confirmation_is_read_only(self):
        self.worker.emit({"event":"request","kind":"diagnostic_transcript","id":9,
                          "actions":["accept_transcript","retry","skip"],"text":"Hi, I'm Sam."})
        for action,value,generation in (("accept_transcript","I am Alex.",1),
                                        ("answer_text","I am Alex.",1),
                                        ("confirm","I am Alex.",1),
                                        ("accept_transcript","",0)):
            self.status(400,"/api/command",{"action":action,"id":9,"text":value,"generation":generation})
        self.assertEqual(self.worker.process.stdin.getvalue(),"")
        self.request("/api/command",{"action":"accept_transcript","id":9,"text":"","generation":1})
        self.assertEqual(json.loads(self.worker.process.stdin.getvalue()),
                         {"action":"accept_transcript","id":9,"text":""})
        self.status(400,"/api/command",{"action":"accept_transcript","id":9,"text":"","generation":1})

    def test_voice_requires_exact_current_request(self):
        self.worker.emit({"event":"request","kind":"remote_capture","id":9,
                          "actions":["upload","discard"],"max_seconds":2})
        self.status(400,"/api/voice?id=8&generation=1",b"\x01\x00")
        self.status(400,"/api/command",{"action":"upload","id":9,"text":"other.pcm","generation":1})
        self.status(401,"/api/voice?id=9&generation=1",b"\x01\x00",token=None)
        pcm=b"\x04\x00"*3200
        self.assertTrue(json.loads(self.request("/api/voice?id=9&generation=1",pcm))["ok"])
        sent=json.loads(self.worker.process.stdin.getvalue())
        self.assertEqual(sent["id"],9)
        self.assertEqual((Path(self.temp.name)/sent["text"]).read_bytes(),pcm)
        self.status(400,"/api/voice?id=9&generation=1",pcm)

    def test_stale_generation_cannot_mutate_current_worker(self):
        self.worker.generation=2
        self.worker.emit({"event":"request","kind":"guided_answer","id":9,"actions":["answer"]})
        before=self.worker.last_seen
        for action in ("pause","resume","finish"):
            self.status(400,"/api/command",{"action":action,"generation":1})
        self.status(400,"/api/command",{"action":"answer","id":9,"text":"stale","generation":1})
        self.status(400,"/api/command",{"action":"answer","id":9,"text":"missing generation"})
        self.status(400,"/api/command",{"action":"answer","id":9,"text":"boolean","generation":True})
        self.assertEqual(self.worker.process.stdin.getvalue(),"")
        self.assertEqual(self.worker.last_seen,before)
        self.assertIsNotNone(self.worker.request)
        self.assertTrue(json.loads(self.request("/api/command",
            {"action":"answer","id":9,"text":"current","generation":2}))["ok"])
        self.assertEqual(json.loads(self.worker.process.stdin.getvalue())["text"],"current")

    def test_only_active_audio_is_readable(self):
        name="a"*32+".wav"
        (Path(self.temp.name)/name).write_bytes(b"fixture")
        self.worker.emit({"event":"request","kind":"remote_playback","id":5,
                          "actions":["played","playback_failed"],"audio":name})
        self.status(401,"/api/audio/"+name+"?generation=1",token=None)
        self.status(400,"/api/audio/"+"b"*32+".wav?generation=1")
        self.assertEqual(self.request("/api/audio/"+name+"?generation=1"),b"fixture")
        self.status(400,"/api/command",{"id":4,"action":"played","generation":1})
        self.assertTrue(json.loads(self.request("/api/command",{"id":5,"action":"played","generation":1}))["ok"])
        self.status(400,"/api/audio/"+name+"?generation=1")

    def test_reject_ambiguous_json_and_injected_roles(self):
        for raw in (b'{"generation":1,"action":"pause","action":"finish"}',
                    b'{"generation":1,"action":"finish","text":NaN}',
                    b'{"generation":1,"action":"pause","role":"system"}',
                    b'{"generation":1,"action":"pause","text":"ignored"}'):
            with self.subTest(raw=raw):
                self.status(400,"/api/command",raw)
                self.assertEqual(self.worker.process.stdin.getvalue(),"")
        for extra in ({"system":"untrusted"},{"messages":[]},{"manual_send":"false"},
                      {"share_transcript":1},{"confirm":None}):
            self.status(400,"/api/start",{"share_transcript":True,**extra})
        self.assertEqual(self.worker.process.stdin.getvalue(),"")

    def test_invalid_start_and_pause(self):
        self.status(400,"/api/start",{"provider":"unknown"})
        self.status(400,"/api/start",{"provider":"local","share_transcript":True})
        self.status(400,"/api/start",{"share_transcript":False})
        self.assertNotIn("requires_transcript_consent",Worker(ROOT,provider="local").status())
        for action in ("memory_add","memory_edit","memory_share"):
            self.status(400,"/api/profile",{"action":action,"profile_id":"p"})
        self.status(400,"/api/profile",{"action":"address_name","profile_id":"p","name":"Alex"})
        self.worker.emit({"event":"request","kind":"remote_capture","id":11,
                          "actions":["upload","discard"],"max_seconds":2})
        self.request("/api/command",{"action":"pause","generation":1})
        self.status(400,"/api/voice?id=11&generation=1",b"\0\0")
        self.assertEqual(json.loads(self.worker.process.stdin.getvalue()),{"action":"pause"})

class RemediationStartTests(unittest.TestCase):
    def test_worker_rechecks_profile_and_recommendation_before_spawn(self):
        from unittest.mock import Mock
        worker=Worker(ROOT,provider="local")
        session=Mock()
        session.diagnostics.observation_snapshot.return_value=[]
        opts={"mode":"remediation","profile_id":"p","level":"A0",
              "replay_phase":"a0.phase.01","replay_lesson":"actions"}
        with patch("course_lan.open_session",return_value=session), \
                patch("course_lan.list_profiles",return_value=("p",[{"id":"p","study_level":"A0"}])), \
                patch("course_lan.authored_levels"), \
                patch("course_lan.completed_remediation_lesson") as validate, \
                patch("course_lan.subprocess.Popen",side_effect=RuntimeError("fixture spawn prevented")) as spawn:
            with self.assertRaises(ValueError):
                worker.start({**opts,"profile_id":"other"})
            with self.assertRaises(ValueError):
                worker.start({**opts,"level":"A1"})
            validate.assert_not_called()
            spawn.assert_not_called()
            validate.side_effect=ValueError("recommendation changed")
            with self.assertRaisesRegex(ValueError,"recommendation changed"):
                worker.start(opts)
            spawn.assert_not_called()
            validate.side_effect=None
            with self.assertRaisesRegex(RuntimeError,"fixture spawn prevented"):
                worker.start(opts)
            validate.assert_called_with(session,"p","A0","a0.phase.01","actions")
            args=spawn.call_args.args[0]
            self.assertIn("--remediation",args)
            self.assertEqual(args[args.index("--replay-phase")+1],"a0.phase.01")
            self.assertEqual(args[args.index("--replay-lesson")+1],"actions")
            self.assertNotIn("--diagnostic",args)
            self.assertFalse(worker.running)
            self.assertIsNone(worker.spool)


    def test_suspended_a0_check_blocks_all_training_even_on_other_level(self):
        from unittest.mock import Mock
        worker=Worker(ROOT,provider="local")
        session=Mock()
        session.require_mobile_a0_check_closed.side_effect=ValueError("pending check")
        with patch("course_lan.open_session",return_value=session), \
                patch("course_lan.list_profiles",return_value=("p",[{"id":"p","study_level":"A1"}])), \
                patch("course_lan.authored_levels"),patch("course_lan.subprocess.Popen") as spawn:
            for mode in ("lesson","talk","replay","remediation","pronunciation"):
                with self.subTest(mode=mode),self.assertRaisesRegex(ValueError,"pending check"):
                    worker.start({"mode":mode,"profile_id":"p","level":"A1"})
            spawn.assert_not_called()
            self.assertEqual(session.require_mobile_a0_check_closed.call_count,5)

    def test_resume_diagnostic_does_not_require_check_closed(self):
        from unittest.mock import Mock
        worker=Worker(ROOT,provider="local")
        session=Mock()
        session.validate_mobile_a0_start.return_value={"status":"resume","modality":"text"}
        session.mobile_a0_task_id.return_value="checkpoint.en.a0.grammar.01.o02.v1"
        session.require_mobile_a0_check_closed.side_effect=ValueError("pending check")
        with patch("course_lan.open_session",return_value=session), \
                patch("course_lan.reviewed_a0_audio",return_value=(None,None)), \
                patch("course_lan.list_profiles",return_value=("p",[{"id":"p","study_level":"A0"}])), \
                patch("course_lan.authored_levels"), \
                patch("course_lan.subprocess.Popen",side_effect=RuntimeError("fixture spawn prevented")) as spawn:
            with self.assertRaisesRegex(RuntimeError,"fixture spawn prevented"):
                worker.start({"mode":"diagnostic","diagnostic_modality":"text","diagnostic_resume_token":"opaque","profile_id":"p","level":"A0"})
            session.require_mobile_a0_check_closed.assert_not_called()
            args=spawn.call_args.args[0]
            self.assertIn("--diagnostic",args)
            self.assertEqual(args[args.index("--diagnostic-task-id")+1],session.mobile_a0_task_id.return_value)
            self.assertEqual(args[args.index("--diagnostic-resume-token")+1],"opaque")
            session.validate_mobile_a0_start.assert_called_once_with("p",expected_modality="text",resume_token="opaque",ready_token=None,require_ready_token=True)


    def test_fresh_diagnostic_start_revalidates_opaque_selection_before_spawn(self):
        from unittest.mock import Mock
        worker=Worker(ROOT,provider="local")
        session=Mock()
        session.validate_mobile_a0_start.side_effect=ValueError("Следующая проверка изменилась.")
        with patch("course_lan.open_session",return_value=session), \
                patch("course_lan.reviewed_a0_audio",return_value=(None,None)), \
                patch("course_lan.list_profiles",return_value=("p",[{"id":"p","study_level":"A0"}])), \
                patch("course_lan.authored_levels"),patch("course_lan.subprocess.Popen") as spawn:
            opts={"mode":"diagnostic","profile_id":"p","level":"A0","diagnostic_modality":"text"}
            for token in (None,"obsolete"):
                request=opts if token is None else {**opts,"diagnostic_ready_token":token}
                with self.assertRaisesRegex(ValueError,"Следующая проверка"):
                    worker.start(request)
                session.validate_mobile_a0_start.assert_called_with("p",expected_modality="text",
                    resume_token=None,ready_token=token,require_ready_token=True)
            spawn.assert_not_called()
            session.mobile_a0_task_id.assert_not_called()

    def test_cloud_config_without_consent_or_key_for_closed_checks(self):
        from unittest.mock import Mock
        worker=Worker(ROOT,provider="deepseek")
        session=Mock()
        session.validate_mobile_a0_start.return_value={"status":"ready","modality":"text"}
        closed="checkpoint.en.a0.grammar.01.o02.v1"
        session.mobile_a0_task_id.return_value=closed
        opts={"profile_id":"p","level":"A0","mode":"diagnostic","diagnostic_modality":"text","diagnostic_ready_token":"ready-fixture"}
        with patch("course_lan.open_session",return_value=session), \
                patch("course_lan.reviewed_a0_audio",return_value=(None,None)), \
                patch("course_lan.list_profiles",return_value=("p",[{"id":"p","study_level":"A0"}])), \
                patch("course_lan.authored_levels"), \
                patch("course_lan.read_deepseek_key",return_value=None) as key, \
                patch("course_lan.subprocess.Popen",side_effect=RuntimeError("fixture spawn prevented")) as spawn:
            for request in (opts,{**opts,"share_transcript":False},{**opts,"share_transcript":True}):
                with self.assertRaisesRegex(RuntimeError,"fixture spawn prevented"):
                    worker.start(request)
                args=spawn.call_args.args[0]
                self.assertEqual(args[args.index("--diagnostic-task-id")+1],closed)
                self.assertNotIn("--share-transcript",args)
            key.assert_not_called()
            self.assertIsNone(worker.spool)
            spawn.reset_mock()
            # Same modality but different rubric must require configured LLM.
            session.mobile_a0_task_id.return_value="delayed.en.a0.grammar.01.o01.v1"
            with self.assertRaisesRegex(ValueError,"DEEPSEEK_API_KEY"):
                worker.start(opts)
            with self.assertRaisesRegex(ValueError,"DEEPSEEK_API_KEY"):
                worker.start({"profile_id":"p","level":"A0"})
            spawn.assert_not_called()
            key.return_value="fixture-key"
            for request in ({"profile_id":"p","level":"A0"},
                            {"profile_id":"p","level":"A0","share_transcript":False},opts):
                with self.assertRaisesRegex(RuntimeError,"fixture spawn prevented"):
                    worker.start(request)
                args=spawn.call_args.args[0]
                self.assertNotIn("--share-transcript",args)
                self.assertNotIn("fixture-key",args)



class ShutdownTests(unittest.TestCase):
    def test_shutdown_delivers_finish_and_waits_for_child(self):
        worker=Worker(ROOT)
        with tempfile.TemporaryDirectory() as d:
            marker=Path(d)/"finished"
            program="import sys,json,pathlib; row=json.loads(sys.stdin.readline()); pathlib.Path(sys.argv[1]).write_text(row['action'])"
            proc=subprocess.Popen([sys.executable,"-c",program,str(marker)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,start_new_session=True)
            self.addCleanup(lambda:proc.kill() if proc.poll() is None else None)
            self.addCleanup(proc.stdout.close)
            self.addCleanup(proc.stdin.close)
            spool=tempfile.TemporaryDirectory()
            self.addCleanup(spool.cleanup)
            worker.process=proc;worker.spool=spool;worker.running=True
            reader=threading.Thread(target=worker._read,args=(proc,spool),daemon=True);reader.start()
            worker.stop()
            reader.join(2)
            self.assertEqual(proc.returncode,0)
            self.assertEqual(marker.read_text(),"finish")
            self.assertFalse(worker.running)
            self.assertTrue(worker.shutting_down)
            self.assertFalse(Path(spool.name).exists())

class RemoteTests(unittest.TestCase):
    def test_capture_limit_is_not_a_thinking_deadline(self):
        case=self
        class Port:
            def ask(self,kind,actions,**payload):
                case.assertEqual(kind,"remote_capture")
                case.assertNotIn("timeout",payload)
                case.assertEqual(payload["max_seconds"],2)
                return "discard",""
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(RemoteAudio(Port(),d,2).capture())

    def test_typed_reply_does_not_open_pcm(self):
        class Port:
            def ask(self,kind,actions,**payload):
                self.actions=actions
                return "answer_text","Hi"
        with tempfile.TemporaryDirectory() as d:
            port=Port()
            audio=RemoteAudio(port,d,2)
            self.assertIsNone(audio.capture())
            self.assertNotIn("answer_text",port.actions)
            self.assertEqual(audio.capture(allow_text=True),
                             {"input_mode":"written","confirmed":True,"text":"Hi"})

    def test_playback_is_private_and_cleaned(self):
        raw=io.BytesIO()
        with wave.open(raw,"wb") as w:
            w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(b"\x01\x00"*1600)
        with tempfile.TemporaryDirectory() as d:
            case=self
            class Port:
                def ask(self,kind,actions,**payload):
                    case.assertEqual(kind,"remote_playback")
                    case.assertAlmostEqual(payload["duration"],.1)
                    case.assertEqual((Path(d)/payload["audio"]).read_bytes(),raw.getvalue())
                    return "played",""
            audio=RemoteAudio(Port(),d,60)
            audio.play_wav(raw.getvalue())
            self.assertEqual(list(Path(d).iterdir()),[])
            class Failed:
                def ask(self,*args,**kwargs):return "playback_failed",""
            with self.assertRaises(RuntimeError):RemoteAudio(Failed(),d,60).play_wav(raw.getvalue())
            self.assertEqual(list(Path(d).iterdir()),[])

if __name__=="__main__":unittest.main(verbosity=2)
