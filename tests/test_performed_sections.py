"""Whole-line selection from independent recognition, before note placement."""

import json
from pathlib import Path
import unittest
from unittest.mock import patch

from svp_alignment.alignment.performed_sections import select_performed_sections
from svp_alignment.alignment.source_lyrics import parse_words, read_text


class PerformedSectionTests(unittest.TestCase):
    def assert_review(self, source, heard):
        result = select_performed_sections(source, heard)
        self.assertEqual('REVIEW_REQUIRED', result['status'], result)
        self.assertEqual('', result['text'])
        self.assertEqual([], result['source_lines'])
        self.assertEqual([], result['excluded_lines'])
        self.assertTrue(result['reason'])

    def test_complete_recording_preserves_source_text_with_exact_line_numbers(self):
        source = '  Café 온다!\r\n\r\n  두 번    더?\r\n'
        result = select_performed_sections(source, 'CAFE\u0301 온다 두번 더')
        self.assertEqual(('MATCHED', source, [1, 3], []),
                         tuple(result[k] for k in ('status', 'text', 'source_lines', 'excluded_lines')))

    def test_shortened_performance_with_local_asr_errors_keeps_source_verses(self):
        source = ('새벽이 오는 길\n곤란한 내 마음\n\n반짝이던 별을 따라\n함께 노래 부르자!\n\n'
                  '내일은 비가 오겠지\n우산을 가져가자\n\n반짝이던 별을 따라\n함께 노래 부르자!')
        result = select_performed_sections(source, '새벽이 오는 길 골라 낸 마음 반짝이던 별을 따라 함께 노래 부르자')
        self.assertEqual('MATCHED', result['status'], result)
        self.assertEqual([1, 2, 4, 5], result['source_lines'])
        self.assertEqual([7, 8, 10, 11], result['excluded_lines'])
        self.assertEqual(source.split('\n\n내일')[0], result['text'])

    def test_same_chorus_can_be_sung_twice_with_a_middle_verse_omitted(self):
        source = 'First light\n\nSing forever\nCarry on\n\nMidnight breeze\n\nSing forever\nCarry on\n\nAlmost home'
        result = select_performed_sections(source, 'first light sing forever carry on sing forever carry on almost home')
        self.assertEqual('MATCHED', result['status'], result)
        self.assertEqual([1, 3, 4, 8, 9, 11], result['source_lines'])
        self.assertEqual([6], result['excluded_lines'])
        self.assertIn('Carry on\n\nSing forever', result['text'])

    def test_middle_start_and_final_omissions_are_independently_evidenced(self):
        source = 'Empty sky\nBy the water\nEvening chimes\nOpen the gate\nPassing boats'
        result = select_performed_sections(source, 'by the water, open the gate')
        self.assertEqual('MATCHED', result['status'], result)
        self.assertEqual([2, 4], result['source_lines'])
        self.assertEqual([1, 3, 5], result['excluded_lines'])

    def test_specific_words_disambiguate_one_of_two_similar_verses(self):
        source = 'Hold the light\nCarry me home\nHold the night\nCarry me home'
        result = select_performed_sections(source, 'hold the night carry me home')
        self.assertEqual('MATCHED', result['status'], result)
        self.assertEqual([3, 4], result['source_lines'])
        self.assert_review(source, 'hold the right carry me home')

    def test_whole_recognition_includes_unexpected_additions_before_between_and_after(self):
        source = 'Sunlit water\nWinding river\nGolden bridge'
        for heard in ('sunlit water yeah winding river', 'sunlit water go winding river',
                      'wait sunlit water winding river', 'sunlit water winding river hey',
                      'sunlit water winding river golden bridge golden bridge'):
            with self.subTest(heard=heard):
                self.assert_review(source, heard)

    def test_partial_line_and_weak_recognition_do_not_exclude_source(self):
        source = 'A path through the forest\nOver the hill\nWe sing again'
        for heard in ('a path through over the hill we sing again', 'a path', 'only some distant voices', ''):
            with self.subTest(heard=heard):
                self.assert_review(source, heard)
        self.assert_review('Walk home\nSo\nFly high', 'so')

    def test_mismatch_reason_reports_edit_cost_against_normalized_recognition(self):
        result = select_performed_sections('가나다라', '가 나! 마 바')
        self.assertEqual('REVIEW_REQUIRED', result['status'])
        for detail in ('인식문 4자', '비용은 2', '50.0%', '25%'):
            self.assertIn(detail, result['reason'])

    def test_ambiguous_spelling_and_out_of_order_content_require_review(self):
        self.assert_review('푸른 숲 속으로\n푸른숲 속으로\n나비를 따라', '푸른 숲속으로 나비를 따라')
        self.assert_review('Sunlit water\nWinding river', 'winding river sunlit water')

    def test_over_limit_unmatched_input_stays_reviewable(self):
        with patch('svp_alignment.alignment.performed_sections.MAX_COMPARISON_CELLS', 4):
            self.assert_review('a longer line\nsecond line', 'a longer line')

    def test_one_copy_of_a_short_identical_refrain_is_preserved(self):
        result = select_performed_sections('가나다\n가나다', '가나다')
        self.assertEqual('MATCHED', result['status'], result)
        self.assertEqual([1], result['source_lines'])
        self.assertEqual([2], result['excluded_lines'])

    def test_additional_sung_words_stay_for_the_english_acoustic_repeat_detector(self):
        source = 'Spring begins\nA thousand lights\nOpen your eyes'
        heard = 'here we go spring begins a thousand lights a thousand lights open your eyes again'
        self.assert_review(source, heard)
        result = select_performed_sections(source, heard, allow_extra_recognition=True)
        self.assertEqual('MATCHED', result['status'], result)
        self.assertEqual((source, [1, 2, 3], []),
                         (result['text'], result['source_lines'], result['excluded_lines']))
        self.assertIn('추가', result['reason'])

    def test_additional_recognition_cannot_supply_a_missing_printed_line(self):
        source = 'Spring begins\nBy the ocean\nOpen your eyes'
        result = select_performed_sections(source, 'spring begins a thousand lights open your eyes',
                                           allow_extra_recognition=True)
        self.assertEqual('REVIEW_REQUIRED', result['status'], result)
        self.assertEqual('', result['text'])

    def test_voiced_interjections_require_separate_observed_occurrences(self):
        source = 'Beneath the moon\nHo, ho, ho\nHo, ho, ho\nHere is the sun'
        heard = 'hello beneath the moon oh oh oh oh oh oh here is the sun'
        matched = select_performed_sections(source, heard, allow_extra_recognition=True)
        self.assertEqual('MATCHED', matched['status'], matched)
        self.assertEqual([1, 2, 3, 4], matched['source_lines'])
        missing = select_performed_sections(source, heard.replace('oh oh oh oh oh oh', 'oh oh oh oh'),
                                            allow_extra_recognition=True)
        self.assertEqual('REVIEW_REQUIRED', missing['status'], missing)

    def test_saved_train_transcription_supports_printed_hooks_and_flags_coda_count(self):
        root = Path(__file__).resolve().parents[1]
        raw = root / ('work/train-model-comparison-20261127/audio/'
                      'attempt-635c7afb59a44656a2023d1a322cc02b/asr-observations.json')
        original = root / 'work/train-three-edits-validation-20261128/reviewed-three-edits.txt'
        expanded = root / ('outputs/12347272-f49a-41cf-a073-4a2fada4143e/'
                           'Train - Shake Up Christmas 가창 반복 반영.txt')
        if not all(path.is_file() for path in (raw, original, expanded)):
            self.skipTest('Train의 실파일 검증 자료가 이 체크아웃에 없습니다.')
        heard = json.loads(raw.read_text(encoding='utf-8'))['recognized_text']
        for path, count, status in ((original, 326, 'MATCHED'), (expanded, 428, 'REVIEW_REQUIRED')):
            with self.subTest(words=count):
                source = read_text(path)
                self.assertEqual(count, len(parse_words(source)))
                result = select_performed_sections(source, heard, allow_extra_recognition=True)
                self.assertEqual(status, result['status'], result)
                self.assertEqual(source if status == 'MATCHED' else '', result['text'])
                if status == 'REVIEW_REQUIRED':
                    self.assertIn('112행', result['reason'])


if __name__ == '__main__':
    unittest.main()
