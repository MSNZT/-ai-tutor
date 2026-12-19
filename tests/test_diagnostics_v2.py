import unittest

from ai_tutor.tutor.diagnostics_v2 import load_cases,run_case,run_suite
from test_session_v2 import FakeProvider
from test_session_journey_v2 import FaultProvider


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.cases=load_cases()

    def case(self,id):
        return next(x for x in self.cases if x['id']==id)

    def test_suite_spans_levels_and_validates_slots(self):
        from ai_tutor.tutor.session_v2 import LEVEL_GOALS
        self.assertEqual(len(self.cases),20)
        self.assertEqual({level for level,goals in LEVEL_GOALS.items() if any(x['goal'] in goals for x in self.cases)},set(LEVEL_GOALS))

    def test_actual_controller_accepts_and_rejects_expected_grades(self):
        model=FakeProvider()
        row=run_case(self.case('a0-hear-greeting'),model)
        self.assertTrue(row['pass'],row)
        self.assertEqual(row['independent_contexts'],1)
        row=run_case(self.case('a0-wrong-meaning'),model)
        self.assertFalse(row['pass'])
        self.assertEqual(row['independent_contexts'],1)
        model.grade='difficulty'
        self.assertTrue(run_case(self.case('a0-wrong-meaning'),model)['pass'])

    def test_no_progress_after_hint_or_unconfirmed_or_typed_answer(self):
        model=FakeProvider()
        for id in ('a0-after-hint','a0-unconfirmed','a0-typed-production'):
            row=run_case(self.case(id),model)
            self.assertTrue(row['pass'],row)
            self.assertEqual(row['independent_contexts'],0)

    def test_repeated_runs_are_isolated_and_aggregate(self):
        model=FakeProvider()
        report=run_suite([self.case('a0-hear-greeting')],model,repeat=2)
        self.assertTrue(report['all_passed'])
        self.assertEqual(report['passed_runs'],2)
        self.assertEqual([r['independent_contexts'] for r in report['results']],[1,1])

    def test_provider_unavailable_stops_suite(self):
        model=FaultProvider()
        model.fault='unavailable'
        report=run_suite(self.cases,model,repeat=2)
        self.assertTrue(report['stopped'])
        self.assertFalse(report['all_passed'])
        self.assertEqual(report['executed_runs'],1)

    def test_malformed_provider_result_is_failed_case(self):
        model=FaultProvider()
        model.fault='malformed'
        row=run_case(self.case('a0-hear-greeting'),model)
        self.assertFalse(row['pass'])
        # The production JSON parser raises CloudError (a ValueError subclass).
        self.assertEqual(row['error'],'CloudError')


    def test_every_fixture_can_complete_with_expected_mock_outcome(self):
        for case in self.cases:
            with self.subTest(case=case['id']):
                model=FakeProvider()
                model.intent=case['intents'][0]
                model.grade=case['grades'][0] if case['grades'] else 'ungraded'
                row=run_case(case,model)
                self.assertTrue(row['pass'],row)
                self.assertNotIn('error',row)


    def test_api_error_detail_is_safe_and_specific(self):
        from ai_tutor.tutor.diagnostics_v2 import diagnostic_error_detail
        from ai_tutor.inference.provider import ProviderUnavailable
        from ai_tutor.inference.deepseek import CloudError
        self.assertEqual(diagnostic_error_detail(ProviderUnavailable(
            'DeepSeek HTTP 401. Проверь ключ, баланс, лимиты или доступность сервиса.')),
            {'category':'http_error','http_status':401})
        self.assertEqual(diagnostic_error_detail(CloudError('Set DEEPSEEK_API_KEY before starting cloud mode')),
                         {'category':'missing_or_invalid_key'})
        self.assertEqual(diagnostic_error_detail(ValueError('Assessment quote is not observed learner speech')),
                         {'category':'invalid_quote'})
        self.assertNotIn('private-secret',str(diagnostic_error_detail(ProviderUnavailable('private-secret'))))

    def test_echo_cannot_create_independent_comprehension_even_if_model_grades_success(self):
        model=FakeProvider()
        row=run_case(self.case('a0-echo-not-comprehension'),model)
        self.assertTrue(row['pass'],row)
        self.assertEqual(row['independent_contexts'],0)
        self.assertEqual(row['observations'][0]['result'],'difficulty')
        self.assertNotEqual(row['reply'],model.reply)


    def test_raw_provider_summary_separates_controller_corrections(self):
        model=FakeProvider()
        row=run_case(self.case('a0-echo-not-comprehension'),model)
        self.assertTrue(row['pass'])
        review=row['raw_provider_review']
        self.assertTrue(review['available'])
        self.assertTrue(review['grade_changed_by_controller'])
        self.assertTrue(review['inactive_modality_ungraded'])
        self.assertTrue(review['quote_valid'])
        report=run_suite([self.case('a0-echo-not-comprehension')],model,repeat=2)
        self.assertEqual(report['raw_provider_summary']['grade_changed_by_controller'],2)
        self.assertEqual(report['raw_provider_summary']['available_runs'],2)

    def test_raw_intent_mismatch_remains_visible_after_controller_replay(self):
        model=FakeProvider()
        model.intent='question'
        model.grade='ungraded'
        row=run_case(self.case('a0-repeat-control'),model)
        self.assertTrue(row['pass'],row)
        self.assertFalse(row['raw_provider_review']['intent_matches_fixture'])
        self.assertTrue(row['raw_provider_review']['intent_changed_by_controller'])
        self.assertEqual(row['audio_reply'],'Hi!')


    def test_challenge_suite_is_distinct_and_all_fixtures_execute(self):
        from ai_tutor.tutor.diagnostics_v2 import CHALLENGE_SUITE
        from ai_tutor.tutor.session_v2 import LEVEL_GOALS
        challenge=load_cases(CHALLENGE_SUITE)
        self.assertEqual(len(challenge),30)
        self.assertFalse({x['id'] for x in challenge}&{x['id'] for x in self.cases})
        self.assertFalse({(x['goal'],x['kind'],x['slot'],x['text']) for x in challenge}&
                         {(x['goal'],x['kind'],x['slot'],x['text']) for x in self.cases})
        self.assertEqual({level for level,goals in LEVEL_GOALS.items() if any(x['goal'] in goals for x in challenge)},set(LEVEL_GOALS))
        for case in challenge:
            with self.subTest(case=case['id']):
                model=FakeProvider()
                model.intent=case['intents'][0]
                model.grade=case['grades'][0] if case['grades'] else 'ungraded'
                row=run_case(case,model)
                self.assertTrue(row['pass'],row)

    def test_challenge_summary_highlights_false_progress(self):
        from ai_tutor.tutor.diagnostics_v2 import CHALLENGE_SUITE
        case=next(x for x in load_cases(CHALLENGE_SUITE) if x['id']=='new-a1-direction-left')
        report=run_suite([case],FakeProvider(),repeat=1)
        self.assertFalse(report['all_passed'])
        self.assertEqual(report['false_independent_progress_cases'],[case['id']])
        self.assertEqual(report['by_level'],{'A1':{'executed':1,'passed':0}})


    def test_delayed_fixture_checks_retention_not_new_transfer(self):
        from ai_tutor.tutor.diagnostics_v2 import CHALLENGE_SUITE
        case=next(x for x in load_cases(CHALLENGE_SUITE) if x['id']=='new-a0-repair-translation')
        row=run_case(case,FakeProvider())
        self.assertTrue(row['pass'],row)
        self.assertEqual(row['baseline_independent_contexts'],2)
        self.assertEqual(row['independent_contexts_added'],0)
        self.assertTrue(row['retained_added'])
        self.assertEqual(len(row['observations']),1)
        bad={**case,'grades':['difficulty']}
        report=run_suite([bad],FakeProvider(),repeat=1)
        self.assertFalse(report['all_passed'])
        self.assertEqual(report['false_independent_progress_cases'],[case['id']])


    def test_inactive_grade_violation_remains_visible_in_raw_review(self):
        model=FakeProvider()
        model.raw_inactive_grade='difficulty'
        row=run_case(self.case('a0-hear-greeting'),model)
        self.assertFalse(row['pass'])
        self.assertFalse(row['raw_provider_review']['inactive_modality_ungraded'])
        self.assertEqual(row.get('independent_contexts',0),0)

    def test_diagnostic_can_continue_after_one_timeout_but_never_retry_it(self):
        from ai_tutor.inference.provider import ProviderUnavailable
        model=FakeProvider()
        original=model.extract_structured
        attempts=[]
        def flaky(system,user,schema):
            attempts.append(user)
            if len(attempts)==1:
                raise ProviderUnavailable('DeepSeek: ошибка соединения или тайм-аут. Локальная модель автоматически не запускается.')
            return original(system,user,schema)
        model.extract_structured=flaky
        report=run_suite([self.case('a0-hear-greeting')],model,repeat=2,continue_on_timeout=True)
        self.assertEqual(len(attempts),2)
        self.assertEqual(report['executed_runs'],2)
        self.assertEqual(report['passed_runs'],1)
        self.assertEqual(report['connection_or_timeout_runs'],1)
        self.assertFalse(report['stopped'])
        self.assertFalse(report['all_passed'])

    def test_two_consecutive_timeouts_stop_even_with_continue(self):
        from ai_tutor.inference.provider import ProviderUnavailable
        model=FakeProvider()
        def unavailable(*args):
            raise ProviderUnavailable('DeepSeek: ошибка соединения или тайм-аут. Локальная модель автоматически не запускается.')
        model.extract_structured=unavailable
        report=run_suite([self.case('a0-hear-greeting')],model,repeat=3,continue_on_timeout=True)
        self.assertEqual(report['executed_runs'],2)
        self.assertEqual(report['connection_or_timeout_runs'],2)
        self.assertTrue(report['stopped'])

    def test_nontransient_provider_failure_stops_even_with_continue(self):
        model=FaultProvider()
        model.fault='unavailable'
        report=run_suite(self.cases,model,repeat=2,continue_on_timeout=True)
        self.assertTrue(report['stopped'])
        self.assertEqual(report['executed_runs'],1)
