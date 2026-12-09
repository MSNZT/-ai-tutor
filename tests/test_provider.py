import json
from io import BytesIO, StringIO
from contextlib import redirect_stdout, closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

from ai_tutor.config import Config
from ai_tutor.inference.provider import create_provider, ProviderUnavailable
from ai_tutor.inference.deepseek import DeepSeek, CloudError, ENDPOINT, validate_schema, estimate_tokens
from ai_tutor.inference.guided import schema_object, grade_schema, exercise_schema
from ai_tutor.cli import parser, create_tutor
from ai_tutor.memory.storage import Storage

USAGE = {'prompt_tokens': 100, 'prompt_cache_hit_tokens': 40, 'completion_tokens': 20}
SCHEMA = schema_object({'action': {'type': 'string', 'enum': ['chat']}})


def sse(*events, done=True):
    return b''.join(b'data: '+json.dumps(e).encode()+b'\n\n' for e in events)+(b'data: [DONE]\n\n' if done else b'')


def chunk(text='', reason=None, usage=None):
    return {'choices':[{'delta':{'content':text},'finish_reason':reason}], 'usage':usage}


def completion(content, reason='stop', usage=USAGE):
    return json.dumps({'choices':[{'message':{'content':content},'finish_reason':reason}], 'usage':usage}).encode()


class Transport:
    def __init__(self, *responses):
        self.responses=list(responses); self.requests=[]
    def __call__(self, req, timeout):
        self.requests.append(req)
        response=self.responses.pop(0)
        if isinstance(response, BaseException):raise response
        return BytesIO(response)
    def body(self, index=-1):return json.loads(self.requests[index].data)


