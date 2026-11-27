"""Explicit single-track selection retains the full-source MMS recovery path."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from tests import test_general_jobs as general_jobs
from tests import test_multitrack_jobs as multitrack_jobs
from svp_alignment.alignment.general_lyrics import read_words
from svp_alignment.alignment.multitrack import match_tracks
from svp_alignment.audio.model_catalog import MULTILINGUAL_MODEL
from svp_alignment.general_pipeline import prepare_song
from svp_alignment.jobs.processing import inspect_job_inputs
from svp_alignment.project import read_project
from svp_alignment.verification.lyrics_only import verify_lyrics_only
from svp_alignment.verification.multitrack import verify_tracks


class SingleLaneScoreRecoveryTests(unittest.TestCase):
    setUp = general_jobs.GeneralJobTests.setUp
    tearDown = general_jobs.GeneralJobTests.tearDown
    make_tracks = multitrack_jobs.MultitrackJobTests.make_tracks

    def execute(self, selection, *, model=MULTILINGUAL_MODEL, refined=True):
        summary = inspect_job_inputs(self.paths, selection=selection, model_choice=model)
        original_summary = deepcopy(summary)
        captured = {}

        def backend(*args, **kwargs):
            observations, provenance = general_jobs.deterministic_alignment(*args, **kwargs)
            captured['raw'] = observations
            captured['original_raw'] = deepcopy(observations)
            return observations, provenance

        def recovery(wav, words, observations, alignment, notes, provenance, workspace, **kwargs):
            self.assertNotIn('lanes', alignment)
            self.assertEqual(read_words(self.paths[1]), words)
            self.assertEqual(words, alignment['words'])
            document = read_project(self.paths[0], uploaded=True)
            self.assertEqual(document.target_notes(track_indices=summary['selection']['track_indices']),
                             notes)
            self.assertEqual(summary['selection']['lanes'][0]['audio_offset'], kwargs['audio_offset'])
            candidate = deepcopy(observations)
            if refined:
                candidate[0]['p'] = .81
                for char in candidate[0]['chars']:
                    char['p'] = .81
            metadata = dict(deepcopy(provenance), score_recovery=dict(
                policy='synthetic-score-recovery', status='REFINED' if refined else 'UNCHANGED',
                accepted_count=1 if refined else 0, attempts=[]))
            return candidate, metadata

        with patch('svp_alignment.audio.alignment.align_words', side_effect=backend) as inference, \
                patch('svp_alignment.audio.score_recovery.recover_score_observations',
                      side_effect=recovery) as executor, \
                patch('svp_alignment.alignment.multitrack.match_tracks', wraps=match_tracks) as matcher:
            prepared = prepare_song(self.paths, summary, self.workspace)
        inference.assert_called_once()
        self.assertEqual(captured['original_raw'], captured['raw'])
        self.assertEqual(original_summary, summary)
        self.assert_preserved(prepared, summary)
        return prepared, summary, executor, matcher

    def assert_preserved(self, prepared, summary):
        document = read_project(self.paths[0], uploaded=True)
        tracks = summary['selection']['track_indices']
        before = document.target_notes(track_indices=tracks)
        after = document.target_notes(project=prepared.updated, track_indices=tracks)
        self.assertTrue(verify_lyrics_only(document, prepared.updated, track_indices=tracks))
        self.assertEqual(len(before), len(after))
        for first, second in zip(before, after):
            for field in ('locator', 'reference_path', 'onset', 'duration', 'pitch', 'detune'):
                self.assertEqual(first[field], second[field])
        words = read_words(self.paths[1])
        bundle = prepared.review_context['alignment']
        verified = verify_tracks(words, bundle, after, summary['selection'])
        self.assertEqual('PASS', verified['source_accounting'])
        self.assertEqual('PASS', verified['symbol_chains'])
        for lane in bundle['lanes']:
            self.assertEqual([words[index] for index in lane['source_word_indices']],
                             lane['alignment']['words'])
        self.assertEqual(2, prepared.review_context['schema'])
        self.assertEqual(summary['selection'], prepared.review_context['selection'])

    def test_explicit_one_track_full_source_mms_recovers_and_rematches(self):
        for mode in ('sequence', 'parallel'):
            with self.subTest(mode=mode):
                prepared, summary, executor, matcher = self.execute(
                    dict(track_indices=[0], mode=mode))
                executor.assert_called_once()
                self.assertEqual(2, matcher.call_count)
                lane = prepared.review_context['alignment']['lanes'][0]
                self.assertEqual([0, 1], lane['source_word_indices'])
                self.assertEqual([0, 1], lane['global_note_indices'])
                self.assertEqual(.81, lane['alignment']['syllables'][0]['p'])
                self.assertEqual(1, prepared.provenance['score_recovery']['accepted_count'])
                self.assertEqual(MULTILINGUAL_MODEL, summary['model_id'])

    def test_unchanged_single_lane_recovery_does_not_repeat_track_matching(self):
        prepared, _, executor, matcher = self.execute(
            dict(track_indices=[0], mode='sequence'), refined=False)
        executor.assert_called_once()
        self.assertEqual(1, matcher.call_count)
        self.assertEqual('UNCHANGED', prepared.provenance['score_recovery']['status'])

    def test_multiple_parallel_lanes_do_not_call_single_lane_recovery(self):
        self.make_tracks(parallel=True)
        prepared, _, executor, matcher = self.execute(
            dict(track_indices=[0, 2], mode='parallel'))
        executor.assert_not_called()
        self.assertEqual(1, matcher.call_count)
        self.assertEqual(2, len(prepared.review_context['alignment']['lanes']))

    def test_one_sequential_lane_spanning_multiple_tracks_does_not_recover(self):
        self.make_tracks()
        prepared, _, executor, matcher = self.execute(
            dict(track_indices=[0, 2], mode='sequence'))
        executor.assert_not_called()
        self.assertEqual(1, matcher.call_count)
        lanes = prepared.review_context['alignment']['lanes']
        self.assertEqual(1, len(lanes))
        self.assertEqual([0, 2], lanes[0]['track_indices'])

    def test_one_lane_with_a_source_subset_does_not_recover_full_source(self):
        self.paths[1].write_text('cat\ndog\n', encoding='utf-8')
        self.expected_input_bytes = [path.read_bytes() for path in self.paths]
        prepared, summary, executor, matcher = self.execute(
            dict(track_indices=[0], mode='independent', ranges={'0': [1, 1]}))
        executor.assert_not_called()
        self.assertEqual(1, matcher.call_count)
        self.assertEqual(2, summary['word_count'])
        self.assertEqual([0], prepared.review_context['alignment']['lanes'][0]['source_word_indices'])

    def test_non_mms_single_full_source_lane_does_not_call_recovery(self):
        prepared, summary, executor, matcher = self.execute(
            dict(track_indices=[0], mode='sequence'), model='WAV2VEC2_ASR_BASE_960H')
        executor.assert_not_called()
        self.assertEqual(1, matcher.call_count)
        self.assertNotEqual(MULTILINGUAL_MODEL, summary['model_id'])
        self.assertNotIn('score_recovery', prepared.provenance)


if __name__ == '__main__':
    unittest.main()
