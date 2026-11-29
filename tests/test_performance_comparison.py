"""Exercise source filtering through placement, recovery and draft publication."""

from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from svp_alignment.audio.model_catalog import MULTILINGUAL_MODEL
from svp_alignment.jobs.manager import JobManager
from svp_alignment.jobs.state import LEGACY_LYRICS_MISMATCH
from tests import test_general_jobs as jobs
from tests import test_multitrack_jobs as tracks


class PerformanceComparisonTests(unittest.TestCase):
    setUp = jobs.GeneralJobTests.setUp
    tearDown = jobs.GeneralJobTests.tearDown

    def write_source(self, text):
        self.paths[1].write_text(text, encoding='utf-8')
        self.expected_input_bytes = [path.read_bytes() for path in self.paths]

    def test_unrecognized_source_requires_review_before_alignment_and_after_recovery(self):
        self.write_source('햇살 아래서\n파도를 보며')
        ready = self.manager.inspect(*self.paths, compare_performance=True)
        job_id = ready['job_id']
        with patch('svp_alignment.audio.lyrics_recognition.recognize_lyrics', side_effect=jobs.recognize_cat_dog), \
             patch('svp_alignment.audio.alignment.align_words') as align:
            result = self.manager.run(job_id)
        align.assert_not_called()
        self.assertEqual('LYRICS_REVIEW_REQUIRED', result['status'])
        self.assertIn('전곡 가사 검토', result['error'])
        self.assertFalse(result['files'])
        self.assertFalse(result['comparison_rows'])
        restored = JobManager(root=self.workspace)
        self.assertEqual(result['status'], restored.recover(job_id)['status'])
        self.assertEqual(result['status'], restored.cancel(job_id)['status'])
        self.assertTrue(Path(restored.preview(job_id, 0, 1)).is_file())
        with self.assertRaisesRegex(ValueError, 'READY'):
            restored.run(job_id)
        with self.assertRaisesRegex(ValueError, '검토 준비'):
            restored.export(job_id)

    def test_legacy_mismatch_recovery_depends_on_unchanged_inputs_and_no_draft(self):
        ready = self.manager.inspect(*self.paths, compare_performance=True)
        job_id = ready['job_id']
        folder = self.manager.store.job_folder(job_id)
        manifest_path = folder / 'manifest.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest.update(status='FAILED', stage='작업 실패', error=LEGACY_LYRICS_MISMATCH)
        manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
        original = manifest_path.read_bytes()
        restored = JobManager(root=self.workspace)
        self.assertEqual('LYRICS_REVIEW_REQUIRED', restored.recover(job_id)['status'])
        self.assertTrue(Path(restored.preview(job_id, 0, 1)).is_file())
        self.assertEqual(original, manifest_path.read_bytes())
        draft = folder / 'draft'
        draft.mkdir()
        self.assertEqual('FAILED', restored.snapshot(job_id)['status'])
        draft.rmdir()
        self.write_source('another song')
        self.assertEqual('FAILED', restored.snapshot(job_id)['status'])
        self.assertEqual(original, manifest_path.read_bytes())

    def test_wrong_recognition_identity_remains_a_failure_even_if_the_lyrics_differ(self):
        self.write_source('햇살 아래서\n파도를 보며')
        ready = self.manager.inspect(*self.paths, compare_performance=True)

        def wrong_wav(*args, **kwargs):
            recognized = jobs.recognize_cat_dog(*args, **kwargs)
            recognized['provenance']['wav_sha256'] = '0' * 64
            return recognized

        with patch('svp_alignment.audio.lyrics_recognition.recognize_lyrics', side_effect=wrong_wav):
            result = self.manager.run(ready['job_id'])
        self.assertEqual('FAILED', result['status'])
        self.assertIn('음원 또는 모델', result['error'])

    def test_cancellation_while_comparing_precedes_lyric_review(self):
        self.write_source('햇살 아래서\n파도를 보며')
        job_id = self.manager.inspect(*self.paths, compare_performance=True)['job_id']

        def cancel_then_return(*args, **kwargs):
            self.manager.cancel(job_id)
            return jobs.recognize_cat_dog(*args, **kwargs)

        with patch('svp_alignment.audio.lyrics_recognition.recognize_lyrics', side_effect=cancel_then_return):
            result = self.manager.run(job_id)
        self.assertEqual('CANCELLED', result['status'])
        self.assertFalse(result['files'])

    def test_selected_words_retain_the_inspected_model_and_survive_local_recovery(self):
        self.write_source('cat\n한국어 생략 구절\ndog')
        ready = self.manager.inspect(*self.paths, compare_performance=True,
                                     selection=dict(mode='sequence', track_indices=[0]))
        self.assertEqual(MULTILINGUAL_MODEL, ready['input_summary']['model_id'])

        def refine(wav, words, spans, alignment, notes, provenance, workspace, **options):
            result = deepcopy(spans)
            result[0]['p'] = .85
            return result, provenance

        with patch('svp_alignment.audio.lyrics_recognition.recognize_lyrics', side_effect=jobs.recognize_cat_dog), \
             patch('svp_alignment.audio.alignment.align_words', side_effect=jobs.deterministic_alignment), \
             patch('svp_alignment.audio.score_recovery.recover_score_observations', side_effect=refine):
            result = self.manager.run(ready['job_id'])
        self.assertEqual('REVIEW_READY', result['status'], result['error'])
        self.assertEqual([0, 4], [row['source_word_index'] for row in result['lyric_rows']])
        self.assertEqual([1, 3], [row['txt_line'] for row in result['lyric_rows']])
        restored = JobManager(root=self.workspace)
        restored.recover(ready['job_id'])
        saved = restored.export(ready['job_id'])
        self.assertEqual('COMPLETED', saved['status'], saved['error'])
        self.assertEqual(0, saved['summary']['unplaced_words'])

    def test_independent_lanes_keep_original_line_ranges_when_a_verse_is_omitted(self):
        tracks.MultitrackJobTests.make_tracks(self)
        self.write_source('cat\nmissing verse\ndog\nunused tail')
        selection = dict(mode='independent', track_indices=[0, 2], ranges={'0': [1, 2], '2': [3, 4]})
        ready = self.manager.inspect(*self.paths, compare_performance=True, selection=selection)
        with patch('svp_alignment.audio.lyrics_recognition.recognize_lyrics', side_effect=jobs.recognize_cat_dog), \
             patch('svp_alignment.audio.alignment.align_words', side_effect=jobs.deterministic_alignment):
            result = self.manager.run(ready['job_id'])
        self.assertEqual('REVIEW_READY', result['status'], result['error'])
        self.assertEqual([('cat', 0), ('dog', 3)],
                         [(row['txt_word'], row['source_word_index']) for row in result['lyric_rows']])
        self.assertEqual(selection['ranges'], result['input_summary']['selection']['ranges'])
        saved = self.manager.export(ready['job_id'])
        self.assertEqual('COMPLETED', saved['status'], saved['error'])

    def test_changed_recognition_cannot_be_published_as_the_reviewed_performance(self):
        ready = self.manager.inspect(*self.paths, compare_performance=True)
        with patch('svp_alignment.audio.lyrics_recognition.recognize_lyrics', side_effect=jobs.recognize_cat_dog), \
             patch('svp_alignment.audio.alignment.align_words', side_effect=jobs.deterministic_alignment):
            result = self.manager.run(ready['job_id'])
        self.assertEqual('REVIEW_READY', result['status'], result['error'])
        sections = result['summary']['provenance']['performed_sections']
        Path(sections['raw_evidence']['path']).write_text('{}', encoding='utf-8')
        saved = self.manager.export(ready['job_id'])
        self.assertNotEqual('COMPLETED', saved['status'])
        self.assertFalse(saved['files'])
