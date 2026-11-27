"""Explain disabled publication and restore ordinary labels after review changes."""

import asyncio
from copy import deepcopy
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('GRADIO_TEMP_DIR', str(ROOT/'work'/'gradio_cache'))
os.environ.setdefault('GRADIO_ANALYTICS_ENABLED', 'False')

from tests.test_gui_review import review_snapshot
from svp_alignment.ui.callbacks import OUTPUT_COUNT, input_signature, make_callbacks
from svp_alignment.ui.gradio_app import build_app


class ExportHoldGuidanceTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = review_snapshot()
        self.snapshot['summary'].update(
            export_blocked=True,
            observation_consistency=dict(status='BLOCKING', blocking_issues=[]))
        self.manager = Mock()
        self.manager.store = SimpleNamespace(root=ROOT)
        self.manager.session_revision.return_value = 2
        self.manager.current_session_job.return_value = 'review-job'
        self.manager.snapshot.side_effect = lambda _: deepcopy(self.snapshot)
        self.manager.run.side_effect = lambda *args, **kwargs: deepcopy(self.snapshot)
        self.manager.recover.side_effect = lambda _: deepcopy(self.snapshot)
        self.callbacks = make_callbacks(self.manager)
        self.request = SimpleNamespace(session_hash='hold-guidance-browser')
        signature = input_signature('a.svp', 'a.txt', 'a.wav')
        self.bound = ('review-job', signature, 'a.svp', 'a.txt', 'a.wav', False, False, 100)

    def test_blocked_run_and_recovery_explain_the_disabled_button(self):
        rendered = [self.callbacks['run'](*self.bound, self.request),
                    self.callbacks['recover']('review-job', False, False, 100, self.request)]
        for outputs in rendered:
            self.assertEqual(19, OUTPUT_COUNT)
            self.assertEqual(OUTPUT_COUNT, len(outputs))
            self.assertEqual('저장 보류 · 가사·음원 대응 확인 필요', outputs[11]['value'])
            self.assertFalse(outputs[11]['interactive'])
            self.assertIsNone(outputs[9])
            self.assertTrue(outputs[6]['data'])

    def test_resolved_block_restores_the_normal_label_for_a_partial_draft(self):
        self.callbacks['run'](*self.bound, self.request)
        self.snapshot['summary'].update(export_blocked=False,
                                        observation_consistency=dict(status='PASS'))
        outputs = self.callbacks['recover']('review-job', False, False, 100, self.request)
        self.assertFalse(self.snapshot['summary']['placement_complete'])
        self.assertEqual(OUTPUT_COUNT, len(outputs))
        self.assertEqual('새 결과 저장 · 다운로드 준비', outputs[11]['value'])
        self.assertTrue(outputs[11]['interactive'])

    def test_replacing_inputs_clears_the_hold_label_but_does_not_enable_export(self):
        self.callbacks['run'](*self.bound, self.request)
        outputs = self.callbacks['reset_view']()
        self.assertEqual(OUTPUT_COUNT, len(outputs))
        self.assertEqual('새 결과 저장 · 다운로드 준비', outputs[11]['value'])
        self.assertFalse(outputs[11]['interactive'])

    def test_save_guidance_distinguishes_partial_drafts_and_explains_txt_replacement(self):
        async def construct():
            return build_app(manager=self.manager)

        app = asyncio.run(construct())
        self.addCleanup(app.close, verbose=False)
        components = {component.elem_id: component for component in app.blocks.values()
                      if getattr(component, 'elem_id', None)}
        button, guidance = components['export'], components['export-guidance']
        self.assertEqual('새 결과 저장 · 다운로드 준비', button.value)
        self.assertFalse(button.interactive)
        self.assertGreater(guidance._id, button._id)
        for text in ('부분 초안으로 저장', '불일치', '저장을 보류', '상단 안내', '단어와 시간 구간',
                     '1번', '전곡 가사', 'TXT로 교체', '입력 검사를 다시 실행'):
            self.assertIn(text, guidance.value)


if __name__ == '__main__':
    unittest.main()
