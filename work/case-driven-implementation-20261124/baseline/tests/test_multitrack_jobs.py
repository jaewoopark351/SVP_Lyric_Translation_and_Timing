"""Exercise selection, review, recovery and publication for related vocal tracks."""

from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from tests import test_general_jobs as general_jobs
from svp_alignment.jobs.manager import JobManager
from svp_alignment.general_pipeline import prepare_song
from svp_alignment.project import read_project
from svp_alignment.verification.lyrics_only import verify_lyrics_only


class MultitrackJobTests(unittest.TestCase):
    setUp = general_jobs.GeneralJobTests.setUp
    tearDown = general_jobs.GeneralJobTests.tearDown

    def make_tracks(self, parallel=False):
        data = general_jobs.synthetic_project()
        group = deepcopy(data['library'][0])
        group['uuid'] = 'tail-song'
        if parallel:
            for note in group['notes']:
                note['uuid'] = 'parallel-' + note['uuid']
        else:
            group['notes'] = [data['library'][0]['notes'].pop()]
        data['library'].append(group)
        track = deepcopy(data['tracks'][0])
        track['name'] = 'Tail / harmony'
        track['mainGroup']['uuid'] = 'tail-main'
        track['mainRef'].update(uuid='tail-main-ref', groupID='tail-main')
        track['groups'][0].update(uuid='tail-ref', groupID=group['uuid'])
        data['tracks'].append(track)
        self.paths[0].write_bytes(json.dumps(data).encode('utf-8') + b'\0')
        self.expected_input_bytes = [path.read_bytes() for path in self.paths]

    def inspect_tracks(self, mode='sequence', **extra):
        result = self.manager.inspect(*self.paths, selection={
            'mode': mode, 'track_indices': [0, 2], **extra})
        self.assertEqual(result['status'], 'READY', result.get('error'))
        return result

    def run_tracks(self, mode='sequence', **extra):
        ready = self.inspect_tracks(mode, **extra)
        with patch('svp_alignment.audio.alignment.align_words', side_effect=general_jobs.deterministic_alignment) as model:
            result = self.manager.run(ready['job_id'])
        self.assertEqual(result['status'], 'REVIEW_READY', result.get('error'))
        model.assert_called_once()
        return result

    def test_inventory_before_selection_and_sequential_full_lifecycle(self):
        self.make_tracks()
        inventory = self.manager.discover_tracks(self.paths[0])
        self.assertEqual([t['track_index'] for t in inventory['vocal_tracks']], [0, 2])
        self.assertEqual([t['note_count'] for t in inventory['vocal_tracks']], [1, 1])
        self.assertTrue(all('start_s' in t and 'end_s' in t for t in inventory['vocal_tracks']))
        review = self.run_tracks()
        self.assertEqual([r['new_lyrics'] for r in review['comparison_rows']], ['cat', 'dog'])
        self.assertEqual([r['track_index'] for r in review['comparison_rows']], [0, 2])
        self.assertTrue(review['summary']['quality_known'])
        self.assertEqual(review['summary']['selected_track_count'], 2)
        self.assertEqual(review['summary']['source_word_count'], 2)
        revised = self.manager.correct_lyrics(review['job_id'], 2, 'CONFIRM',
                                               confirmed=True, expected_revision=0)
        self.assertEqual(revised['comparison_rows'][1]['review_status'], 'USER_CONFIRMED')
        restart = JobManager(root=self.workspace)
        restored = restart.recover(review['job_id'])
        self.assertEqual(restored['status'], 'REVIEW_READY', restored.get('error'))
        self.assertEqual(restored['input_summary']['selection'], review['input_summary']['selection'])
        with patch('svp_alignment.audio.alignment.align_words') as model:
            final = restart.export(review['job_id'])
        model.assert_not_called()
        self.assertEqual(final['status'], 'COMPLETED', final.get('error'))
        self.assertEqual(len(final['files']), 4)
        original = read_project(self.paths[0], uploaded=True)
        output = read_project(final['files'][0], uploaded=True)
        self.assertTrue(verify_lyrics_only(original, output.data, track_indices=[0, 2]))
        recovered = JobManager(root=self.workspace).recover(review['job_id'])
        self.assertEqual(recovered['status'], 'COMPLETED', recovered.get('error'))

    def test_parallel_reuses_source_per_lane_and_edits_only_chosen_lane(self):
        self.make_tracks(parallel=True)
        review = self.run_tracks('parallel')
        self.assertEqual(len(review['comparison_rows']), 4)
        self.assertEqual(len(review['lyric_rows']), 4)
        self.assertEqual(review['summary']['source_word_count'], 2)
        self.assertEqual(review['summary']['placement_word_count'], 4)
        self.assertTrue(review['summary']['quality_known'])
        rows = review['comparison_rows']
        target = next(row for row in rows if row['track_index'] == 2 and row['word_index'] == 0)
        corrected = self.manager.correct_lyrics(review['job_id'], target['note'], 'CONFIRM',
                                                confirmed=True, expected_revision=0)
        confirmed = [row for row in corrected['comparison_rows'] if row['review_status'] == 'USER_CONFIRMED']
        self.assertEqual([(row['track_index'], row['word_index']) for row in confirmed], [(2, 0)])
        final = self.manager.export(review['job_id'])
        self.assertEqual(final['status'], 'COMPLETED', final.get('error'))

    def test_independent_line_scopes_and_global_word_identity(self):
        self.make_tracks()
        self.paths[1].write_text('cat\ndog\n', encoding='utf-8')
        self.expected_input_bytes = [path.read_bytes() for path in self.paths]
        review = self.run_tracks('independent', ranges={'0': [1, 1], '2': [2, 2]})
        self.assertEqual([(r['track_index'], r['word_index'], r['new_lyrics'])
                          for r in review['comparison_rows']], [(0, 0, 'cat'), (2, 1, 'dog')])
        with self.assertRaisesRegex(ValueError, '범위 밖'):
            self.manager.correct_lyrics(review['job_id'], 2, 'WORD_START', word_index=0,
                                        end_note_number=2, expected_revision=0)
        result = self.manager.correct_lyrics(review['job_id'], 2, 'WORD_START', word_index=1,
                                             end_note_number=2, expected_revision=0)
        self.assertEqual(result['draft_revision'], 1)

    def test_selected_subset_preserves_unselected_vocal_lyrics(self):
        self.make_tracks()
        ready = self.manager.inspect(*self.paths, selection={'track_indices': [0], 'mode': 'sequence'})
        self.assertEqual(ready['status'], 'READY', ready.get('error'))
        self.assertEqual(len(ready['input_summary']['unselected_tracks']), 1)
        with patch('svp_alignment.audio.alignment.align_words', side_effect=general_jobs.deterministic_alignment):
            review = self.manager.run(ready['job_id'])
        self.assertEqual(review['status'], 'REVIEW_READY', review.get('error'))
        final = self.manager.export(ready['job_id'])
        self.assertEqual(final['status'], 'COMPLETED', final.get('error'))
        original = read_project(self.paths[0], uploaded=True)
        edited = read_project(final['files'][0], uploaded=True)
        self.assertEqual(original.target_notes(track_index=2), edited.target_notes(track_index=2))

    def test_mutated_persisted_selection_cannot_restore_review_or_export(self):
        self.make_tracks()
        review = self.run_tracks()
        manifest = self.manager.store.job_folder(review['job_id']) / 'manifest.json'
        saved = json.loads(manifest.read_text(encoding='utf-8'))
        saved['input_summary']['selection']['mode'] = 'parallel'
        manifest.write_text(json.dumps(saved), encoding='utf-8')
        restored = JobManager(root=self.workspace).recover(review['job_id'])
        self.assertEqual(restored['status'], 'FAILED')
        self.assertFalse(restored['files'])

    def test_changed_selection_after_ready_fails_before_model(self):
        self.make_tracks()
        ready = self.inspect_tracks()
        job = self.manager._job(ready['job_id'])
        job.input_summary['selection']['track_indices'] = [0]
        with patch('svp_alignment.audio.alignment.align_words') as model:
            failed = self.manager.run(job.job_id)
        model.assert_not_called()
        self.assertEqual(failed['status'], 'FAILED')

    def test_direct_prepare_rejects_changed_placement_policy_before_model(self):
        self.make_tracks()
        ready = self.inspect_tracks()
        summary = deepcopy(ready['input_summary'])
        summary['placement_policy'] = 'word_note_groups_v1'
        with patch('svp_alignment.audio.alignment.align_words') as model:
            with self.assertRaisesRegex(ValueError, '입력'):
                prepare_song(self.paths, summary, self.workspace)
        model.assert_not_called()

    def test_completed_multitrack_contract_cannot_downgrade_to_legacy_validation(self):
        self.make_tracks()
        review = self.run_tracks()
        final = self.manager.export(review['job_id'])
        self.assertEqual(final['status'], 'COMPLETED', final.get('error'))
        manifest = self.manager.store.job_folder(review['job_id']) / 'manifest.json'
        original = json.loads(manifest.read_text(encoding='utf-8'))
        for key in ('operation', 'selection', 'placement_policy', 'mode'):
            with self.subTest(key=key):
                changed = deepcopy(original)
                changed['input_summary'].pop(key)
                manifest.write_text(json.dumps(changed), encoding='utf-8')
                restored = JobManager(root=self.workspace).recover(review['job_id'])
                self.assertEqual(restored['status'], 'FAILED')
                self.assertFalse(restored['files'])
        changed = deepcopy(original)
        for key in ('operation', 'selection', 'placement_policy'):
            changed['input_summary'].pop(key)
        changed['summary'].pop('placement_policy')
        manifest.write_text(json.dumps(changed), encoding='utf-8')
        restored = JobManager(root=self.workspace).recover(review['job_id'])
        self.assertEqual(restored['status'], 'FAILED')
        self.assertFalse(restored['files'])

    def test_invalid_independent_scope_and_audio_track_fail_before_model(self):
        self.make_tracks()
        for selection in ({'mode': 'independent', 'track_indices': [0, 2]},
                          {'mode': 'sequence', 'track_indices': [1]},
                          {'mode': 'sequence', 'track_indices': [0, 0]}):
            result = self.manager.inspect(*self.paths, selection=selection)
            self.assertEqual(result['status'], 'FAILED')


if __name__ == '__main__':
    unittest.main()
