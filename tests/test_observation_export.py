"""Save contradictory observations as review drafts without hiding evidence."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch
import wave

from tests import test_general_jobs as general_jobs
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.jobs.manager import JobManager
from svp_alignment.project import BLICK_PER_QUARTER as Q
from svp_alignment.verification.observation_consistency import assessment


def contradictory_assignment(words, spans, notes, audio_offset=0.0):
    """Model an old saved assignment whose observed first attack moved away.

    Source ownership and serialized lyrics remain valid. Only the contradiction
    between an observed attack and its assigned fixed note is introduced, so
    preservation or source-accounting failures cannot satisfy these tests.
    """
    result = match_words_to_notes(words, spans, notes, audio_offset=audio_offset)
    item = result['syllables'][0]
    item['onset'] += 2.0
    item['end'] += 2.0
    return result


def score_rest_observations(*args, **kwargs):
    spans, provenance = general_jobs.deterministic_alignment(*args, **kwargs)
    provenance['audio']['duration'] = 12.0
    for span, start in zip(spans, (4.0, 5.0)):
        duration = .2
        span.update(start=start, end=start + duration)
        for index, char in enumerate(span['chars']):
            char.update(start=start + duration * index / len(span['chars']),
                        end=start + duration * (index + 1) / len(span['chars']))
    return spans, provenance


class ObservationExportTests(unittest.TestCase):
    setUp = general_jobs.GeneralJobTests.setUp
    tearDown = general_jobs.GeneralJobTests.tearDown
    ready = general_jobs.GeneralJobTests.ready
    run_review = general_jobs.GeneralJobTests.run_review

    def blocked_review(self):
        with patch('svp_alignment.general_pipeline.match_words_to_notes',
                   side_effect=contradictory_assignment):
            review = self.run_review()
        self.assertFalse(review['summary']['export_blocked'])
        self.assertTrue(review['summary']['export_warning'])
        self.assertFalse(review['summary']['placement_complete'])
        self.assertEqual('BLOCKING', review['summary']['observation_consistency']['status'])
        self.assertEqual('PASS', review['summary']['preservation'])
        self.assertTrue(review['summary']['quality_known'])
        self.assertTrue(review['comparison_rows'])
        return review

    def partial_review(self):
        def partial(*args, **kwargs):
            spans, provenance = general_jobs.deterministic_alignment(*args, **kwargs)
            spans[-1].update(start=None, end=None, chars=[], status='UNKNOWN',
                             reason='No supported observation')
            return spans, provenance
        ready = self.ready()
        with patch('svp_alignment.audio.alignment.align_words', side_effect=partial):
            review = self.manager.run(ready['job_id'])
        self.assertEqual('REVIEW_READY', review['status'], review.get('error'))
        return review

    def historical_context(self, review):
        """Remove only the derived assessment absent from older v1 drafts."""
        job = self.manager._job(review['job_id'])
        context = self.manager.store.read_context(job)
        self.assertEqual(1, context['schema'])
        context['provenance'].pop('observation_consistency')
        path = self.manager.store.draft_folder(job) / 'review-context.json'
        path.write_text(json.dumps(context, ensure_ascii=False, allow_nan=False, indent=2),
                        encoding='utf-8')
        job.review_context_hash = self.manager.store.context_hash(job)
        job.summary = deepcopy(job.summary)
        job.summary.pop('observation_consistency', None)
        job.summary.pop('export_blocked', None)
        job.summary['provenance'].pop('observation_consistency', None)
        self.manager.store.save_manifest(job)
        return path, path.read_bytes()

    def assert_unpublished(self, manager, snapshot):
        self.assertEqual('REVIEW_READY', snapshot['status'], snapshot.get('error'))
        self.assertFalse(snapshot['files'])
        self.assertTrue(snapshot['comparison_rows'])
        self.assertTrue(snapshot['lyric_rows'])
        self.assertFalse(manager.store.result_folder(snapshot['job_id']).exists())
        self.assertFalse((manager.store.output / ('.publish-' + snapshot['job_id'])).exists())

    def assert_review_draft_saved(self, snapshot):
        self.assertEqual('COMPLETED', snapshot['status'], snapshot.get('error'))
        self.assertEqual(4, len(snapshot['files']))
        self.assertTrue(snapshot['summary']['export_warning'])
        self.assertFalse(snapshot['summary']['export_blocked'])
        self.assertFalse(snapshot['summary']['placement_complete'])
        self.assertEqual('BLOCKING', snapshot['summary']['observation_consistency']['status'])
        self.assertEqual('NOT_VERIFIED', snapshot['summary']['overall'])
        self.assertIn('검토용 초안', snapshot['stage'])
        self.assertIn('검토용 초안', snapshot['report'])
        self.assertNotIn('저장을 보류', snapshot['report'])

    def test_observation_warning_exports_without_changing_existing_draft(self):
        review = self.blocked_review()
        job = self.manager._job(review['job_id'])
        folder = self.manager.store.draft_folder(job)
        original_draft = {path.name: path.read_bytes() for path in folder.iterdir()}
        with patch('svp_alignment.audio.alignment.align_words') as inference:
            exported = self.manager.export(job.job_id)
        inference.assert_not_called()
        self.assert_review_draft_saved(exported)
        self.assertFalse(exported['error'])
        self.assertEqual(review['summary']['observation_consistency'],
                         exported['summary']['observation_consistency'])
        self.assertEqual(original_draft, {path.name: path.read_bytes() for path in folder.iterdir()})

    def test_restart_preserves_warning_and_does_not_rerun_the_model(self):
        review = self.blocked_review()
        restart = JobManager(root=self.workspace)
        with patch('svp_alignment.audio.alignment.align_words') as inference:
            restored = restart.recover(review['job_id'])
            self.assert_unpublished(restart, restored)
            self.assertFalse(restored['summary']['export_blocked'])
            self.assertTrue(restored['summary']['export_warning'])
            exported = restart.export(review['job_id'])
        inference.assert_not_called()
        self.assert_review_draft_saved(exported)
        recovered = JobManager(root=self.workspace).recover(review['job_id'])
        self.assert_review_draft_saved(recovered)
        self.assertEqual(exported['summary'], recovered['summary'])

    def test_forged_summary_pass_is_reassessed_before_review_draft_export(self):
        review = self.blocked_review()
        job = self.manager._job(review['job_id'])
        forged = dict(policy='observed-note-consistency-v1', status='PASS',
                      blocking_issues=[], diagnostics={})
        job.summary = deepcopy(job.summary)
        job.summary.update(export_blocked=False, observation_consistency=deepcopy(forged))
        job.summary['provenance']['observation_consistency'] = deepcopy(forged)
        self.manager.store.save_manifest(job)
        exported = self.manager.export(job.job_id)
        self.assert_review_draft_saved(exported)

    def test_direct_publish_reassesses_even_forged_summary_and_context_provenance(self):
        review = self.blocked_review()
        job = self.manager._job(review['job_id'])
        prepared = job.prepared
        forged = dict(policy='observed-note-consistency-v1', status='PASS',
                      blocking_issues=[], diagnostics={})
        job.summary.update(export_blocked=False, observation_consistency=deepcopy(forged))
        job.summary['provenance']['observation_consistency'] = deepcopy(forged)
        prepared.provenance['observation_consistency'] = deepcopy(forged)
        prepared.review_context['provenance']['observation_consistency'] = deepcopy(forged)
        context_path = self.manager.store.draft_folder(job) / 'review-context.json'
        context_path.write_text(json.dumps(prepared.review_context, ensure_ascii=False,
                                           allow_nan=False, indent=2), encoding='utf-8')
        job.review_context_hash = self.manager.store.context_hash(job)
        self.manager.store.save_manifest(job)
        # These artifacts and their context pass all structural/hash checks.
        self.manager.store.validate_bundle(job, prepared=prepared)
        context = self.manager.store.read_context(job)
        notes = prepared.document.target_notes(project=prepared.updated)
        self.assertEqual('BLOCKING', assessment(context['alignment'], notes)['status'])
        with self.assertRaises(ValueError):
            self.manager.store.publish(job, prepared)
        self.assertFalse(self.manager.store.result_folder(job.job_id).exists())
        self.assertFalse(self.manager.store.output.exists())

    def test_direct_publish_requires_context_even_when_its_hash_is_removed(self):
        review = self.blocked_review()
        job = self.manager._job(review['job_id'])
        job.review_context_hash = ''
        self.manager.store.save_manifest(job)
        # Historical review reading can remain available without publication.
        self.manager.store.validate_bundle(job, prepared=None)
        rows, lyrics, _ = self.manager.store.read_review(job)
        self.assertTrue(rows)
        self.assertTrue(lyrics)
        with self.assertRaises(ValueError):
            self.manager.store.publish(job, prepared=None)
        self.assertFalse(self.manager.store.result_folder(job.job_id).exists())
        self.assertFalse(self.manager.store.output.exists())

    def test_user_confirmation_resolves_only_the_assigned_attack_block(self):
        review = self.blocked_review()
        initial = self.manager.store.read_context(self.manager._job(review['job_id']))
        corrected = self.manager.correct_lyrics(review['job_id'], 1, 'CONFIRM',
                                                confirmed=True, expected_revision=0)
        self.assertEqual('USER_CONFIRMED', corrected['comparison_rows'][0]['review_status'])
        self.assertFalse(corrected['summary']['export_blocked'])
        self.assertEqual('PASS', corrected['summary']['observation_consistency']['status'])
        context = self.manager.store.read_context(self.manager._job(review['job_id']))
        self.assertEqual(initial['alignment']['syllables'], context['alignment']['syllables'])
        with patch('svp_alignment.audio.alignment.align_words') as inference:
            completed = self.manager.export(review['job_id'])
        inference.assert_not_called()
        self.assertEqual('COMPLETED', completed['status'], completed.get('error'))
        self.assertEqual(4, len(completed['files']))

    def test_two_source_heads_in_a_score_rest_remain_warning_in_saved_draft(self):
        project = general_jobs.synthetic_project()
        project['time'].update(startTimeSeconds=0., tempo=[dict(position=0, bpm=120)])
        project['tracks'][0]['groups'][0]['blickOffset'] = 0
        for note, onset in zip(project['library'][0]['notes'], (0, 20 * Q)):
            note.update(onset=onset, duration=Q // 2)
        self.paths[0].write_bytes(json.dumps(project, ensure_ascii=False).encode('utf-8') + b'\0')
        with wave.open(str(self.paths[2]), 'wb') as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(b'\0\0' * (16000 * 12))
        self.expected_input_bytes = [path.read_bytes() for path in self.paths]
        ready = self.ready()
        with patch('svp_alignment.audio.alignment.align_words', side_effect=score_rest_observations):
            review = self.manager.run(ready['job_id'])
        self.assert_unpublished(self.manager, review)
        self.assertTrue(review['summary']['export_warning'])
        self.assertFalse(review['summary']['export_blocked'])
        codes = {issue['code'] for issue in review['summary']['observation_consistency']['blocking_issues']}
        self.assertIn('WORD_HEADS_IN_SCORE_REST', codes)
        self.assertEqual(2, review['summary']['unplaced_words'])
        exported = self.manager.export(review['job_id'])
        self.assert_review_draft_saved(exported)
        self.assertEqual(2, exported['summary']['unplaced_words'])

    def test_partial_draft_without_contradictory_observations_can_still_be_exported(self):
        review = self.partial_review()
        self.assertFalse(review['summary']['placement_complete'])
        self.assertEqual(1, review['summary']['unplaced_words'])
        self.assertFalse(review['summary']['export_blocked'])
        self.assertEqual('PASS', review['summary']['observation_consistency']['status'])
        completed = self.manager.export(review['job_id'])
        self.assertEqual('COMPLETED', completed['status'], completed.get('error'))
        self.assertIn('부분 초안', completed['stage'])
        self.assertEqual(4, len(completed['files']))

    def test_historical_partial_context_recomputes_assessment_and_exports_after_restart(self):
        review = self.partial_review()
        context_path, original_context = self.historical_context(review)
        restart = JobManager(root=self.workspace)
        with patch('svp_alignment.audio.alignment.align_words') as inference:
            restored = restart.recover(review['job_id'])
            self.assertEqual('REVIEW_READY', restored['status'], restored.get('error'))
            self.assertIsNone(restart._job(review['job_id']).prepared)
            completed = restart.export(review['job_id'])
        inference.assert_not_called()
        self.assertEqual('COMPLETED', completed['status'], completed.get('error'))
        self.assertFalse(completed['summary']['placement_complete'])
        self.assertFalse(completed['summary']['export_blocked'])
        self.assertEqual('PASS', completed['summary']['observation_consistency']['status'])
        self.assertEqual(4, len(completed['files']))
        self.assertEqual(original_context, context_path.read_bytes())

    def test_historical_bad_context_gets_new_diagnostic_revision_after_restart(self):
        review = self.blocked_review()
        context_path, original_context = self.historical_context(review)
        restart = JobManager(root=self.workspace)
        with patch('svp_alignment.audio.alignment.align_words') as inference:
            restored = restart.recover(review['job_id'])
            self.assert_unpublished(restart, restored)
            exported = restart.export(review['job_id'])
        inference.assert_not_called()
        self.assert_review_draft_saved(exported)
        self.assertEqual(1, exported['draft_revision'])
        self.assertEqual(original_context, context_path.read_bytes())


if __name__ == '__main__':
    unittest.main()
