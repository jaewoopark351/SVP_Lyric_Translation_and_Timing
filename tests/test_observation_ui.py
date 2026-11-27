"""Blocking observations disable publication while keeping review controls usable."""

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
            export_blocked=True,
            observation_consistency=dict(
                policy='observed-note-consistency-v1', status='BLOCKING',
                blocking_issues=[dict(code='SYLLABLE_OUTSIDE_NOTE', note_index=1,
                                      word_index=0, source='run', source_text='run',
                                      syllable_id=0, onset_s=3., interval_start_s=1.,
                                      interval_end_s=1.5, gap_s=1.5, margin_s=.55)],
                diagnostics={}))
        self.snapshot.update(stage='관측과 음표 대응 확인 필요 · 저장 보류',
                             error='발음 관측과 배치된 음표가 맞지 않습니다.', files=[])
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

    def assert_review_visible_without_export(self, rendered):
        self.assertEqual(OUTPUT_COUNT, len(rendered))
        self.assertEqual('review-job', rendered[0])
        self.assertFalse(rendered[11]['interactive'])
        self.assertIsNone(rendered[9])
        self.assertEqual(len(self.snapshot['comparison_rows']), len(rendered[6]['data']))
        self.assertEqual(len(self.snapshot['lyric_rows']), len(rendered[7]['data']))

    def test_blocked_run_and_recovery_disable_save_and_keep_review_tables(self):
        run = self.callbacks['run'](*self.bound, self.request)
        self.assert_review_visible_without_export(run)
        recovered = self.callbacks['recover']('review-job', False, False, 100, self.request)
        self.assert_review_visible_without_export(recovered)

    def test_attempted_export_keeps_the_review_and_explains_the_hold(self):
        result = self.callbacks['export'](*self.bound, self.request)
        self.assert_review_visible_without_export(result)
        self.assertIn('보류', result[3])
        self.assertIn('TXT', result[3])
        self.assertIn('음표', result[3])

    def test_blocked_draft_still_supports_selection_correction_and_audio_preview(self):
        selected = self.callbacks['select_correction'](
            *self.bound, self.request, SimpleNamespace(index=(1, 0)))
        self.assertEqual(4, selected[0]['note_number'])
        self.manager.correct_lyrics.return_value = deepcopy(self.snapshot)
        corrected = self.callbacks['apply_correction'](
            *self.bound, selected[0], 'CONFIRM', 0, 1, 4, True, self.request)
        self.assertEqual(OUTPUT_COUNT + 8, len(corrected))
        self.assertFalse(corrected[11]['interactive'])
        self.assertTrue(corrected[6]['data'])
        self.manager.correct_lyrics.assert_called_once()
        self.manager.preview.return_value = 'a-scoped-preview.wav'
        preview = self.callbacks['preview'](*self.bound[:5], 1., 1.5, self.request)
        self.assertEqual('a-scoped-preview.wav', preview[0])
        self.manager.preview.assert_called_once_with('review-job', 1., 1.5)

    def test_partial_draft_without_an_observation_block_retains_save_control(self):
        self.snapshot['summary'].update(export_blocked=False,
                                        observation_consistency=dict(status='PASS'))
        rendered = self.callbacks['run'](*self.bound, self.request)
        self.assertFalse(self.snapshot['summary']['placement_complete'])
        self.assertTrue(rendered[11]['interactive'])
        self.assertTrue(rendered[6]['data'])


if __name__ == '__main__':
    unittest.main()
