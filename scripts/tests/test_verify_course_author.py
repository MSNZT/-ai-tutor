"""Offline regressions for the independent authoring scope gate."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import verify_course_author as gate


def dump(value):
    return json.dumps(value,ensure_ascii=False).encode()


class AuthorGateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve()
        self.git("init","-q")
        self.git("config","user.email","fixture@example.invalid")
        self.git("config","user.name","Fixture")
        self.git("config","commit.gpgsign","false")
        self.original={"schema_version":1,"steps":{
            "a1_example.01":{"instruction":"Исходное","hint":"Опора"},
            "a0_example.01":{"instruction":"Не менять"}}}
        self.put(gate.PRESENTATION,dump(self.original))
        self.put(gate.NEXT,b"baseline")
        self.put("course/lesson_planner.py",b"old")
        self.original_grammar={"schema_version":1,"records":[{
            "outcome_id":"en.a1.grammar.01.o01","rule":"Old","pitfall":"Old",
            "tasks":[{"reference":"old"}],"extra_steps":[{"type":"form","text":"Old"}]}]}
        self.put(gate.GRAMMAR,dump(self.original_grammar))
        self.git("add",".")
        self.git("commit","-qm","fixture")
        self.base=self.git("rev-parse","HEAD").decode().strip()

    def git(self,*args):
        return subprocess.check_output(["git","-C",str(self.root),*args],stderr=subprocess.PIPE)

    def put(self,path,data):
        p=self.root/path
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(data)

    def edit_presentation(self):
        data=json.loads(dump(self.original))
        data["steps"]["a1_example.01"]["hint"]="Новая опора"
        self.put(gate.PRESENTATION,dump(data))
        return data

    def test_allowed_a1_instruction_only(self):
        self.edit_presentation()
        result=gate.verify(self.root,self.base,"a1-presentation",["a1_example.01"])
        self.assertEqual(result["changed_steps"],["a1_example.01"])

    def test_fails_on_foreign_step_hidden_stimulus_and_unapproved_id(self):
        data=self.edit_presentation()
        for value in ("a0","stimulus","unknown"):
            candidate=json.loads(dump(data))
            if value=="a0":
                candidate["steps"]["a0_example.01"]["instruction"]="New"
            elif value=="stimulus":
                candidate["steps"]["a1_example.01"]["stimulus"]="Hidden"
            else:
                candidate["steps"]["a1_other.01"]={"instruction":"New"}
            self.put(gate.PRESENTATION,dump(candidate))
            with self.subTest(value=value),self.assertRaises(gate.Rejected):
                gate.verify(self.root,self.base,"a1-presentation",["a1_example.01"])

    def test_extra_tracked_and_untracked_files_rejected(self):
        self.edit_presentation()
        self.put("course/lesson_planner.py",b"new")
        with self.assertRaises(gate.Rejected):
            gate.verify(self.root,self.base,"a1-presentation",["a1_example.01"])
        self.put("course/lesson_planner.py",b"old")
        self.put("unexpected.txt",b"new")
        with self.assertRaises(gate.Rejected):
            gate.verify(self.root,self.base,"a1-presentation",["a1_example.01"])

    def test_staged_changes_rejected(self):
        self.edit_presentation()
        self.git("add",gate.PRESENTATION)
        with self.assertRaisesRegex(gate.Rejected,"staged"):
            gate.verify(self.root,self.base,"a1-presentation",["a1_example.01"])

    def test_new_commit_and_hidden_index_flags_rejected(self):
        self.edit_presentation()
        self.git("update-index","--assume-unchanged","course/lesson_planner.py")
        with self.assertRaisesRegex(gate.Rejected,"assume-unchanged"):
            gate.verify(self.root,self.base,"a1-presentation",["a1_example.01"])
        self.git("update-index","--no-assume-unchanged","course/lesson_planner.py")
        self.git("add",gate.PRESENTATION)
        self.git("commit","-qm","unexpected")
        with self.assertRaisesRegex(gate.Rejected,"HEAD"):
            gate.verify(self.root,self.base,"a1-presentation",["a1_example.01"])

    def test_editorial_contract_preserves_answers(self):
        candidate=json.loads(dump(self.original_grammar))
        candidate["records"][0]["extra_steps"][0]["text"]="Better"
        self.assertEqual(gate.editorial(self.original_grammar,candidate,
                         ["en.a1.grammar.01.o01"],gate.GRAMMAR),
                         {"en.a1.grammar.01.o01"})
        candidate["records"][0]["tasks"][0]["reference"]="Different"
        with self.assertRaises(gate.Rejected):
            gate.editorial(self.original_grammar,candidate,["en.a1.grammar.01.o01"],gate.GRAMMAR)

    def test_lexical_applied_requires_exact_replay_bytes(self):
        batch="course/authoring/lexis/batches/a2_example.json"
        generated="course/content/a2/lexis/01-o01.json"
        self.put(batch,b"fixture")
        self.put(generated,b"expected")
        with patch.object(gate,"replay",return_value=({generated:b"expected"},
                          {"new_headwords":1,"new_senses":1,"new_packs":1})):
            result=gate.verify(self.root,self.base,"lexical-applied",
                               batch=batch,level="A2")
            self.assertEqual(result["new_headwords"],1)
            self.put(generated,b"tampered")
            with self.assertRaisesRegex(gate.Rejected,"воспроизведения"):
                gate.verify(self.root,self.base,"lexical-applied",batch=batch,level="A2")
            with self.assertRaises(gate.Rejected):
                gate.verify(self.root,self.base,"lexical-draft",batch=batch,level="A2")


if __name__=="__main__":
    unittest.main()
