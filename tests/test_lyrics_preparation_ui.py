"""Check review-source event binding and the user's source-change explanation."""

import asyncio
from pathlib import Path
import unittest

from svp_alignment.alignment.lyrics_reconciliation import reconcile_lyrics
from svp_alignment.jobs.manager import JobManager
from svp_alignment.ui.callbacks import OUTPUT_COUNT
from svp_alignment.ui.gradio_app import build_app
from svp_alignment.ui.lyrics_preparation_presentation import candidate_description


ROOT = Path(__file__).resolve().parents[1]


class LyricsPreparationUiTests(unittest.TestCase):
    def test_app_binds_user_text_edits_and_file_replacement_to_review_invalidation(self):
        async def construct():
            return build_app(manager=JobManager(ROOT))

        app = asyncio.run(construct())
        self.addCleanup(app.close, verbose=False)
        components = {block.elem_id: block for block in app.blocks.values()
                      if getattr(block, 'elem_id', None)}
        events = {event.fn.__name__: event for event in app.fns.values()}
        edit = events['edit']
        self.assertFalse(edit.queue)
        self.assertEqual([components['preparation-token'], components['candidate-lyrics']], edit.inputs)
        self.assertFalse(components['preparation-token'].stateful)
        self.assertFalse(components['preparation-token'].visible)
        self.assertEqual(OUTPUT_COUNT + 2, len(edit.outputs))
        self.assertIs(components['candidate-confirmed'], edit.outputs[0])
        self.assertIs(components['preparation-status'], edit.outputs[1])
        dependencies = [event for event in app.config['dependencies'] if event['id'] == edit._id]
        self.assertEqual([(components['candidate-lyrics']._id, 'input')], dependencies[0]['targets'])
        self.assertEqual('always_last', dependencies[0]['trigger_mode'])
        self.assertTrue(dependencies[0]['js'])
        self.assertEqual(dependencies[0]['js'], app.config['dependencies'][events['accept']._id]['js'])
        for kind in ('svp', 'txt', 'wav'):
            for action in ('upload', 'clear'):
                event = events[f'{action}_{kind}']
                self.assertEqual(OUTPUT_COUNT + 10, len(event.outputs))
                self.assertEqual('candidate-lyrics', event.outputs[-4].elem_id)
        for name in ('prepare', 'accept'):
            self.assertEqual('svp-alignment', events[name].concurrency_id)
            self.assertEqual(OUTPUT_COUNT + 5, len(events[name].outputs))
        self.assertFalse(events['original'].queue)

    def test_candidate_explanation_distinguishes_source_changes_and_unmatched_passages(self):
        candidate = reconcile_lyrics('cat dog\n', 'cat dog\nnew words\ncat dog')
        text = candidate_description(candidate)
        for expected in ('검토가 필요한', '원본 2단어', '후보 6단어', '추가 후보',
                         '인식 구간', '확정 전', '보장하지 않습니다'):
            self.assertIn(expected, text)
        for internal in ('raw_evidence', 'C:\\', 'sha256', 'recognized_unit_indices'):
            self.assertNotIn(internal, text)

    def test_empty_recognition_is_zero_word_candidate_without_an_accuracy_claim(self):
        text = candidate_description(reconcile_lyrics('cat dog', '...'))
        self.assertIn('후보 0단어', text)
        self.assertIn('정확성을 보장하지 않습니다', text)


if __name__ == '__main__':
    unittest.main()