class ProviderTests(TestCase):
    def setUp(self):
        self.config=replace(Config(),provider='deepseek')
        self.log=StringIO();self.stack=redirect_stdout(self.log);self.stack.__enter__();self.addCleanup(self.stack.__exit__,None,None,None)

    def remote(self,*responses,**config):
        io=Transport(*responses)
        return DeepSeek(replace(self.config,**config),api_key='test-secret',opener=io),io

    def test_local_default_no_api_even_with_key(self):
        with patch.dict('os.environ',{'DEEPSEEK_API_KEY':'test'}), patch('ai_tutor.inference.llm.LLM') as local, patch('ai_tutor.inference.deepseek.DeepSeek') as cloud:
            self.assertIs(create_provider(Config()),local.return_value)
            cloud.assert_not_called()
            self.assertIs(create_provider(self.config),cloud.return_value)
            local.assert_called_once()

    def test_stream_and_usage(self):
        llm,io=self.remote(sse(chunk('Hel'),chunk('lo!'),chunk('', 'stop', USAGE)))
        self.assertEqual(list(llm.stream('teacher',[],'hello','reference')),['Hel','lo!'])
        payload=io.body();self.assertEqual(payload['model'],'deepseek-flash')
        self.assertEqual(payload['thinking'],{'type':'disabled'})
        self.assertTrue(payload['stream_options']['include_usage'])
        self.assertIn('reference',payload['messages'][-1]['content'])
        self.assertEqual(io.requests[0].full_url,ENDPOINT)
        self.assertEqual(io.requests[0].get_header('Authorization'),'Bearer test-secret')
        usage=llm.usage_snapshot();self.assertEqual(usage['requests'],1)
        self.assertEqual(usage['estimated_peak_usd'],(40*6+60*300+20*1200)/1e9)
        self.assertEqual(llm.last_prompt_tokens,100);self.assertEqual(llm.last_reused,40)
        llm.reset();self.assertEqual(llm.usage_snapshot(),usage)
        self.assertNotIn('test-secret',self.log.getvalue());self.assertNotIn('reference',self.log.getvalue())

    def test_structured_json_and_model_selection(self):
        llm,io=self.remote(completion('{"action":"chat"}'),deepseek_model='deepseek-v4-pro')
        self.assertEqual(json.loads(llm.extract_structured('route','student',SCHEMA)),{'action':'chat'})
        body=io.body();self.assertEqual(body['response_format'],{'type':'json_object'})
        self.assertEqual(body['model'],'deepseek-v4-pro');self.assertEqual(body['max_tokens'],1024)
        self.assertIn('JSON schema',body['messages'][0]['content'])
        self.assertFalse(body['stream'])
        self.assertEqual(llm.usage_snapshot()['estimated_peak_usd'],(40*44+60*1320+20*3960)/1e9)

    def test_reject_schema_invalid_duplicate_empty_or_truncated(self):
        for content,reason in [('{"action":"bad"}','stop'),('{"action":"chat","extra":1}','stop'),('{"action":"chat","action":"chat"}','stop'),('   ','stop'),('{"action":"chat"}','length'),('[]','stop')]:
            with self.subTest(content=content,reason=reason):
                llm,io=self.remote(completion(content,reason))
                with self.assertRaises(CloudError):llm.extract_structured('route','student',SCHEMA)
                self.assertEqual(llm.usage_snapshot()['requests'],1)
                self.assertEqual(len(io.requests),1)

    def test_existing_schemas_reject_wrong_types(self):
        schema=exercise_schema('choice',['choice'])
        task={'prompt':'P','options':['a','b'],'correct_index':True,'hint':'h','criterion':'c'}
        with self.assertRaises(CloudError):validate_schema(task,schema)
        task['correct_index']=0;validate_schema(task,schema)
        task['options']=['a'];self.assertRaises(CloudError,validate_schema,task,schema)
        self.assertRaises(CloudError,validate_schema,{'result':'correct','feedback':'','evidence':'x'},grade_schema(['correct']))

    def test_memory_json(self):
        llm,io=self.remote(completion('{"facts":[],"events":[]}'))
        self.assertEqual(json.loads(llm.extract('memory','data')),{'facts':[],'events':[]})
        self.assertIn('JSON object',io.body()['messages'][0]['content'])

    def test_incomplete_stream_not_success_and_unknown_reserved(self):
        llm,io=self.remote(sse(chunk('Hello'),done=False))
        with self.assertRaises(ProviderUnavailable):list(llm.stream('teacher',[],'hi'))
        usage=llm.usage_snapshot();self.assertEqual(usage['unknown_requests'],1)
        self.assertGreater(usage['unknown_reserve_usd'],0)

    def test_early_close_accounts_reserve_once(self):
        llm,io=self.remote(sse(chunk('first'),chunk('second'),chunk('', 'stop',USAGE)))
        with closing(llm.stream('teacher',[],'hi')) as result:self.assertEqual(next(result),'first')
        self.assertEqual(llm.usage_snapshot()['unknown_requests'],1)
        self.assertEqual(llm.requests,1)

    def test_http_failure_no_retry_no_key_or_body_leak(self):
        llm,io=self.remote(HTTPError(ENDPOINT,401,'private test-secret',{},BytesIO(b'private prompt')))
        with self.assertRaisesRegex(ProviderUnavailable,'HTTP 401') as caught:list(llm.stream('teacher',[],'hi'))
        self.assertNotIn('test-secret',str(caught.exception));self.assertEqual(len(io.requests),1)
        self.assertEqual(llm.usage_snapshot()['unknown_requests'],1)

    def test_budget_rejects_before_network(self):
        llm,io=self.remote(deepseek_budget_usd='0.00001')
        with self.assertRaisesRegex(ProviderUnavailable,'лимит'):list(llm.stream('teacher',[],'hi'))
        self.assertEqual(io.requests,[]);self.assertEqual(llm.requests,0)

    def test_context_drops_only_whole_turns(self):
        llm,io=self.remote(sse(chunk('OK'),chunk('', 'stop', USAGE)),context_tokens=1024)
        history=[{'role':role,'content':f'{i}: '+'x'*200} for i in range(100) for role in ('user','assistant')]
        list(llm.stream('teacher',history,'current'))
        messages=io.body()['messages'];self.assertLessEqual(estimate_tokens(messages),1024)
        self.assertEqual(messages[0]['content'],'teacher');self.assertEqual(messages[-1]['content'],'current')
        self.assertEqual((len(messages)-2)%2,0);self.assertIn('99:',messages[-2]['content'])
        self.assertLess(len(messages),len(history)+2)
        with self.assertRaises(ValueError):list(llm.stream('teacher',[],'x'*20000))
        self.assertEqual(len(io.requests),1)

    def test_missing_key_and_invalid_budget(self):
        with self.assertRaisesRegex(CloudError,'DEEPSEEK_API_KEY'):DeepSeek(self.config,api_key='')
        for budget in ('nan','0','-1','abc','inf'):
            with self.subTest(budget=budget),self.assertRaises(CloudError):DeepSeek(replace(self.config,deepseek_budget_usd=budget),api_key='test')

    def test_create_cloud_tutor_no_mlx_and_no_startup_sync(self):
        # Real Tutor construction and local storage, fake HTTP transport only.
        with TemporaryDirectory() as tmp:
            storage=Storage(Path(tmp)/'tutor.db')
            try:
                profile=storage.get_or_create_profile('English','en','A0')
                cid=storage.create_conversation(profile['id']);storage.save_turn(cid,'private old history','hello')
                llm,io=self.remote()
                args=parser().parse_args(['chat','--text-only','--provider','deepseek'])
                with patch('ai_tutor.inference.provider.create_provider',return_value=llm),patch.dict('sys.modules',{'mlx':None,'mlx.core':None}):
                    tutor=create_tutor(args,storage,profile,self.config)
                self.assertIs(tutor.llm,llm);self.assertIsNone(tutor.tts)
                self.assertEqual(io.requests,[])
            finally:storage.close()

    def test_cloud_chat_through_real_tutor_and_failed_route_not_retried(self):
        with TemporaryDirectory() as tmp:
            storage=Storage(Path(tmp)/'tutor.db')
            try:
                profile=storage.get_or_create_profile('English','en','A0')
                llm,io=self.remote(completion('{"action":"chat"}'),sse(chunk('Hello!'),chunk('', 'stop',USAGE)),HTTPError(ENDPOINT,429,'rate',{},BytesIO(b'')))
                args=parser().parse_args(['chat','--text-only','--provider','deepseek','--board','--no-play'])
                with patch('ai_tutor.inference.provider.create_provider',return_value=llm),patch.dict('os.environ',{'AI_TUTOR_ORCHESTRATOR':'1','AI_TUTOR_PEDAGOGY':'1','AI_TUTOR_PROMPT_PROFILE':'compact-v2'}):
                    tutor=create_tutor(args,storage,profile,self.config)
                    initial=tutor.lesson.status()
                    self.assertEqual(tutor.respond('Привет!'),'Hello!')
                    turns=storage.count_turns(tutor.conversation_id)
                    self.assertEqual(turns,1);self.assertEqual(tutor.lesson.status(),initial)
                    with self.assertRaisesRegex(ProviderUnavailable,'429'):tutor.respond('Объясни ещё раз')
                    self.assertEqual(storage.count_turns(tutor.conversation_id),turns)
                    self.assertEqual(tutor.lesson.status(),initial)
                    self.assertEqual(len(io.requests),3)
            finally:storage.close()
