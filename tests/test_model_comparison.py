import importlib.util
import json
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('compare_models',ROOT/'scripts/compare_models.py')
compare=importlib.util.module_from_spec(spec);spec.loader.exec_module(compare)

class ModelComparisonTests(unittest.TestCase):
    def test_suite_preserves_english_regression_and_pilot_cases(self):
        suite=json.loads(compare.SUITE.read_text())
        full=suite['cases']+suite['grades']; ids=[c['id'] for c in full]
        self.assertEqual(len(ids),34);self.assertEqual(len(ids),len(set(ids)))
        self.assertTrue(all(c['language']=='en' for c in full))
        byid={c['id']:c for c in full}
        for name in ('quality_cases','pedagogy_cases'):
            old=json.loads((ROOT/'benchmarks'/f'{name}.json').read_text())
            for case in old['cases']+old['grades']:
                if case['language']=='en':self.assertEqual(byid[case['id']],case)
        self.assertEqual(sum(id.startswith('en_holdout_') for id in ids),18)

    def test_report_validation(self):
        r={'complete':True,'model':'m','seed':42,'suite':'model-comparison','language_filter':'en','orchestrator':True,'pedagogy':True,'guided':True,'results':[{'id':'x'}]}
        self.assertEqual(compare.validate_report(r,['x'],'m',42),[])
        self.assertTrue(compare.validate_report(r,['y'],'m',42))
        self.assertTrue(compare.validate_report({**r,'complete':False},['x'],'m',42))

    def test_compare_rejects_mismatched_fingerprint(self):
        a={'status':'complete','model':'a','report':{'fingerprint':'a'}}
        b={'status':'complete','model':'b','report':{'fingerprint':'b'}}
        self.assertFalse(compare.comparability([a,b])['comparable'])
        self.assertFalse(compare.comparability([a])['comparable'])
        b['report']['fingerprint']='a'
        self.assertTrue(compare.comparability([a,b])['comparable'])

    def test_summary_does_not_invent_semantic_score(self):
        r={'results':[{'kind':'grade','checks':[{'name':'expected_grade','pass':True}], 'mlx_peak_bytes_case':100}]}
        s=compare.summarize(r)
        self.assertEqual(s['grading_correct'],1);self.assertEqual(s['semantic_review'],'pending')
        self.assertIsNone(s['median_first_text_s'])

    def test_expanded_models_registered(self):
        from ai_tutor.config import MODELS, Config
        self.assertEqual(len(compare.DEFAULT_MODELS), 6)
        self.assertEqual(len(set(compare.DEFAULT_MODELS)), 6)
        self.assertTrue(all(m in MODELS for m in compare.DEFAULT_MODELS))
        self.assertEqual(Config().model, 'gemma-12b-q4')

    def test_peak_includes_loading_and_budget(self):
        r={'results': [{'kind':'grade','checks':[], 'mlx_peak_bytes_case':9_000_000_000}],
           'mlx_peak_bytes_load':10_001_000_000, 'peak_process_rss_bytes':8_000_000_000}
        s=compare.summarize(r)
        self.assertEqual(s['peak_mlx_bytes'],10_001_000_000)
        self.assertFalse(s['within_mlx_budget'])
        self.assertEqual(s['peak_process_rss_bytes'],8_000_000_000)
        self.assertIsNone(compare.summarize({'results':[]})['within_mlx_budget'])

    def test_report_rejects_wrong_prompt_profile(self):
        r={'complete':True,'model':'m','seed':42,'suite':'model-comparison','language_filter':'en','orchestrator':True,'pedagogy':True,'guided':True,'results':[{'id':'x'}], 'prompt_profile':'v1'}
        self.assertIn('wrong prompt profile',compare.validate_report(r,['x'],'m',42,'compact-v2'))

    def test_local_snapshot_checks_shards(self):
        import tempfile
        spec=importlib.util.spec_from_file_location('download_eval_model',ROOT/'scripts/download_eval_model.py')
        mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)
            self.assertFalse(mod.complete_snapshot(p))
            for name in ('config.json','tokenizer_config.json','tokenizer.json'):
                (p/name).write_text('{}')
            (p/'model.safetensors.index.json').write_text(json.dumps({'weight_map':{'x':'one.safetensors','y':'two.safetensors'}}))
            (p/'one.safetensors').touch()
            self.assertFalse(mod.complete_snapshot(p))
            (p/'two.safetensors').touch()
            self.assertTrue(mod.complete_snapshot(p))
