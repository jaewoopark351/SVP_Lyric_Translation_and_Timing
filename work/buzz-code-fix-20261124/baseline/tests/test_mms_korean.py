"""Exact Uroman source spans and actual MMS CTC syllable observations."""

from copy import deepcopy
from types import SimpleNamespace
import unittest
import unicodedata
from unittest.mock import Mock, patch

import numpy as np
from uroman import Uroman

from svp_alignment.alignment.general_lyrics import parse_words, syllable_evidence
from svp_alignment.audio.inference import decode_words
from svp_alignment.audio.alignment import _validate_result
from svp_alignment.audio.mms_normalization import normalization_units, observed_ctc_units
from svp_alignment.audio.model_catalog import MULTILINGUAL_MODEL
from svp_alignment.audio.transcript import normalize_words


class MMSKoreanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.romanizer = Uroman()

    def normalized(self, sources):
        with patch('uroman.Uroman', return_value=self.romanizer):
            return normalize_words(parse_words(' '.join(sources)), MULTILINGUAL_MODEL, 'kor')

    def test_normalized_edges_keep_exact_original_source_and_ascii_ranges(self):
        sources = ['첫눈에', 'DNA가', '별-빛', unicodedata.normalize('NFD', '안녕')]
        words = self.normalized(sources)
        for word in words:
            units = word['normalization_units']
            self.assertTrue(units)
            self.assertEqual(word['normalized'], ''.join(unit['normalized'] for unit in units))
            self.assertEqual(word['source'], ''.join(word['source'][unit['source_start']:unit['source_end']]
                                                   for unit in units))
            for left, right in zip(units, units[1:]):
                self.assertEqual(left['source_end'], right['source_start'])
                self.assertEqual(left['normalized_end'], right['normalized_start'])
        self.assertEqual([0, 3], [unit['source_start'] for unit in words[-1]['normalization_units']])
        self.assertEqual([3, 6], [unit['source_end'] for unit in words[-1]['normalization_units']])

    def test_nonmatching_or_unmappable_edges_have_no_claimed_source_correspondence(self):
        backend = SimpleNamespace(romanize_string=Mock(return_value=[SimpleNamespace(start=0, end=1, txt='wrong')]))
        self.assertEqual([], normalization_units('별', 'byeol', backend, {'lcode': 'kor'}))
        backend.romanize_string.return_value = [SimpleNamespace(start=1, end=2, txt='byeol')]
        self.assertEqual([], normalization_units('별', 'byeol', backend, {}))

    def decoded(self):
        words = self.normalized(['별빛', 'DNA가'])
        labels = ('-',) + tuple('abcdefghijklmnopqrstuvwxyz') + ("'",)
        dictionary = {label: index for index, label in enumerate(labels)}
        path = [0]
        for char in ''.join(word['normalized'] for word in words):
            path.extend((dictionary[char], dictionary[char], 0))
        probabilities = np.linspace(.8, .99, len(path))
        posterior = np.log(np.repeat(((1 - probabilities) / (len(labels) - 1))[:, None], len(labels), axis=1)).astype(np.float32)
        posterior[np.arange(len(path)), path] = np.log(probabilities)
        return words, decode_words(posterior, labels, words, MULTILINGUAL_MODEL, 10.)

    def test_decoder_aggregates_existing_ctc_character_spans_without_interpolation(self):
        words, decoded = self.decoded()
        for original, word in zip(words, decoded):
            self.assertEqual(original['normalized'], ''.join(char['char'] for char in word['chars']))
            self.assertEqual('CTC', word['observation_method'])
            self.assertEqual(word['observed_units'], observed_ctc_units(original, word['chars']))
            for unit in word['observed_units']:
                selected = word['chars'][unit['char_start']:unit['char_end']]
                self.assertEqual((selected[0]['start'], selected[-1]['end']), (unit['start'], unit['end']))
                self.assertEqual(round(sum(char['p'] for char in selected) / len(selected), 6), unit['p'])
                self.assertEqual(unit['normalized'], ''.join(char['char'] for char in selected))

    def test_hangul_evidence_uses_ctc_part_scores_and_measured_boundaries(self):
        words, decoded = self.decoded()
        evidence = syllable_evidence(words, decoded, audio_offset=2.)
        self.assertEqual(['별', '빛', 'D', 'N', 'A', '가'], [item['source_text'] for item in evidence])
        self.assertTrue(all(item['observation_method'] == 'CTC' and item['alignment_unit'] == 'syllable'
                            for item in evidence))
        self.assertTrue(all('CTC 문자 관측' in item['reason'] for item in evidence))
        for item in evidence:
            word = decoded[item['word']]
            chosen, cursor = [], 0
            for unit in word['observed_units']:
                if item['source_start'] <= cursor < item['source_end']:
                    chosen.append(unit)
                cursor += len(unit['text'])
            selected = word['chars'][chosen[0]['char_start']:chosen[-1]['char_end']]
            self.assertEqual((2. + selected[0]['start'], 2. + selected[-1]['end']), (item['onset'], item['end']))
            self.assertEqual(round(sum(char['p'] for char in selected) / len(selected), 6), item['p'])

    def test_broken_normalization_or_changed_character_observations_are_not_accepted(self):
        words, decoded = self.decoded()
        broken = deepcopy(words[0])
        broken['normalization_units'][0]['normalized_end'] += 1
        self.assertEqual([], observed_ctc_units(broken, decoded[0]['chars']))
        changed = deepcopy(decoded[0]['chars'])
        changed[0]['char'] = 'x'
        self.assertEqual([], observed_ctc_units(words[0], changed))
        changed = deepcopy(decoded[0]['chars'])
        changed[0]['p'] = float('nan')
        self.assertEqual([], observed_ctc_units(words[0], changed))

    def test_terminal_ctc_boundary_cannot_round_beyond_actual_wav_duration(self):
        words = [dict(word_index=0, source='AB', normalized='ab')]
        path = [0, 1, 1, 0, 2, 2, 0]
        posterior = np.full((len(path), 3), np.log(.01 / 2), dtype=np.float32)
        posterior[np.arange(len(path)), path] = np.log(.99)
        # WAV durations need not be multiples of the five-decimal display unit.
        duration = .11444761904761904
        decoded = decode_words(posterior, ('-', 'a', 'b'), words, MULTILINGUAL_MODEL, duration)
        self.assertEqual(duration, decoded[0]['end'])
        self.assertEqual(duration, decoded[0]['chars'][-1]['end'])
        self.assertLessEqual(max(char['end'] for char in decoded[0]['chars']), duration)
        _validate_result(dict(signature='terminal', words=decoded, provenance=dict(
            request_signature='terminal', model_id=MULTILINGUAL_MODEL, audio=dict(duration=duration))),
            'terminal', words, MULTILINGUAL_MODEL)


if __name__ == '__main__':
    unittest.main()
