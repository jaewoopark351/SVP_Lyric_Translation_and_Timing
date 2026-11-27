"""Source review proposes spelling without injecting reference-only repetitions."""

from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from svp_alignment.alignment.lyrics_reconciliation import reconcile_lyrics


class LyricsReconciliationTests(unittest.TestCase):
    def test_reference_line_can_support_more_performance_repeats_than_the_original(self):
        original = 'Silver morning\nSilver morning'
        recognized = 'Silver mornlng. New bridge words. Silver mornlng. Silver mornlng.'
        result = reconcile_lyrics(original, recognized)
        self.assertEqual(3, result['candidate_text'].count('Silver morning'))
        self.assertIn('New bridge words', result['candidate_text'])
        self.assertEqual(2, result['reference_usage'][0]['source_occurrences'])
        self.assertEqual(3, result['reference_usage'][0]['recognized_occurrences'])
        self.assertEqual('REVIEW_REQUIRED', result['status'])
        self.assertEqual('NOT_VERIFIED', result['overall'])

    def test_recognized_order_wins_over_reference_order_and_unrecognized_original_line(self):
        result = reconcile_lyrics('alpha beta\ngamma delta\nnever sung words',
                                  'gamma delta. Unknown bridge. alpha beta. gamma delta.')
        self.assertEqual(['gamma delta', 'Unknown bridge', 'alpha beta', 'gamma delta'],
                         result['candidate_text'].splitlines())
        self.assertNotIn('never sung words', result['candidate_text'])
        unused = next(item for item in result['reference_usage'] if item['source_line_numbers'] == [3])
        self.assertEqual(0, unused['recognized_occurrences'])
        self.assertTrue(result['changes'])

    def test_unmatched_asr_text_is_not_replaced_from_memory_or_an_external_lyric(self):
        recognized = 'unknown verse here. silver morning. Uncertain ending.'
        result = reconcile_lyrics('silver morning', recognized)
        self.assertEqual(recognized, result['recognized_text'])
        self.assertIn('unknown verse here', result['candidate_text'])
        self.assertIn('Uncertain ending', result['candidate_text'])
        self.assertEqual(['ASR_ONLY', 'REFERENCE_LINE', 'ASR_ONLY'],
                         [segment['kind'] for segment in result['segments']])

    def test_line_proposals_do_not_splice_inside_an_unrelated_recognized_word(self):
        result = reconcile_lyrics('world', 'underworld')
        self.assertEqual('underworld', result['candidate_text'])
        self.assertEqual('ASR_ONLY', result['segments'][0]['kind'])

    def test_nfkc_combining_and_case_changes_keep_original_character_ranges(self):
        original = 'Café ＳＫＹ'
        recognized = 'cafe\u0301 sky. Unknown.'
        result = reconcile_lyrics(original, recognized)
        first = result['segments'][0]
        self.assertEqual('Café ＳＫＹ', first['candidate_text'])
        self.assertEqual('cafe\u0301 sky', recognized[first['recognized_source_start']:first['recognized_source_end']])
        self.assertEqual('Unknown', result['segments'][1]['candidate_text'])

    def test_ambiguous_reference_spacing_is_visible_and_not_arbitrarily_selected(self):
        result = reconcile_lyrics('가나 다라\n가나다라', '가나 다라')
        segment = result['segments'][0]
        self.assertEqual(['가나 다라', '가나다라'], segment['reference_variants'])
        self.assertEqual('가나 다라', result['candidate_text'])
        self.assertTrue(segment['review_required'])

    def test_zero_length_units_are_retained_as_evidence_without_timing_fabrication(self):
        units = [dict(text='가', start_time=180., end_time=180.),
                 dict(text='나', start_time=180.2, end_time=180.3),
                 dict(text='다', start_time=180.3, end_time=180.4)]
        original = deepcopy(units)
        result = reconcile_lyrics('가나다', '가나다', recognized_units=units, duration=200.)
        self.assertEqual(original, units)
        self.assertEqual([0], result['invalid_timing_unit_indices'])
        self.assertEqual([0, 1, 2], result['segments'][0]['recognized_unit_indices'])
        self.assertFalse(any(key in result['segments'][0] for key in ('start', 'end', 'onset', 'p')))

    def test_overlapping_raw_units_are_flagged_without_clipping(self):
        units = [dict(text='가', start_time=1., end_time=2.),
                 dict(text='나', start_time=1.8, end_time=2.1),
                 dict(text='다', start_time=2.2, end_time=2.3)]
        result = reconcile_lyrics('가나다', '가나다', recognized_units=units, duration=3.)
        self.assertEqual([0, 1], result['invalid_timing_unit_indices'])
        self.assertEqual(1.8, units[1]['start_time'])

    def test_unit_text_mismatch_carries_no_false_timing_link(self):
        result = reconcile_lyrics('가나다', '가나다',
                                  recognized_units=[dict(text='다른', start_time=1., end_time=2.)])
        self.assertIn('RECOGNIZED_TEXT_AND_UNIT_PATH_DIFFER', result['issues'])
        self.assertEqual([], result['segments'][0]['recognized_unit_indices'])

    def test_empty_recognition_stays_empty_and_does_not_approve_the_original(self):
        result = reconcile_lyrics('provided words', '')
        self.assertEqual('', result['candidate_text'])
        self.assertIn('EMPTY_RECOGNITION', result['issues'])
        self.assertEqual('REVIEW_REQUIRED', result['status'])

    def test_empty_reference_can_show_asr_but_never_claims_reference_support(self):
        result = reconcile_lyrics('', 'Candidate words. More words.')
        self.assertEqual('Candidate words\nMore words', result['candidate_text'])
        self.assertTrue(all(segment['kind'] == 'ASR_ONLY' for segment in result['segments']))

    def test_malformed_or_excessively_large_inputs_are_rejected(self):
        for original, recognized in ((None, 'text'), ('text', [])):
            with self.assertRaises(ValueError):
                reconcile_lyrics(original, recognized)
        for duration in (0., float('nan'), True):
            with self.assertRaises(ValueError):
                reconcile_lyrics('text', 'text', duration=duration)
        with patch('svp_alignment.alignment.lyrics_reconciliation.MAX_COMPARISON_CELLS', 2):
            with self.assertRaisesRegex(ValueError, '비교'):
                reconcile_lyrics('long words', 'long words')

    def test_saved_buzz_recognition_remains_a_review_candidate_not_the_complete_fixture(self):
        fixture = json.loads((Path(__file__).parent / 'fixtures/lyrics_reconciliation_buzz.json').read_text(encoding='utf-8'))
        snapshot = deepcopy(fixture)
        result = reconcile_lyrics(fixture['original_text'], fixture['recognized_text'],
                                  recognized_units=fixture['recognized_units'], duration=fixture['duration_s'])
        self.assertEqual(snapshot, fixture)
        self.assertEqual(418, result['normalized_recognized_character_count'])
        self.assertEqual(64, len(result['invalid_timing_unit_indices']))
        self.assertEqual(4, result['candidate_text'].count('거친 미래라 해도'))
        self.assertIn('허태니라고', result['candidate_text'])
        self.assertIn('길사우네', result['candidate_text'])
        self.assertIn('외로운 길을 함께 걸어가는', result['candidate_text'])
        self.assertNotEqual(fixture['reviewed_text_for_comparison_only'], result['candidate_text'])
        self.assertEqual('REVIEW_REQUIRED', result['status'])
        intervals = [(segment['recognized_first'], segment['recognized_stop']) for segment in result['segments']]
        self.assertEqual(0, intervals[0][0])
        self.assertEqual(418, intervals[-1][1])
        self.assertTrue(all(a[1] == b[0] for a, b in zip(intervals, intervals[1:])))
        self.assertNotIn('걱심\n거친', result['candidate_text'])


if __name__ == '__main__':
    unittest.main()
