"""Review-draft publication preserves evidence and immutable prior revisions."""

from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from tests import test_general_jobs as general_jobs
from tests import test_multitrack_jobs as multitrack_jobs
from tests.test_observation_export import contradictory_assignment
from svp_alignment.jobs.artifacts import digest_file
from svp_alignment.jobs.manager import JobManager
from svp_alignment.project import read_project
from svp_alignment.verification.general_reporting import markdown
from svp_alignment.verification.lyrics_only import verify_lyrics_only


class ReviewDraftPublicationTests(unittest.TestCase):
    setUp = general_jobs.GeneralJobTests.setUp
    tearDown = general_jobs.GeneralJobTests.tearDown
    ready = general_jobs.GeneralJobTests.ready
    run_review = general_jobs.GeneralJobTests.run_review

    def warning_review(self):
        with patch('svp_alignment.general_pipeline.match_words_to_notes',
                   side_effect=contradictory_assignment):
            return self.run_review()

    def old_hold_report(self, review):
        job = self.manager._job(review['job_id'])
        folder = self.manager.store.draft_folder(job)
        report_path = folder / self.manager.store.names(job)[3]
        job.report = '# 이전 검토 보고서\n가사 대응 문제로 결과 저장을 보류합니다.\n'
        report_path.write_text(job.report, encoding='utf-8', newline='\n')
        job.artifact_hashes[report_path.name] = digest_file(report_path)
        self.manager.store.save_manifest(job)
        return job, folder, {path.name: path.read_bytes() for path in folder.iterdir()}

    def test_old_hold_report_gets_fresh_revision_without_rewriting_prior_files(self):
        review = self.warning_review()
        job, folder, original = self.old_hold_report(review)
        with patch('svp_alignment.audio.alignment.align_words') as inference:
            completed = self.manager.export(job.job_id)
        inference.assert_not_called()
        self.assertEqual('COMPLETED', completed['status'], completed.get('error'))
        self.assertEqual(1, completed['draft_revision'])
        self.assertEqual(original, {path.name: path.read_bytes() for path in folder.iterdir()})
        current = self.manager.store.draft_folder(job)
        self.assertNotEqual(folder, current)
        for name in self.manager.store.names(job)[:3]:
            self.assertEqual(original[name], (current / name).read_bytes(), name)
        self.assertIn('검토용 초안', completed['report'])
        self.assertNotIn('저장을 보류', completed['report'])
        self.assertEqual(review['summary']['observation_consistency'],
                         completed['summary']['observation_consistency'])
        self.assertTrue(completed['summary']['export_warning'])
        self.assertFalse(completed['summary']['placement_complete'])
        recovered = JobManager(root=self.workspace).recover(job.job_id)
        self.assertEqual(completed['summary'], recovered['summary'])
        self.assertEqual(completed['report'], recovered['report'])

    def test_direct_publish_allows_current_warning_but_rejects_report_mismatch(self):
        review = self.warning_review()
        job = self.manager._job(review['job_id'])
        original = job.prepared.report
        job.prepared.report = 'a different report'
        with self.assertRaisesRegex(ValueError, '보고서'):
            self.manager.store.publish(job, job.prepared)
        self.assertFalse(self.manager.store.result_folder(job.job_id).exists())
        job.prepared.report = original
        files = self.manager.store.publish(job, job.prepared)
        self.assertEqual(4, len(files))
        self.assertEqual(original, Path(files[3]).read_text(encoding='utf-8'))
        self.assertIn('BLOCKING', original)
        self.assertIn('검토용 초안', original)

    def test_rehashed_structural_tamper_is_still_a_hard_publication_failure(self):
        review = self.warning_review()
        job = self.manager._job(review['job_id'])
        path = self.manager.store.draft_folder(job) / self.manager.store.names(job)[0]
        project = read_project(path, uploaded=True)
        changed = deepcopy(project.data)
        changed['library'][0]['notes'][0]['pitch'] += 1
        path.write_bytes(json.dumps(changed, ensure_ascii=False).encode('utf-8') + project.suffix)
        job.artifact_hashes[path.name] = digest_file(path)
        self.manager.store.save_manifest(job)
        completed = self.manager.export(job.job_id)
        self.assertEqual('FAILED', completed['status'])
        self.assertFalse(completed['files'])
        self.assertFalse(self.manager.store.result_folder(job.job_id).exists())

    def test_cancel_during_new_revision_write_never_publishes(self):
        review = self.warning_review()
        job, folder, original = self.old_hold_report(review)
        write = self.manager.store.write_draft

        def cancel_after_write(candidate, prepared):
            result = write(candidate, prepared)
            self.manager.cancel(job.job_id)
            return result

        with patch.object(self.manager.store, 'write_draft', side_effect=cancel_after_write):
            cancelled = self.manager.export(job.job_id)
        self.assertEqual('CANCELLED', cancelled['status'], cancelled.get('error'))
        self.assertEqual(0, cancelled['draft_revision'])
        self.assertFalse(cancelled['files'])
        self.assertFalse(self.manager.store.result_folder(job.job_id).exists())
        self.assertEqual(original, {path.name: path.read_bytes() for path in folder.iterdir()})

    def test_text_review_lineage_is_reported_without_claiming_audio_verification(self):
        review = self.run_review()
        summary = deepcopy(review['input_summary'])
        summary['lyrics_review'] = dict(
            original_inputs=[dict(path=str(path), sha256=digest_file(path)) for path in self.paths],
            original_word_count=109, accepted_word_count=188, accepted_sha256='a' * 64,
            candidate_edited=True, confirmed=True, confirmed_at='2026-11-24T12:00:00+09:00',
            confirmation='explicit-text-review', source='ASR candidate + explicit text review',
            preparation_evidence=dict(path='preparation.json', sha256='b' * 64))
        text = markdown(review['comparison_rows'], review['lyric_rows'], summary,
                        review['summary']['provenance'])
        self.assertIn('원본 TXT 109단어', text)
        self.assertIn('확정 TXT 188단어', text)
        self.assertIn('a' * 64, text)
        self.assertIn('b' * 64, text)
        self.assertIn('ASR candidate + explicit text review', text)
        self.assertIn('실제 가창·음절 시각·가사와 음원의 일치가 검증됐다는 뜻이 아닙니다', text)
        self.assertIn('전체 가창 판정은 `NOT_VERIFIED`', text)


