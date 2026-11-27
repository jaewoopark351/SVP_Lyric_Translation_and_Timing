"""Korean model input granularity and lossless observation correspondence."""

import unittest
import unicodedata
from copy import deepcopy

from svp_alignment.audio import alignment
from svp_alignment.audio.model_catalog import MULTILINGUAL_MODEL, QWEN_MODEL
from svp_alignment.audio.mms_normalization import observed_ctc_units
from svp_alignment.audio.qwen_inference import map_observations
from svp_alignment.audio.transcript import (
    QWEN_KOREAN_UNITS, normalize_words, qwen_alignment_text,
)


class KoreanObservationTests(unittest.TestCase):
    def test_korean_input_requests_blocks_and_preserves_latin_runs(self):
        words = normalize_words(['첫눈에', 'DNA가', '말해줘!', 'love', "I'm"], QWEN_MODEL)
        self.assertEqual('첫 눈 에 dna 가 말 해 줘 love i\'m',
                         qwen_alignment_text(words, 'Korean'))
        self.assertEqual(['첫눈에', 'DNA가', '말해줘!', 'love', "I'm"],
                         [word['source'] for word in words])

    def test_decomposed_input_is_normalized_only_for_the_model(self):
        source = unicodedata.normalize('NFD', '안녕')
        words = normalize_words([source], QWEN_MODEL)
        self.assertEqual('안 녕', qwen_alignment_text(words, 'Korean'))
        self.assertEqual(source, words[0]['source'])

    def test_other_language_input_keeps_existing_word_boundaries(self):
        words = normalize_words(['hello', '你好', '안녕'], QWEN_MODEL)
        self.assertEqual('hello 你好 안녕', qwen_alignment_text(words, 'English'))

    def test_real_block_units_aggregate_to_exact_source_word_without_chars_or_score(self):
        words = normalize_words(['첫눈에', 'DNA가', '첫눈에'], QWEN_MODEL)
        texts = ['첫', '눈', '에', 'dna', '가', '첫', '눈', '에']
        items = [dict(text=text, start_time=number, end_time=number + .5)
                 for number, text in enumerate(texts)]
        observed = map_observations(words, items, 8)
        alignment._validate_result(dict(signature='korean', words=observed, provenance=dict(
            request_signature='korean', model_id=QWEN_MODEL, audio=dict(duration=8))),
            'korean', words, QWEN_MODEL)
        self.assertEqual([(0, 2.5), (3, 4.5), (5, 7.5)],
                         [(word['start'], word['end']) for word in observed])
        self.assertEqual(['첫', '눈', '에'], [unit['text'] for unit in observed[0]['observed_units']])
        self.assertTrue(all(word['chars'] == [] and word['p'] is None for word in observed))
        self.assertEqual([word['source'] for word in words], [word['source'] for word in observed])

    def test_invalid_block_does_not_get_interpolated(self):
        words = normalize_words(['안녕', 'love'], QWEN_MODEL)
        observed = map_observations(words, [
            dict(text='안', start_time=0, end_time=.3),
            dict(text='녕', start_time=.3, end_time=.3),
            dict(text='love', start_time=.6, end_time=1)], 1)
        self.assertEqual('UNKNOWN', observed[0]['status'])
        self.assertIsNone(observed[0]['start'])
        self.assertEqual([], observed[0]['observed_units'])
        self.assertEqual(.6, observed[1]['start'])

    def test_granularity_is_part_of_request_cache_signature(self):
        self.assertEqual(QWEN_KOREAN_UNITS, alignment.SETTINGS['qwen_korean_units'])

    def test_ctc_cache_rejects_fabricated_syllable_spans_and_normalization(self):
        words = normalize_words(['가'], MULTILINGUAL_MODEL, 'kor')
        chars = [dict(char=char, start=index * .1, end=(index + 1) * .1, p=.8)
                 for index, char in enumerate(words[0]['normalized'])]
        actual = dict(words[0], chars=chars, start=chars[0]['start'], end=chars[-1]['end'],
                      p=.8, observed_units=observed_ctc_units(words[0], chars))
        result = dict(signature='ctc', words=[actual], provenance=dict(
            request_signature='ctc', model_id=MULTILINGUAL_MODEL, audio=dict(duration=1)))
        alignment._validate_result(result, 'ctc', words, MULTILINGUAL_MODEL)
        tampered = deepcopy(result)
        tampered['words'][0]['observed_units'][0]['start'] += .01
        with self.assertRaisesRegex(ValueError, '실제 CTC'):
            alignment._validate_result(tampered, 'ctc', words, MULTILINGUAL_MODEL)
        tampered = deepcopy(result)
        tampered['words'][0]['normalization_units'][0]['source_end'] += 1
        with self.assertRaisesRegex(ValueError, '정규화 문자'):
            alignment._validate_result(tampered, 'ctc', words, MULTILINGUAL_MODEL)


if __name__ == '__main__':
    unittest.main()
