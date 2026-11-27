"""Reused observations must not be described as a fresh model execution."""

from types import SimpleNamespace
import unittest

from svp_alignment.jobs.review_summary import summarize_review


class ReviewSummaryTests(unittest.TestCase):
    def summary(self, mode, reused):
        job = SimpleNamespace(input_summary=dict(
            mode=mode, model_choice='auto', model_id='MMS_FA'), draft_revision=0)
        prepared = SimpleNamespace(provenance=dict(cache_reused=reused))
        return summarize_review(job, prepared, [], [])

    def test_general_cache_reuse_is_not_a_new_inference(self):
        result = self.summary('general', True)
        self.assertEqual('CACHED', result['analysis'])
        self.assertEqual('NOT_RUN', result['fresh_analysis'])
        self.assertEqual('NOT_VERIFIED', result['overall'])
        self.assertEqual('NOT_RUN', result['listening'])

    def test_general_fresh_observations_still_record_completed_inference(self):
        result = self.summary('general', False)
        self.assertEqual('FRESH', result['analysis'])
        self.assertEqual('COMPLETED', result['fresh_analysis'])
        self.assertEqual('NOT_VERIFIED', result['overall'])

    def test_historical_cached_analysis_never_becomes_a_fresh_run(self):
        for reused in (True, False):
            with self.subTest(reused=reused):
                result = self.summary('counting_stars', reused)
                self.assertEqual('CACHED', result['analysis'])
                self.assertEqual('NOT_RUN', result['fresh_analysis'])


if __name__ == '__main__':
    unittest.main()
