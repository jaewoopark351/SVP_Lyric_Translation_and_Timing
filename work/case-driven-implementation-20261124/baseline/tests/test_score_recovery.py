"""Bounded worker orchestration leaves full observations and input files intact."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from svp_alignment.audio.model_catalog import MULTILINGUAL_MODEL
from svp_alignment.audio.models import ROOT, digest_file
from svp_alignment.audio.score_recovery import recover_score_observations
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.alignment.score_recovery_plan import plan_recoveries
from tests.test_score_recovery_plan import make_case, measured


class ScoreRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='score-recovery-test-', dir=ROOT / 'work')
        self.addCleanup(self.temporary.cleanup)
        self.workspace = Path(self.temporary.name).resolve()
        self.assertTrue(self.workspace.is_relative_to((ROOT / 'work').resolve()))
        (self.workspace / 'audio').mkdir()
        self.full = self.workspace / 'audio/result.json'
        self.full.write_bytes(b'original full acoustic observation cache')
        self.full_hash = digest_file(self.full)
        self.words, self.observed, self.notes, self.alignment = make_case()
        self.provenance = dict(model_id=MULTILINGUAL_MODEL, model_sha256='model', wav_sha256='wave',
                               request_signature='full-sig', cache_reused=True, audio=dict(duration=60.))

    def run_recovery(self, **kwargs):
        return recover_score_observations('input.wav', self.words, self.observed, self.alignment,
                                          self.notes, self.provenance, self.workspace, **kwargs)

    def worker(self, cached=False, offset=0., progress_events=False):
        def align(wav, words, workspace, **kwargs):
            if progress_events:
                for fraction in (0., .8, .2, 1.):
                    kwargs['progress']('local worker', fraction)
            result = [dict(measured(word, self.notes[word['word_index']]['start_s'] - offset, p=.9),
                           word_index=i) for i, word in enumerate(words)]
            folder = Path(workspace) / 'audio'
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'result.json').write_text(json.dumps(result), encoding='utf-8')
            attempt = folder / 'attempt-local'
            attempt.mkdir(exist_ok=True)
            (attempt / 'request.json').write_text(json.dumps(dict(signature='local-sig')), encoding='utf-8')
            provenance = dict(self.provenance, cache_reused=cached, request_signature='local-sig')
            return result, provenance
        return align

    def test_success_restores_global_indices_and_keeps_full_cache_and_outside_raw_exact(self):
        original = deepcopy((self.words, self.observed, self.alignment, self.notes, self.provenance))
        with patch('svp_alignment.audio.score_recovery.align_words', side_effect=self.worker()) as align:
            refined, provenance = self.run_recovery()
        self.assertEqual(1, align.call_count)
        self.assertEqual([20, 21, 22], [refined[i]['word_index'] for i in (20, 21, 22)])
        self.assertEqual(21., refined[21]['start'])
        for i in range(len(self.words)):
            if i not in (20, 21, 22):
                self.assertEqual(self.observed[i], refined[i])
        self.assertEqual(original, (self.words, self.observed, self.alignment, self.notes, self.provenance))
        self.assertEqual(self.full_hash, digest_file(self.full))
        recovery = provenance['score_recovery']
        self.assertEqual('REFINED', recovery['status'])
        self.assertEqual(1, recovery['accepted_count'])
        attempt = recovery['attempts'][0]
        self.assertEqual('ACCEPTED', attempt['status'])
        self.assertEqual('local-sig', attempt['request_signature'])
        for evidence in [attempt['local_result'], *attempt['local_requests'], recovery['full_result']]:
            self.assertEqual(evidence['sha256'], digest_file(Path(evidence['path'])))
        self.assertFalse(provenance['cache_reused'])
        self.assertTrue(provenance['full_observation_cache_reused'])
        self.assertTrue(recovery['local_fresh_inference_completed'])
        self.assertEqual('NOT_VERIFIED', provenance['overall'])

    def test_nonzero_audio_offset_uses_original_wav_seconds_once(self):
        offset = 7.5
        self.words, self.observed, self.notes, self.alignment = make_case(offset)
        with patch('svp_alignment.audio.score_recovery.align_words', side_effect=self.worker(offset=offset)) as align:
            refined, provenance = self.run_recovery(audio_offset=offset)
        self.assertAlmostEqual(19.8, align.call_args.kwargs['observation_window']['start_s'])
        self.assertAlmostEqual(22.6, align.call_args.kwargs['observation_window']['end_s'])
        self.assertEqual(21., refined[21]['start'])
        self.assertEqual(1, provenance['score_recovery']['accepted_count'])

    def test_same_line_normal_observation_is_not_replaced_and_repeat_needs_no_worker(self):
        self.observed[20] = measured(self.words[20], 20., p=.8)
        self.alignment = match_words_to_notes(self.words, self.observed, self.notes)
        with patch('svp_alignment.audio.score_recovery.align_words', side_effect=self.worker()):
            refined, provenance = self.run_recovery()
        self.assertEqual(self.observed[20], refined[20])
        self.assertEqual([21, 22], provenance['score_recovery']['attempts'][0]['plan']['suspect_indices'])
        rematched = match_words_to_notes(self.words, refined, self.notes)
        with patch('svp_alignment.audio.score_recovery.align_words') as align:
            repeated, metadata = recover_score_observations(
                'input.wav', self.words, refined, rematched, self.notes, self.provenance, self.workspace)
        align.assert_not_called()
        self.assertEqual(refined, repeated)
        self.assertEqual(0, metadata['score_recovery']['accepted_count'])

    def test_failed_worker_keeps_observations_and_completed_full_cache_metadata(self):
        with patch('svp_alignment.audio.score_recovery.align_words', side_effect=RuntimeError('worker failed')):
            refined, provenance = self.run_recovery()
        self.assertEqual(self.observed, refined)
        self.assertEqual(self.full_hash, digest_file(self.full))
        self.assertTrue(provenance['cache_reused'])
        recovery = provenance['score_recovery']
        self.assertEqual('UNCHANGED', recovery['status'])
        self.assertEqual('ERROR', recovery['attempts'][0]['status'])
        self.assertFalse(recovery['attempts'][0]['inference_completed'])
        self.assertTrue(recovery['local_fresh_inference_attempted'])
        self.assertFalse(recovery['local_fresh_inference_completed'])

    def test_cancel_callback_and_worker_interruption_propagate(self):
        with patch('svp_alignment.audio.score_recovery.align_words') as align:
            with self.assertRaises(InterruptedError):
                self.run_recovery(cancelled=lambda: True)
            align.assert_not_called()
        with patch('svp_alignment.audio.score_recovery.align_words', side_effect=InterruptedError('cancelled')):
            with self.assertRaises(InterruptedError):
                self.run_recovery()
        self.assertEqual(self.full_hash, digest_file(self.full))

    def test_ineligible_or_non_mms_input_does_not_launch_a_worker(self):
        for model, incomplete in (('Qwen/word-observer', False), (MULTILINGUAL_MODEL, True)):
            with self.subTest(model=model):
                self.provenance['model_id'] = model
                if incomplete:
                    self.alignment['unplaced'][19] = 'missing'
                with patch('svp_alignment.audio.score_recovery.align_words') as align:
                    refined, provenance = self.run_recovery()
                align.assert_not_called()
                self.assertEqual(self.observed, refined)
                self.assertTrue(provenance['cache_reused'])
                self.assertEqual(0, provenance['score_recovery']['accepted_count'])

    def test_cache_aggregation_uses_successfully_returned_local_results(self):
        for full_cached, local_cached, expected in ((True, True, True), (True, False, False),
                                                    (False, True, False), (False, False, False)):
            with self.subTest(full_cached=full_cached, local_cached=local_cached):
                self.provenance['cache_reused'] = full_cached
                with patch('svp_alignment.audio.score_recovery.align_words', side_effect=self.worker(local_cached)):
                    _, provenance = self.run_recovery()
                self.assertEqual(expected, provenance['cache_reused'])
                self.assertEqual(full_cached, provenance['full_observation_cache_reused'])
                self.assertEqual(not local_cached, provenance['score_recovery']['local_fresh_inference_completed'])

    def test_attempt_and_total_duration_limits_and_monotonic_progress(self):
        base = plan_recoveries(self.words, self.observed, self.alignment, self.notes)[0]
        for window_duration, expected_count in ((2.8, 4), (20., 3)):
            with self.subTest(window_duration=window_duration):
                plans = [dict(deepcopy(base), window=dict(start_s=19.8, end_s=19.8 + window_duration))
                         for _ in range(6)]
                events = []
                with patch('svp_alignment.audio.score_recovery.plan_recoveries', return_value=plans), \
                        patch('svp_alignment.audio.score_recovery.align_words',
                              side_effect=self.worker(progress_events=True)) as align, \
                        patch('svp_alignment.audio.score_recovery.evaluate_recovery',
                              return_value=dict(accepted=False, reasons=['synthetic rejection'])):
                    _, provenance = self.run_recovery(progress=lambda label, fraction: events.append(fraction))
                self.assertEqual(expected_count, align.call_count)
                self.assertEqual(sorted(events), events)
                recovery = provenance['score_recovery']
                self.assertTrue(recovery['limit_reached'])
                self.assertLessEqual(recovery['total_requested_duration_s'], 60.)

    def test_wrong_model_or_wav_and_unsafe_path_cannot_publish_a_candidate(self):
        good_worker = self.worker()

        def wrong_worker(*args, **kwargs):
            result, provenance = good_worker(*args, **kwargs)
            provenance['wav_sha256'] = 'other'
            return result, provenance

        with patch('svp_alignment.audio.score_recovery.align_words', side_effect=wrong_worker):
            refined, provenance = self.run_recovery()
        self.assertEqual(self.observed, refined)
        self.assertEqual('ERROR', provenance['score_recovery']['attempts'][0]['status'])
        with patch('svp_alignment.audio.score_recovery.align_words') as align:
            with self.assertRaises(ValueError):
                recover_score_observations('input.wav', self.words, self.observed, self.alignment,
                                          self.notes, self.provenance, ROOT / 'outputs')
            align.assert_not_called()


if __name__ == '__main__':
    unittest.main()
