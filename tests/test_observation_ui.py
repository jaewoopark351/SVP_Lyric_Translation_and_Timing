"""Observed contradictions remain visible while review drafts can be saved."""

from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from tests.test_gui_review import review_snapshot
from svp_alignment.ui.callbacks import OUTPUT_COUNT, input_signature, make_callbacks


class ObservationUiTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = review_snapshot()
        self.snapshot['summary'].update(
            export_warning=True, export_blocked=False,
            observation_consistency=dict(
                policy='observed-note-consistency-v1', status='BLOCKING',
                blocking_issues=[dict(code='SYLLABLE_OUTSIDE_NOTE', note_index=1,
                                      word_index=0, source='run', source_text='run',
                                      syllable_id=0, onset_s=3., interval_start_s=1.,
                                      interval_end_s=1.5, gap_s=1.5, margin_s=.55)],
                diagnostics={}))
        self.snapshot.update(stage='검토용 초안 준비 · 가사·음원 대응 확인 필요',
                             error='', files=[],
                             report='# 검토용 초안\n관측 진단: BLOCKING\n전체 가창: NOT_VERIFIED\n')
        for row in self.snapshot['comparison_rows']:
            row.update(old_start_s=1., old_end_s=1.5, new_start_s=1., new_end_s=1.5)
        self.manager = Mock()
        self.manager.session_revision.return_value = 2
        self.manager.current_session_job.return_value = 'review-job'
        self.manager.snapshot.side_effect = lambda _: deepcopy(self.snapshot)
        self.manager.run.side_effect = lambda *args, **kwargs: deepcopy(self.snapshot)
        self.manager.export.side_effect = lambda _: deepcopy(self.snapshot)
        self.manager.recover.side_effect = lambda _: deepcopy(self.snapshot)
        self.callbacks = make_callbacks(self.manager)
        self.request = SimpleNamespace(session_hash='browser-one')
        self.signature = input_signature('a.svp', 'a.txt', 'a.wav')
        self.bound = ('review-job', self.signature, 'a.svp', 'a.txt', 'a.wav', False, False, 100)

    def assert_warning_review_ready(self, rendered):
        self.assertEqual(OUTPUT_COUNT, len(rendered))
        self.assertEqual('review-job', rendered[0])
        self.assertTrue(rendered[11]['interactive'])
        self.assertEqual('검토용 초안 저장 · 경고 포함', rendered[11]['value'])
        self.assertIsNone(rendered[9])
        self.assertEqual(len(self.snapshot['comparison_rows']), len(rendered[6]['data']))
        self.assertEqual(len(self.snapshot['lyric_rows']), len(rendered[7]['data']))
        self.assertEqual(self.snapshot['report'], rendered[8])
        self.assertIn('검토용 초안', rendered[5])
        self.assertIn('NOT_VERIFIED', rendered[5])

    def test_warning_run_and_recovery_enable_save_and_keep_review_tables(self):
        run = self.callbacks['run'](*self.bound, self.request)
        self.assert_warning_review_ready(run)
        recovered = self.callbacks['recover']('review-job', False, False, 100, self.request)
        self.assert_warning_review_ready(recovered)

    def test_incomplete_mock_export_response_keeps_warning_without_download_files(self):
        # Callback rendering does not invent publication when the backend mock
        # still reports REVIEW_READY. Actual bundle publication is tested apart.
        result = self.callbacks['export'](*self.bound, self.request)
        self.assert_warning_review_ready(result)
        self.manager.export.assert_called_once_with('review-job')
        self.assertIn('초안 저장 가능', result[3])
        self.assertIn('TXT', result[3])
        self.assertIn('음표', result[3])

    def test_completed_export_and_recovery_show_all_four_files_and_persistent_warning(self):
        completed = deepcopy(self.snapshot)
        completed.update(status='COMPLETED', stage='검토용 초안 저장 완료',
                         files=['new.svp', 'notes.csv', 'lyrics.csv', 'review.md'])
        self.manager.export.side_effect = lambda _: deepcopy(completed)
        exported = self.callbacks['export'](*self.bound, self.request)
        self.snapshot = completed
        recovered = self.callbacks['recover']('review-job', False, False, 100, self.request)
        for rendered in (exported, recovered):
            self.assertEqual(OUTPUT_COUNT, len(rendered))
            self.assertEqual(completed['files'], rendered[9])
            self.assertEqual(4, len(rendered[9]))
            self.assertFalse(rendered[11]['interactive'])
            self.assertEqual('검토용 초안 저장 · 경고 포함', rendered[11]['value'])
            self.assertIn('검토용 초안 저장 완료', rendered[3])
            self.assertIn('검토용 초안', rendered[5])
            self.assertIn('NOT_VERIFIED', rendered[5])
            self.assertEqual(completed['report'], rendered[8])
            self.assertEqual(len(completed['comparison_rows']), len(rendered[6]['data']))

    def test_warning_draft_supports_selection_correction_and_audio_preview(self):
        selected = self.callbacks['select_correction'](
            *self.bound, self.request, SimpleNamespace(index=(1, 0)))
        self.assertEqual(4, selected[0]['note_number'])
        self.manager.correct_lyrics.return_value = deepcopy(self.snapshot)
        corrected = self.callbacks['apply_correction'](
            *self.bound, selected[0], 'CONFIRM', 0, 1, 4, True, self.request)
        self.assertEqual(OUTPUT_COUNT + 8, len(corrected))
        self.assertTrue(corrected[11]['interactive'])
        self.assertEqual('검토용 초안 저장 · 경고 포함', corrected[11]['value'])
        self.assertEqual(self.snapshot['report'], corrected[8])
        self.assertTrue(corrected[6]['data'])
        self.manager.correct_lyrics.assert_called_once()
        self.manager.preview.return_value = 'a-scoped-preview.wav'
        preview = self.callbacks['preview'](*self.bound[:5], 1., 1.5, self.request)
        self.assertEqual('a-scoped-preview.wav', preview[0])
        self.manager.preview.assert_called_once_with('review-job', 1., 1.5)

    def test_partial_draft_without_an_observation_warning_retains_save_control(self):
        self.snapshot['summary'].update(export_warning=False, export_blocked=False,
                                        observation_consistency=dict(status='PASS'))
        self.snapshot['report'] = '# 부분 초안\n전체 가창: NOT_VERIFIED\n'
        rendered = self.callbacks['run'](*self.bound, self.request)
        self.assertFalse(self.snapshot['summary']['placement_complete'])
        self.assertTrue(rendered[11]['interactive'])
        self.assertEqual('새 결과 저장 · 다운로드 준비', rendered[11]['value'])
        self.assertTrue(rendered[6]['data'])
        self.assertEqual(self.snapshot['report'], rendered[8])
        self.assertIn('부분 초안', rendered[5])


if __name__ == '__main__':
    unittest.main()
