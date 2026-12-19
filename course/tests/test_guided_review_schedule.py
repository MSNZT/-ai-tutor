import sys
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from guided_review_schedule import schedule_review


class GuidedReviewScheduleTests(unittest.TestCase):
    start=datetime(2026,1,1,tzinfo=timezone.utc)
    days=(1,3,7,14,30)

    def event(self,minutes,kind,reason="scheduled",verified=False):
        return self.start+timedelta(minutes=minutes),kind,reason,verified

    def check(self,events,reason,minutes):
        self.assertEqual(schedule_review(events,self.days),
                         (reason,self.start+timedelta(minutes=minutes)))

    def test_normal_spacing(self):
        self.check([self.event(0,"application",verified=True)],"scheduled",1440)

    def test_first_recovery_in_same_day(self):
        self.check([self.event(0,"application","verified_mismatch")],"verified_mismatch",10)

    def test_unreviewed_application_does_not_clear_gap(self):
        self.check([self.event(0,"application","verified_mismatch"),
                    self.event(5,"application")],"verified_mismatch",10)

    def test_independent_application_resolves_gap(self):
        self.check([self.event(0,"application","verified_mismatch"),
                    self.event(5,"application",verified=True)],"scheduled",1445)

    def test_inconclusive_review_preserves_gap_and_limits_repetition(self):
        self.check([self.event(0,"application","verified_mismatch"),
                    self.event(10,"review"),self.event(15,"application")],
                   "verified_mismatch",1450)

    def test_assisted_review_cannot_clear_stronger_gap(self):
        self.check([self.event(0,"application","verified_mismatch"),
                    self.event(10,"review","assisted_application")],"verified_mismatch",1450)

    def test_verified_review_resolves_gap(self):
        self.check([self.event(0,"application","help_requested"),
                    self.event(10,"review",verified=True)],"scheduled",4330)

    def test_retention_interval_grows_after_independent_reviews(self):
        self.check([self.event(0,"application",verified=True),
                    self.event(1440,"review",verified=True),
                    self.event(5760,"review",verified=True)],"scheduled",15840)

    def test_same_timestamp_review_follows_application(self):
        self.check([self.event(0,"review",verified=True),
                    self.event(0,"application","verified_mismatch")],"scheduled",4320)

    def test_more_recent_difficulty_retains_stronger_reason(self):
        self.check([self.event(0,"application","verified_mismatch"),
                    self.event(7,"application","help_requested")],"verified_mismatch",17)


if __name__=="__main__":
    unittest.main()
