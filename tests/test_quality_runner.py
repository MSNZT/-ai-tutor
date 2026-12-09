import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import redirect_stdout
from io import StringIO
import unittest
from ai_tutor.desktop import DesktopSession
from ai_tutor.memory.storage import Storage
from ai_tutor.memory.extraction import Memory
from ai_tutor.tutor.engine import Tutor
from ai_tutor.tutor.knowledge import KnowledgeBase
from ai_tutor.tutor.curriculum import Curriculum
from test_board import StreamingModel, markup
from test_exercise import task

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('quality_runner',ROOT/'scripts/evaluate_tutor.py')
runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)

class FixtureModel(StreamingModel):
    last_finish_reason='stop'
    def __init__(self, responses):
        super().__init__();self.responses=iter(responses)
    def stream(self,*args):
        self.output=next(self.responses)
        yield from super().stream(*args)

class QualityRunnerTests(unittest.TestCase):
    def run_dialog(self,case,model):
        with TemporaryDirectory() as tmp:
            s=Storage(Path(tmp)/'temporary.db')
            try:
                events=[];k=KnowledgeBase(ROOT/'resources/knowledge');c=Curriculum(ROOT/'resources/curriculum',ROOT/'resources/knowledge')
                def factory(args,storage,profile,config):
                    return Tutor(storage,profile,model,None,k,Memory(storage,model),curriculum=c,play=False,board_enabled=True,adaptive=True)
                with redirect_stdout(StringIO()):
                    return runner.run_dialog(case,DesktopSession(s,events.append,factory),events)
            finally:s.close()

    def test_suite_contains_both_languages_and_modes(self):
        suite=runner.load_suite();self.assertEqual({(c['language'],c['mode']) for c in suite['cases']},{('en','study'),('en','free'),('es','study'),('es','free')})
        self.assertEqual(len(suite['cases'])+len(suite['grades']),20)
        self.assertTrue(all('rubric' in st for c in suite['cases'] for st in c['steps'] if st.get('action')!='new'))

    def test_missing_component_fails_without_faking_semantic_score(self):
        case={'id':'fixture','language':'en','level':'A0','mode':'study','steps':[{'text':'Покажи таблицу','required_event':'show_table'}]}
        r=self.run_dialog(case,FixtureModel(['Вот объяснение.']))
        self.assertIn('requested_component',[c['name'] for c in r['checks'] if not c['pass']])
        self.assertEqual(r['semantic_status'],'needs_human_review')

    def test_pending_question_does_not_grade(self):
        case={'id':'pending','language':'en','level':'A0','mode':'study','steps':[{'action':'exercise'},{'text':'Что такое space?','no_offer':True}]}
        m=FixtureModel(['Space — космос.']);m.outputs=[task(prompt='Выбери перевод слова hello.'),{'verdict':'clear','answer_index':0,'reason':'Однозначно'}]
        r=self.run_dialog(case,m)
        self.assertTrue(all(c['pass'] for c in r['checks']),r['checks'])
        self.assertEqual(r['turns'][0]['pending'],r['turns'][1]['pending'])

    def test_b1_placement_regression(self):
        # Fixed placement must also pass through the real benchmark interface.
        case={'id':'b1','language':'en','level':'B1','mode':'study','check_level':True,'steps':[{'text':'Привет'}]}
        r=self.run_dialog(case,FixtureModel(['Привет!']))
        self.assertEqual(r['checks'][0]['name'],'selected_course_start_level')
        self.assertTrue(r['checks'][0]['pass'], r['checks'][0])

    def test_free_talk_board_cannot_change_course(self):
        case={'id':'free','language':'es','level':'A0','mode':'free','steps':[{'text':'Hola'}]}
        r=self.run_dialog(case,FixtureModel(['Привет!']))
        self.assertTrue(all(c['pass'] for c in r['checks']),r['checks'])

    def test_grade_mismatch_reported(self):
        class M:
            def extract_structured(self,*args):return json.dumps({'result':'partial','feedback':'Коротко.','evidence':'Hi!'})
        c=runner.load_suite()['grades'][0];r=runner.run_grade(c,M())
        self.assertTrue(r['checks'][0]['pass']);self.assertFalse(r['checks'][1]['pass'])

    def test_atomic_report_and_counts(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)/'nested'/'report.json'
            report={'summary':runner.summary([{'id':'one','checks':[runner.check('a',True)]},{'id':'two','checks':[runner.check('a',False)]}])}
            runner.write_report(p,report);self.assertEqual(json.loads(p.read_text()),report)
            self.assertEqual(report['summary']['failed_cases'],['two'])
            self.assertEqual(report['summary']['semantic_review_pending'],2)