class MultitrackReviewDraftTests(unittest.TestCase):
    setUp = general_jobs.GeneralJobTests.setUp
    tearDown = general_jobs.GeneralJobTests.tearDown
    make_tracks = multitrack_jobs.MultitrackJobTests.make_tracks
    inspect_tracks = multitrack_jobs.MultitrackJobTests.inspect_tracks
    run_tracks = multitrack_jobs.MultitrackJobTests.run_tracks

    def test_parallel_warning_saves_all_lanes_with_original_source_and_notes(self):
        self.make_tracks(parallel=True)
        with patch('svp_alignment.alignment.multitrack.match_words_to_notes',
                   side_effect=contradictory_assignment):
            review = self.run_tracks('parallel')
        self.assertTrue(review['summary']['export_warning'])
        with patch('svp_alignment.audio.alignment.align_words') as inference:
            completed = self.manager.export(review['job_id'])
        inference.assert_not_called()
        self.assertEqual('COMPLETED', completed['status'], completed.get('error'))
        self.assertTrue(completed['summary']['export_warning'])
        self.assertFalse(completed['summary']['placement_complete'])
        self.assertEqual([0, 1, 0, 1], [row['source_word_index'] for row in completed['lyric_rows']])
        before = read_project(self.paths[0], uploaded=True)
        after = read_project(completed['files'][0], uploaded=True)
        self.assertTrue(verify_lyrics_only(before, after.data, track_indices=[0, 2]))
        self.assertIn('관측 불일치가 있는 검토용 초안', completed['report'])
        self.assertEqual('BLOCKING', completed['summary']['observation_consistency']['status'])


if __name__ == '__main__':
    unittest.main()
