import json
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import redirect_stdout
from io import StringIO
import unittest
import numpy as np
from ai_tutor.tutor.board import Board, StreamParser, decode, MAX_COMMAND, SCHEMAS, prompt
from ai_tutor.tutor.engine import Tutor
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.extraction import Memory
from ai_tutor.tutor.curriculum import Curriculum
from ai_tutor.tutor.knowledge import KnowledgeBase
from test_exercise import Model, task

ROOT=Path(__file__).resolve().parents[1]

def markup(command):return '<ui>'+json.dumps(command,ensure_ascii=False)+'</ui>'
def note(id='note1',text='I am ready.'):
    return {'type':'show_text','id':id,'payload':{'title':'Example','text':text}}

def request():return {'type':'request_exercise','payload':{'kind':'choice'}}

def parse(chunks):
    p=StreamParser();out=[]
    for chunk in chunks:out.extend(p.feed(chunk))
    out.extend(p.finish());return ''.join(x for k,x in out if k=='text'),[x for k,x in out if k=='command'],[x for k,x in out if k=='error']

class ParserTests(unittest.TestCase):
    def test_every_split_and_single_char(self):
        c=note(text='Quote: "ready"; literal </ui> and <ui>')
        text='До. '+markup(c)+' После.'
        for i in range(len(text)+1):
            self.assertEqual(parse([text[:i],text[i:]]),('До.  После.',[c],[]))
        self.assertEqual(parse(text),('До.  После.',[c],[]))
    def test_invalid_and_truncated(self):
        t,c,e=parse('Hi<ui>{bad}</ui> there<ui>{"type":"unknown"')
        self.assertEqual(t,'Hi there');self.assertEqual(c,[]);self.assertEqual(len(e),2)
        t,c,e=parse(['a<ui>'+('x'*(MAX_COMMAND+3)),'</u','i>b'])
        self.assertEqual(t,'ab');self.assertEqual(c,[]);self.assertEqual(len(e),1)
    def test_eof_recovers_only_complete_visual_card(self):
        command=note(text='Привет!')
        raw=markup(command)
        for suffix in ('', '<', '</', '</u', '</ui'):
            source='До. '+raw.removesuffix('</ui>')+suffix
            for i in range(len(source)+1):
                self.assertEqual(parse([source[:i],source[i:]]), ('До. ', [command], []))

    def test_eof_does_not_guess_json_or_execute_unclosed_action(self):
        for raw in ('<ui>exercise:auto', markup(request()).removesuffix('</ui>'),
                    '<ui>{"type":"show_text","payload":{"title":"A","text":"oops',
                    markup({'type':'clear_board','payload':{}}).removesuffix('</ui>'),
                    '<ui>{"type":"show_text"}', '<ui>'):
            text, commands, errors = parse('Hi. '+raw)
            self.assertEqual(text,'Hi. ')
            self.assertEqual(commands,[])
            self.assertEqual(len(errors),1)

    def test_unknown_and_duplicate_keys(self):
        for raw in ('{"type":"clear_board","type":"clear_board","payload":{}}',json.dumps({'type':'exec','payload':{'code':'ls'}}),json.dumps(note('bad id')),json.dumps(note(text='\ud800'))):
            with self.assertRaises(ValueError):decode(raw)
    def test_board_schema_and_focus(self):
        b=Board();b.apply(note());b.apply({'type':'highlight','payload':{'id':'note1'}})
        self.assertEqual(b.snapshot()['highlight'],'note1')
        self.assertEqual(b.apply(note())['id'], 'card_1')
        self.assertEqual(len(b.cards),2)
        self.assertEqual(b.snapshot()['highlight'],'note1')
        with self.assertRaises(ValueError):b.apply({'type':'show_table','id':'t','payload':{'title':'A','headers':['x','y'],'rows':[['x']]}})
        b.apply({'type':'clear_board','payload':{}})
        self.assertEqual(b.snapshot(),{'cards':[],'highlight':None})
        with self.assertRaises(ValueError):b.apply({'type':'highlight','payload':{'id':'note1'}})
    def test_prompt_table_example(self):
        text = prompt()
        self.assertIn("MUST emit", text)
        commands = [decode(x.split("</ui>",1)[0]) for x in text.split("<ui>")[1:]]
        self.assertEqual(commands[1]["type"], "show_table")
        self.assertEqual(len(commands[1]["payload"]["rows"]), 2)
    def test_flattened_table_from_qwen(self):
        rows = [
            ["I", "am", "I am ready.", "Готов."],
            ["You", "are", "You are my friend.", "Ты мой друг."],
            ["He", "is", "He is happy.", "Он счастлив."],
            ["She", "is", "She is kind.", "Она добрая."],
            ["We", "are", "We are here.", "Мы здесь."],
            ["They", "are", "They are students.", "Они студенты."],
        ]
        cmd = {"type":"show_table", "id":"table1", "payload":{
            "title":"Примеры глагола to be", "headers":["Подлежащее","Форма глагола","Пример","Перевод"],
            "rows":[sum(rows, [])]}}
        text, commands, errors = parse(markup(cmd))
        self.assertEqual((text, errors), ('', []))
        self.assertEqual(commands[0]['payload']['rows'], rows)
        self.assertEqual(Board().apply(commands[0]), commands[0])

    def test_compact_exercise_and_observed_extra_brace(self):
        malformed='<ui>{"type":"request_exercise","payload":{"kind":"choice"}}}</ui>'
        for raw in ('<ui>exercise:choice</ui>',malformed):
            for i in range(len(raw)+1):
                self.assertEqual(parse([raw[:i],raw[i:]]),('',[request()],[]))
        for raw in ('exercise:unknown','exercise:choice;extra',json.dumps(request())+'}}',json.dumps({'type':'clear_board','payload':{}})+'}',json.dumps({'type':'request_exercise','payload':{'kind':'bad'}})+'}'):
            with self.assertRaises(ValueError):decode(raw)
        self.assertIn('<ui>exercise:choice</ui>',prompt(True))

    def test_unframed_exercise_control_at_token_boundaries(self):
        expected={'type':'request_exercise','payload':{'kind':'auto'}}
        for suffix in ('', '\n'):
            raw='Теперь попробуй сам.\n\nexercise:auto'+suffix
            for i in range(len(raw)+1):
                self.assertEqual(parse([raw[:i],raw[i:]]),('Теперь попробуй сам.\n\n',[expected],[]))
            self.assertEqual(parse(raw),('Теперь попробуй сам.\n\n',[expected],[]))
        self.assertEqual(parse('exercise:choice'),('',[request()],[]))

    def test_unframed_literal_text_not_executed(self):
        for raw in ('Explain exercise:auto.', 'exercise:unknown', 'exercise:auto extra',
                    'exercise:aut', '```text\nexercise:auto\n```',
                    'exercise:auto.','exercise:auto;clear_board'):
            self.assertEqual(parse(raw),(raw,[],[]))
        self.assertEqual(parse(markup(note(text='exercise:auto'))),('',[note(text='exercise:auto')],[]))

    def test_table_repair_rejects_ambiguous_or_excessive_rows(self):
        for rows in ([['a']*5], [['a']*4, ['b']*2], [['a']*18], [['a','b','c',None]], ['a','b']):
            cmd = {'type':'show_table','id':'t','payload':{'title':'T','headers':['x','y'],'rows':rows}}
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                decode(json.dumps(cmd))

    def test_qwen_missing_vocabulary_id_and_duplicate_ids(self):
        vocab = {'type':'show_vocabulary','payload':{'title':'Новые слова','entries':[['Hello','Привет'],['Hi','Привет (неформально)'],['Thanks','Спасибо'],['Sorry','Извини'],['Please','Пожалуйста']]}}
        table = {'type':'show_table','id':'be_table','payload':{'title':'to be','headers':['I','You','He'],'rows':[['am','are','is']]}}
        _, commands, errors = parse(markup(vocab)+markup(note('be_table'))+markup(table))
        self.assertEqual(errors,[])
        b=Board();b.apply(note('be_table'))
        applied=[b.apply(c) for c in commands]
        self.assertEqual([x['id'] for x in applied],['card_1','card_2','card_3'])
        self.assertEqual(applied[0]['payload'],vocab['payload'])
        self.assertEqual(len(b.cards),4)
        b.apply({'type':'highlight','payload':{'id':'card_3'}})
        self.assertEqual(b.focus,'card_3')
        for invalid in ({**vocab,'id':'bad id'},{**vocab,'extra':True}):
            with self.assertRaises(ValueError):decode(json.dumps(invalid))

    def test_all_visual_shapes(self):
        for typ,schema in SCHEMAS.items():
            vals={'s':'text','a':['a','b'],'rows2':[['a','b']],'rows':[['a','b']]}
            cmd={'type':typ,'id':'card','payload':{k:vals[v] for k,v in schema.items()}}
            self.assertEqual(decode(json.dumps(cmd)),cmd)

