"""Exercise source filtering through placement, recovery and draft publication."""

from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from svp_alignment.audio.model_catalog import MULTILINGUAL_MODEL
from svp_alignment.jobs.manager import JobManager
from tests import test_general_jobs as jobs
from tests import test_multitrack_jobs as tracks


class PerformanceComparisonTests(unittest.TestCase):
    setUp = jobs.GeneralJobTests.setUp
    tearDown = jobs.GeneralJobTests.tearDown

    def write_source(self, text):
        self.paths[1].write_text(text, encoding='utf-8')
        self.expected_input_bytes = [path.read_bytes() for path in self.paths]

    def test_unrecognized_source_stops_before_alignment(self):
        self.write_source('햇살 아래서\n파도를 보며')
        ready = self.manager.inspect(*self.paths, compare_performance=True)
        with patch('svp_alignment.audio.lyrics_recognition.recognize_lyrics', side_effect=jobs.recognize_cat_dog), \
             patch('svp_alignment.audio.alignment.align_words') as align:
            result = self.manager.run(ready['job_id'])
        align.assert_not_called()
        self.assertEqual('FAILED', result['status'])
        self.assertIn('전곡 가사 검토', result['error'])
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
