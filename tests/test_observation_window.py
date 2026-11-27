"""Sample-exact MMS crops preserve full-source evidence and cache identity."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import numpy as np
import soundfile as sf

from svp_alignment.audio import alignment, worker
from svp_alignment.audio.model_catalog import ENGLISH_MODEL, MULTILINGUAL_MODEL
from svp_alignment.audio.mms_normalization import observed_ctc_units
from svp_alignment.audio.observation_window import (
    OBSERVATION_WINDOW_POLICY, canonical_window, crop_observation_window,
    rebase_ctc_observations, validate_window_result,
)
from svp_alignment.audio.models import digest_file
from svp_alignment.audio.waveform import MODEL_RATE, load_waveform


class ObservationWindowTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[1]
        self.temporary = tempfile.TemporaryDirectory(prefix='observation-window-', dir=self.root / 'work')
        self.workspace = Path(self.temporary.name)
        self.wav = self.workspace / '원본 보컬.wav'
        self.audio = np.linspace(-.5, .5, 32000, dtype=np.float32)
        sf.write(self.wav, self.audio, MODEL_RATE, subtype='FLOAT')
        self.original_bytes = self.wav.read_bytes()
        self.metadata = dict(duration=2., frames=32000, sample_rate=MODEL_RATE,
                             model_sample_rate=MODEL_RATE, channels=1)

    def tearDown(self):
        self.assertEqual(self.original_bytes, self.wav.read_bytes())
        self.temporary.cleanup()

    def test_window_slices_actual_samples_and_preserves_full_source_metadata(self):
        requested = canonical_window(dict(start_s=.10003, end_s=.30001), MULTILINGUAL_MODEL)
        original = deepcopy(self.metadata)
        cropped, descriptor = crop_observation_window(self.audio, self.metadata, requested)
        np.testing.assert_array_equal(self.audio[1600:4801], cropped)
        self.assertEqual(original, self.metadata)
        self.assertEqual(.1, descriptor['applied_offset_s'])
        self.assertEqual((1600, 4801), (descriptor['start_sample'], descriptor['stop_sample']))
        self.assertEqual('original-score-search-window', descriptor['basis'])
        whole, absent = crop_observation_window(self.audio, self.metadata, None)
        self.assertIs(whole, self.audio)
        self.assertIsNone(absent)

    def test_invalid_non_mms_and_empty_sample_windows_are_rejected(self):
        for value in ({'start_s': True, 'end_s': 1}, {'start_s': -1, 'end_s': 1},
                      {'start_s': 1, 'end_s': 1}, {'start_s': 0, 'end_s': float('inf')},
                      {'start_s': 0}, [0, 1]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                canonical_window(value, MULTILINGUAL_MODEL)
        with self.assertRaisesRegex(ValueError, 'MMS'):
            canonical_window(dict(start_s=0, end_s=1), ENGLISH_MODEL)
        for requested in (dict(start_s=3, end_s=4), dict(start_s=.1, end_s=.101)):
            with self.assertRaisesRegex(ValueError, '0.025'):
                crop_observation_window(self.audio, self.metadata, requested)

    def test_rebasing_moves_real_chars_once_and_rebuilds_derived_syllable_ranges(self):
        _, descriptor = crop_observation_window(self.audio, self.metadata, dict(start_s=.50003, end_s=1.))
        word = dict(source='별', normalized='byeo', word_index=0, observation_method='CTC',
                    normalization_units=[dict(source_start=0, source_end=1, normalized_start=0,
                                               normalized_end=4, normalized='byeo')],
                    chars=[dict(char=char, start=.01 + index * .03, end=.03 + index * .03, p=.5 + index * .1)
                           for index, char in enumerate('byeo')], start=.01, end=.12, p=.65)
        word['observed_units'] = observed_ctc_units(word, word['chars'])
        original = deepcopy(word)
        rebased = rebase_ctc_observations([word], descriptor, 2.)[0]
        self.assertEqual(original, word)
        self.assertEqual(.51, rebased['start'])
        self.assertEqual(.62, rebased['end'])
        self.assertEqual([char['p'] for char in word['chars']], [char['p'] for char in rebased['chars']])
        self.assertEqual(observed_ctc_units(rebased, rebased['chars']), rebased['observed_units'])
        self.assertEqual((.51, .62), (rebased['observed_units'][0]['start'], rebased['observed_units'][0]['end']))

    def test_nonrounded_source_endpoint_is_not_exceeded_after_rebasing(self):
        metadata = dict(duration=10339 / 44100, frames=10339, sample_rate=44100,
                        model_sample_rate=MODEL_RATE)
        samples = (10339 * MODEL_RATE + 44100 - 1) // 44100
        _, descriptor = crop_observation_window(np.zeros(samples), metadata, dict(start_s=.1, end_s=5.))
        end = descriptor['duration_s']
        words = [dict(source='a', normalized='a', start=end - .01, end=end,
                      chars=[dict(char='a', start=end - .01, end=end, p=.9)])]
        rebased = rebase_ctc_observations(words, descriptor, metadata['duration'])
        self.assertEqual(metadata['duration'], rebased[0]['end'])
        validate_window_result(dict(words=rebased, provenance=dict(model_id=MULTILINGUAL_MODEL,
            audio=metadata, observation_window=descriptor)), dict(start_s=.1, end_s=5.))

    def test_window_validation_rejects_altered_offsets_and_outside_observations(self):
        requested = dict(start_s=.5, end_s=1.5)
        _, descriptor = crop_observation_window(self.audio, self.metadata, requested)
        result = dict(words=[dict(chars=[dict(start=.6, end=.7)])], provenance=dict(
            model_id=MULTILINGUAL_MODEL, audio=self.metadata, observation_window=descriptor))
        validate_window_result(result, requested)
        changed = deepcopy(result)
        changed['provenance']['observation_window']['applied_offset_s'] += .01
        with self.assertRaisesRegex(ValueError, '오프셋'):
            validate_window_result(changed, requested)
        changed = deepcopy(result)
        changed['words'][0]['chars'][0]['start'] = .49
        with self.assertRaisesRegex(ValueError, '관측 구간 밖'):
            validate_window_result(changed, requested)
        with self.assertRaises(ValueError):
            validate_window_result(result, None)

    def local_decode(self, posterior, labels, words, model_id, duration):
        return [{**word, 'start': .01, 'end': .2, 'p': .9,
                 'chars': [dict(char=char, start=.01 + index * .1, end=.1 + index * .1, p=.9)
                           for index, char in enumerate(word['normalized'])]}
                for word in words]

    def test_worker_uses_real_crop_and_keeps_original_wav_hash_and_duration(self):
        folder = self.workspace / 'attempt-window'
        folder.mkdir()
        requested = dict(start_s=.50003, end_s=1.50001)
        request = dict(wav_path=str(self.wav), wav_sha256=digest_file(self.wav), text_sha256='text',
                       model_id=MULTILINGUAL_MODEL, language='kor', run_id='fixture', signature='window',
                       words=[dict(source='go', normalized='go', word_index=0)], settings={}, versions={},
                       observation_window=requested, observation_window_policy=OBSERVATION_WINDOW_POLICY)
        path = folder / 'request.json'
        path.write_text(json.dumps(request), encoding='utf-8')
        inferred = Mock(return_value=(np.zeros((10, 3)), ('-', 'g', 'o'), 'cpu'))
        with patch.object(worker, 'ensure_model', return_value=self.workspace / 'weights'), \
             patch.object(worker, 'model_digest', return_value='weights-hash'), \
             patch.object(worker, 'infer_emissions', inferred), \
             patch.object(worker, 'decode_words', side_effect=self.local_decode) as decode:
            self.assertEqual(0, worker.main(path))
        original_signal, _ = load_waveform(self.wav)
        np.testing.assert_array_equal(original_signal[8000:24001], inferred.call_args.args[0])
        self.assertEqual(16001 / MODEL_RATE, decode.call_args.args[-1])
        result = json.loads((folder / 'result.json').read_text(encoding='utf-8'))
        self.assertEqual(2., result['provenance']['audio']['duration'])
        self.assertEqual(request['wav_sha256'], result['provenance']['wav_sha256'])
        self.assertEqual(.51, result['words'][0]['start'])
        validate_window_result(result, requested)

    def test_same_window_reuses_cache_changed_window_or_tampered_evidence_recomputes(self):
        requested = []
        owner = self
        class Worker:
            def __init__(self, command, **kwargs):
                path = Path(command[-1])
                requested.append(json.loads(path.read_text(encoding='utf-8')))
                self.pid, self.returncode = 1, worker.main(path)
            def poll(self):
                return self.returncode
            def wait(self, **kwargs):
                return self.returncode
        def normalize(originals, *args):
            return [{**word, 'normalized': word['source'], 'status': 'AUTO', 'reason': ''} for word in originals]
        with patch.object(alignment, 'cached_model', return_value=self.workspace / 'weights'), \
             patch.object(alignment, 'model_digest', return_value='weights-hash'), \
             patch.object(alignment, 'normalize_words', side_effect=normalize), \
             patch.object(alignment, '_worker_command', side_effect=lambda path: ['fake-worker', str(path)]), \
             patch.object(alignment.subprocess, 'Popen', side_effect=Worker), \
             patch.object(worker, 'ensure_model', return_value=self.workspace / 'weights'), \
             patch.object(worker, 'model_digest', return_value='weights-hash'), \
             patch.object(worker, 'infer_emissions', return_value=(np.zeros((10, 3)), ('-', 'g', 'o'), 'cpu')), \
             patch.object(worker, 'decode_words', side_effect=owner.local_decode):
            first_window, second_window = dict(start_s=.5, end_s=1.5), dict(start_s=.6, end_s=1.5)
            _, first = alignment.align_words(self.wav, ['go'], self.workspace,
                model_choice=MULTILINGUAL_MODEL, observation_window=first_window)
            _, same = alignment.align_words(self.wav, ['go'], self.workspace,
                model_choice=MULTILINGUAL_MODEL, observation_window=first_window)
            _, changed = alignment.align_words(self.wav, ['go'], self.workspace,
                model_choice=MULTILINGUAL_MODEL, observation_window=second_window)
            cache = self.workspace / 'audio' / 'result.json'
            damaged = json.loads(cache.read_text(encoding='utf-8'))
            damaged['provenance']['observation_window']['applied_offset_s'] += .1
            cache.write_text(json.dumps(damaged), encoding='utf-8')
            _, restored = alignment.align_words(self.wav, ['go'], self.workspace,
                model_choice=MULTILINGUAL_MODEL, observation_window=second_window)
        self.assertFalse(first['cache_reused'])
        self.assertTrue(same['cache_reused'])
        self.assertFalse(changed['cache_reused'])
        self.assertFalse(restored['cache_reused'])
        self.assertEqual(3, len(requested))
        self.assertNotEqual(requested[0]['signature'], requested[1]['signature'])
        self.assertEqual(requested[1]['signature'], requested[2]['signature'])
        self.assertEqual(OBSERVATION_WINDOW_POLICY, requested[0]['observation_window_policy'])


if __name__ == '__main__':
    unittest.main()
