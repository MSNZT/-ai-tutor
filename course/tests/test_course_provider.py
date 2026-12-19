import os
import sys
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from provider_selection import CourseProvider,read_deepseek_key

@dataclass(frozen=True)
class Config:
    provider:str="local"
    model:str="gemma-12b-q4"
    deepseek_model:str="deepseek-flash"
    deepseek_budget_usd:str="1.00"
    deepseek_api_key:str|None=None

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
        self.assertEqual(made[0].structured_retries,0)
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

    def test_two_transient_retries_preserve_provider_and_exact_request(self):
        requests=[]
        waits=[]
        made=[]
        class Adapter(MockProvider):
            def extract_structured(self,*args):
                requests.append(args)
                if len(requests)==1:
                    raise TimeoutError("fixture")
                if len(requests)==2:
                    raise ConnectionResetError("fixture")
                return "{}"
        def factory(config):
            made.append(config.provider)
            return Adapter(config)
        provider=CourseProvider(Config(),factory,selected="deepseek",cloud_allowed=True,wait_before_retry=waits.append)
        payload=("system","sample",{"type":"object"})
        self.assertEqual(provider.evaluate(*payload),"{}")
        self.assertEqual(requests,[payload,payload,payload])
        self.assertEqual(waits,[.4,.8])
        self.assertEqual(provider.request_counts(),{"local":0,"deepseek":3})
        self.assertEqual(made,["deepseek"])
        self.assertEqual(provider.reviewer,"deepseek:deepseek-flash")

    def test_exhausted_transient_failure_and_single_manual_request(self):
        waits=[]
        class Adapter(MockProvider):
            def extract_structured(self,*args):
                self.requests+=1
                raise TimeoutError("fixture")
        provider=CourseProvider(Config(),Adapter,selected="deepseek",cloud_allowed=True,wait_before_retry=waits.append)
        with self.assertRaises(TimeoutError):
            provider.evaluate("system","sample",{})
        self.assertEqual(provider.usage(),{"requests":3})
        with self.assertRaises(TimeoutError):
            provider.evaluate("system","sample",{},retry=False)
        self.assertEqual(provider.usage(),{"requests":4})
        self.assertEqual(set(provider.instances),{"deepseek"})
        self.assertEqual(waits,[.4,.8])

    def test_local_and_permanent_failures_have_no_automatic_retry(self):
        class TransportError(RuntimeError):
            retryable=False
        for selected,exc in (("local",TimeoutError("fixture")),("deepseek",TransportError("fixture"))):
            with self.subTest(selected=selected):
                calls=[]
                class Adapter(MockProvider):
                    def extract_structured(self,*args):
                        calls.append(self.config.provider)
                        raise exc
                provider=CourseProvider(Config(),Adapter,selected=selected,cloud_allowed=True,
                                        wait_before_retry=lambda _:self.fail("Unexpected delay"))
                with self.assertRaises(type(exc)):
                    provider.evaluate("system","sample",{})
                self.assertEqual(calls,[selected])

    def test_request_limits_and_exact_secret_are_checked_before_transport(self):
        from provider_selection import MAX_PROVIDER_REQUEST_CHARS
        secret="fixture-only-secret-012345"
        calls=[]
        class Adapter(MockProvider):
            def extract_structured(self,*args):
                calls.append(args)
                return "{}"
        p=CourseProvider(Config(deepseek_api_key=secret),Adapter,
                         selected="deepseek",cloud_allowed=True)
        for payload in (("x"*MAX_PROVIDER_REQUEST_CHARS,"answer",{}),
                        ("system",secret,{}),("system","answer",{"x":secret}),
                        ("system",{"role":"system"},{})):
            with self.assertRaises(ValueError) as cm:
                p.evaluate(*payload)
            self.assertNotIn(secret,str(cm.exception))
        self.assertEqual(p.request_counts()["deepseek"],0)
        self.assertEqual(calls,[])
        self.assertEqual(p.evaluate("system","answer",{}),"{}")

    def test_oversize_or_secret_response_is_not_returned_or_retried(self):
        from provider_selection import MAX_PROVIDER_RESPONSE_CHARS
        secret="fixture-only-secret-012345"
        for raw in ("x"*(MAX_PROVIDER_RESPONSE_CHARS+1),secret):
            class Adapter(MockProvider):
                def extract_structured(self,*args):
                    return raw
            p=CourseProvider(Config(deepseek_api_key=secret),Adapter,
                             selected="deepseek",cloud_allowed=True)
            with self.assertRaises(ValueError) as cm:
                p.evaluate("system","answer",{})
            self.assertNotIn(secret,str(cm.exception))
            self.assertEqual(p.request_counts()["deepseek"],1)

    def test_overlapping_provider_request_is_rejected(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        entered,release=Event(),Event()
        class Adapter(MockProvider):
            def extract_structured(self,*args):
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("fixture wait expired")
                return "{}"
        p=CourseProvider(Config(),Adapter,selected="deepseek",cloud_allowed=True)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(p.evaluate,"system","first",{})
            try:
                self.assertTrue(entered.wait(2))
                with self.assertRaisesRegex(RuntimeError,"already active"):
                    p.evaluate("system","second",{})
            finally:
                release.set()
            self.assertEqual(future.result(timeout=5),"{}")
        self.assertEqual(p.request_counts()["deepseek"],1)
        self.assertEqual(p.evaluate("system","third",{}),"{}")

    def test_dotenv_has_no_shell_expansion_and_environment_takes_priority(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,{},clear=True):
            path=Path(tmp)/".env"
            self.assertIsNone(read_deepseek_key(path))
            path.write_text("# comment\nexport DEEPSEEK_API_KEY='fixture-123' # trailing comment\n")
            self.assertEqual(read_deepseek_key(path),"fixture-123")
            with patch.dict(os.environ,{"DEEPSEEK_API_KEY":"fixture-env"}):
                self.assertEqual(read_deepseek_key(path),"fixture-env")
            path.write_text("DEEPSEEK_API_KEY=$(touch something)\n")
            self.assertIsNone(read_deepseek_key(path))
            path.write_bytes(b"\xff")
            self.assertIsNone(read_deepseek_key(path))