class StreamingModel(Model):
    def __init__(self):super().__init__();self.output='';self.streaming=False
    def stream(self,*args):
        self.calls.append(args);self.streaming=True
        try:
            yield from self.output
        finally:self.streaming=False
    def extract(self,*args):
        assert not self.streaming
        return super().extract(*args)

class FakeTTS:
    def __init__(self):self.calls=[]
    def stream(self,text,**kwargs):
        self.calls.append(text);yield np.zeros(800,dtype=np.float32),8000

class BoardIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.db=Storage(Path(temp.name)/'db');self.addCleanup(self.db.close)
        self.profile=self.db.get_or_create_profile('English','en')
        self.llm=StreamingModel();self.k=KnowledgeBase(ROOT/'resources/knowledge');self.c=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge');self.events=[]
        self.tts=FakeTTS()
        self.t=Tutor(self.db,self.profile,self.llm,self.tts,self.k,Memory(self.db,self.llm),curriculum=self.c,play=False,board_enabled=True,board_sink=self.events.append)
    def respond(self,raw):
        self.llm.output=raw
        with redirect_stdout(StringIO()):return self.t.respond('teach me')
    def test_separation_and_audio_cue(self):
        text=self.respond('First.'+markup(note())+'Second.')
        self.assertEqual(text,'First.Second.')
        self.assertEqual(self.tts.calls,['First.','Second.'])
        self.assertEqual(self.events[0]['audio_offset_s'],0.1)
        self.assertEqual(self.events[0]['version'],1);self.assertEqual(self.events[0]['turn_index'],1)
        self.assertEqual(self.db.conn.execute('select assistant_text from turns').fetchone()[0],text)
        self.assertEqual(self.t.board_snapshot()['cards'],[note()])
        self.assertIn('board protocol v1',self.llm.calls[-1][0])
    def test_invalid_command_safe_fallback_and_renderer_failure(self):
        self.t.board_sink=lambda e: (_ for _ in ()).throw(RuntimeError('renderer'))
        self.assertEqual(self.respond(markup(note())), 'Посмотри на учебную доску.')
        self.assertEqual(self.respond('<ui>{bad}</ui>'), 'Не удалось сформировать ответ. Попробуем ещё раз.')
        self.assertEqual(self.t.last_metrics['board_errors'],1)
        self.assertTrue(all('<ui>' not in text for text in self.tts.calls))
    def test_request_exercise_and_actions(self):
        self.t.advance_lesson(self.t.lesson.current().id,'intro')
        self.llm.outputs=[task()]
        text=self.respond('Давай проверим.'+markup(request()))
        self.assertIn('Pick the greeting',text)
        event=self.events[-1];self.assertEqual(event['type'],'exercise');payload=event['payload']
        self.assertNotIn('answers',payload);self.assertNotIn('hint',payload);self.assertNotIn('criterion',payload)
        self.assertEqual(len(self.llm.extractions),1)
        self.assertEqual(self.t.board_snapshot()['exercise'],payload)
        cid=self.t.conversation_id;eid=payload['id']
        with self.assertRaises(ValueError):self.t.submit_board_action(cid,eid+1,'answer','1')
        self.t.controls.pause()
        with self.assertRaises(ValueError):self.t.submit_board_action(cid,eid,'answer','1')
        self.t.controls.resume()
        self.assertEqual(self.t.submit_board_action(cid,eid,'hint')['hint'],task()['hint'])
        result=self.t.submit_board_action(cid,eid,'answer','1');self.assertEqual(result['result'],'correct')
        self.assertTrue(result['hint_used']);self.assertEqual(self.events[-1]['type'],'exercise_result')
        with self.assertRaises(ValueError):self.t.submit_board_action(cid,eid,'answer','1')
        self.respond('Продолжим.');self.assertNotIn('Most recent graded exercise', self.llm.calls[-1][3])
        with redirect_stdout(StringIO()): self.t.respond('Продолжим урок.', scope='course')
        self.assertIn('Most recent graded exercise', self.llm.calls[-1][3]);self.assertIn('Pick the greeting', self.llm.calls[-1][3])
    def test_compact_exercise_integration(self):
        self.t.advance_lesson(self.t.lesson.current().id,'intro')
        self.llm.outputs=[dict(prompt='Choose a greeting',options=['Bye','Hi'],correct_index=1,hint='Meeting someone',criterion='Greeting')]
        self.respond('Давай проверим.<ui>exercise:choice</ui>')
        event=self.events[-1]
        self.assertEqual(event['type'],'exercise')
        self.assertNotIn('correct_index',event['payload'])
        self.assertEqual(self.t.last_metrics['board_errors'],0)
        self.assertEqual(self.t.submit_board_action(self.t.conversation_id,event['payload']['id'],'answer','2')['result'],'correct')

    def test_exercise_blocked_in_intro_free_and_call(self):
        self.respond('Okay.'+markup(request()));self.assertIsNone(self.t.exercises.pending())
        self.t.advance_lesson(self.t.lesson.current().id,'intro')
        self.t.switch_mode('free')
        self.respond('Sure.'+markup(request())+markup(note()));self.assertIsNone(self.t.exercises.pending());self.assertEqual(len(self.t.board_snapshot()['cards']),1)
        self.t.switch_mode('study');self.assertEqual(self.t.board_snapshot()['cards'],[])
        self.t.board_exercises=False;self.t.refresh_prompt()
        self.respond('Sure.'+markup(request()));self.assertIsNone(self.t.exercises.pending())
        self.assertEqual(self.llm.extractions,[])
    def test_diagnostics_and_raw_opt_in(self):
        self.llm.output = 'Hello.<ui>{bad}</ui>'
        output = StringIO()
        with redirect_stdout(output): self.t.respond("show a table")
        self.assertIn("Board: 0 events | 0 decoded commands | 1 errors", output.getvalue())
        self.assertIn("[BOARD ERROR] invalid command JSON", output.getvalue())
        self.assertNotIn("[BOARD RAW]", output.getvalue())
        self.t.board_debug = True
        output = StringIO()
        with redirect_stdout(output): self.t.respond("show a table")
        self.assertIn('[BOARD RAW] "Hello.<ui>{bad}</ui>"', output.getvalue())
        self.assertEqual(self.t.last_metrics["board_diagnostics"], ["invalid command JSON"])
        self.assertEqual(self.t.board_snapshot()["cards"], [])
    def test_missing_and_repeated_ids_emit_unique_renderer_events(self):
        self.respond('First.'+markup(note('be_table')))
        vocabulary={'type':'show_vocabulary','payload':{'title':'Words','entries':[['hello','привет']]}}
        self.respond('Second.'+markup(note('be_table'))+markup(vocabulary))
        ids=[e['payload']['id'] for e in self.events]
        self.assertEqual(ids,['be_table','card_1','card_2'])
        self.assertEqual(self.t.last_metrics['board_errors'],0)
        self.assertEqual([c['id'] for c in self.t.board_snapshot()['cards']],ids)

    def test_explicit_vocabulary_practice_from_visible_card(self):
        # Reproduce the actual user conversation, including malformed action if the model were called.
        self.t.advance_lesson(self.t.lesson.current().id,'intro')
        self.t.advance_lesson(self.t.lesson.current().id,'practice')
        card={'type':'show_vocabulary','payload':{'title':'Новые слова','entries':[['hello','привет'],['hi','привет (неформ.)'],['thanks','спасибо'],['please','пожалуйста'],['sorry','извини']]}}
        self.respond('Вот слова.'+markup(card))
        calls=len(self.llm.calls); extracts=len(self.llm.extractions)
        self.llm.output='Bad.<ui>{"type":"exercise","kind":"choice","payload":{}}</ui>'
        with redirect_stdout(StringIO()):reply=self.t.respond('Дай интерактивное упражнение на эти слова.')
        ex=self.events[-1]['payload']
        self.assertEqual(self.events[-1]['type'],'exercise')
        self.assertTrue(ex['practice_only']);self.assertEqual(ex['phase'],'practice')
        self.assertEqual(reply,ex['prompt']);self.assertNotIn('answers',ex)
        self.assertEqual(len(self.llm.calls),calls);self.assertEqual(len(self.llm.extractions),extracts)
        self.assertEqual(self.t.last_metrics['board_errors'],0)
        self.assertEqual(self.t.lesson.status()['current']['phase'],'check')
        self.assertIn('привет',ex['options']);self.assertNotIn('привет (неформ.)',ex['options'])
        g=self.t.submit_board_action(self.t.conversation_id,ex['id'],'answer',str(ex['options'].index('привет')+1))
        self.assertEqual(g['result'],'correct');self.assertTrue(g['practice_only'])
        self.assertEqual(g['readiness']['independent_correct'],0)
        self.assertEqual(self.t.lesson.status()['completed'],0)
        self.assertTrue(self.t.exercises.history()[0]['practice_only'])
        with redirect_stdout(StringIO()):self.t.respond('Дай интерактивное упражнение на эти слова.')
        self.assertNotEqual(self.events[-1]['payload']['prompt'],ex['prompt'])

    def test_explicit_vocabulary_intro_and_no_card(self):
        with redirect_stdout(StringIO()):reply=self.t.respond('Дай упражнение на эти слова.')
        self.assertIn('нет списка слов',reply);self.assertIsNone(self.t.exercises.pending())
        card={'type':'show_vocabulary','payload':{'title':'Words','entries':[['hello','привет'],['bye','пока']]}}
        self.respond(markup(card))
        with redirect_stdout(StringIO()):self.t.respond('Сделай тест по этим словам.')
        ex=self.t.exercises.pending();self.assertTrue(ex['practice_only'])
        self.assertEqual(self.t.lesson.status()['current']['phase'],'intro')
        self.assertEqual(self.t.submit_board_action(self.t.conversation_id,ex['id'],'answer','привет')['result'],'correct')
        self.assertEqual(self.t.lesson.status()['current']['phase'],'intro')
        self.assertFalse(self.t._explicit_vocabulary_choice('Не дай упражнение на эти слова.')[0])
        self.t.switch_mode('free')
        self.assertFalse(self.t._explicit_vocabulary_choice('Дай упражнение на эти слова.')[0])

    def test_vocabulary_practice_rejects_ambiguous_card(self):
        card={'type':'show_vocabulary','payload':{'title':'Words','entries':[['hello','привет'],['hi','привет (неформ.)']]}}
        self.respond(markup(card))
        with redirect_stdout(StringIO()):reply=self.t.respond('Дай упражнение на эти слова.')
        self.assertIn('Не удалось',reply);self.assertIsNone(self.t.exercises.pending())
        self.assertEqual(self.t.lesson.status()['completed'],0)

    def test_board_limits(self):
        self.respond('Okay.'+''.join(markup(note(f'x{i}')) for i in range(10)))
        self.assertEqual(len(self.t.board_snapshot()['cards']),6);self.assertEqual(self.t.last_metrics['board_errors'],4)
