import sys
import unittest
from dataclasses import dataclass
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"scripts"))
from course_provider import CourseProvider

@dataclass(frozen=True)
class Config:
    provider:str="local"
    model:str="gemma-12b-q4"
    deepseek_model:str="deepseek-flash"
    deepseek_budget_usd:str="1.00"

class MockProvider:
    def __init__(self,config):
        self.config=config
        self.requests=0
        self.structured_retries=0
    def extract_structured(self,*args):
        self.requests+=1
        if self.config.provider=="deepseek":
            raise RuntimeError("offline")
        return "{}"
    def usage_snapshot(self):
        return {"requests":self.requests}

class ProviderPilotTests(unittest.TestCase):
    def test_explicit_cloud_and_backup_without_silent_switch(self):
        made=[]
        def factory(config):
            p=MockProvider(config)
            made.append(p)
            return p
        r=CourseProvider(Config(),factory,selected="deepseek",cloud_allowed=True,budget="0.50")
        self.assertFalse(made)
        with self.assertRaises(RuntimeError):
            r.evaluate("system","answer",{})
        self.assertEqual(len(made),1)
        self.assertEqual(made[0].config.deepseek_budget_usd,"0.50")
        self.assertEqual(made[0].structured_retries,1)
        r.select("local")
        self.assertEqual(r.evaluate("system","answer",{}),"{}")
        self.assertEqual(r.reviewer,"local:gemma-12b-q4")
        r.select("deepseek")
        self.assertEqual(r.reviewer,"deepseek:deepseek-flash")
        with self.assertRaises(RuntimeError):
            r.evaluate("system","answer",{})
        self.assertEqual(len(made),2)
        self.assertEqual(r.usage(),{"requests":2})
    def test_local_mode_never_uses_cloud_without_permission(self):
        r=CourseProvider(Config(),MockProvider,selected="local")
        with self.assertRaisesRegex(ValueError,"permission"):
            r.select("deepseek")
        self.assertEqual(r.evaluate("system","answer",{}),"{}")
        self.assertIsNone(r.usage())
