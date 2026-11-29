"""Check review-source event binding and the user's source-change explanation."""

import asyncio
from functools import partial
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from svp_alignment.alignment.lyrics_reconciliation import reconcile_lyrics
from svp_alignment.jobs.lyrics_preparation import LyricsPreparationStore
from svp_alignment.jobs.manager import JobManager
from svp_alignment.jobs.sessions import SessionRegistry
from svp_alignment.ui.callbacks import OUTPUT_COUNT, input_signature, make_callbacks
from svp_alignment.ui.gradio_app import build_app
from svp_alignment.ui.lyrics_preparation_callbacks import job_lyrics_review_panel, make_lyrics_preparation_callbacks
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
        self.assertEqual([components['preparation-token'], components['candidate-lyrics']], edit.inputs[:2])
        self.assertTrue(edit.inputs[2].stateful)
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
        for name in ('run', 'recover'):
            self.assertEqual([components[k] for k in ('source-inputs', 'lyrics-review', 'preparation-token',
                             'candidate-lyrics', 'candidate-info', 'candidate-confirmed', 'preparation-status')]
                             + [edit.inputs[2]], events[name].outputs[OUTPUT_COUNT:])

    def test_review_result_opens_original_without_confirmation_and_keeps_preview_while_editing(self):
        req = SimpleNamespace(session_hash='browser')
        paths = ('song.svp', 'lyrics.txt', 'vocal.wav')
        snapshot = {'job_id': 'waiting', 'status': 'LYRICS_REVIEW_REQUIRED', 'error': '가창 순서 확인 필요'}
        manager, preparation, originals, restore = Mock(), Mock(), Mock(return_value=paths), Mock()
        manager.session_revision.return_value = 2
        def advance_revision(*args, **kwargs):
            manager.session_revision.return_value += 1
            return True
        manager.invalidate_session.side_effect = advance_revision
        manager.current_session_job.return_value = 'waiting'
        manager.run.return_value = manager.recover.return_value = snapshot
        preparation.prepare.return_value = {'id': 'view', 'original_text': '첫 줄\n마지막 줄'}
        callbacks = make_callbacks(manager, show_lyrics_review=partial(
            job_lyrics_review_panel, preparation, originals, restore))

        result = callbacks['run']('waiting', input_signature(*paths), *paths, False, False, 100, req)
        self.assertEqual((True, True), tuple(setting['open'] for setting in result[OUTPUT_COUNT:OUTPUT_COUNT + 2]))
        self.assertEqual(('view', '첫 줄\n마지막 줄'), result[OUTPUT_COUNT + 2:OUTPUT_COUNT + 4])
        self.assertIs(result[OUTPUT_COUNT + 5], False)
        self.assertEqual('waiting', result[-1])
        self.assertIn('가창 순서 확인 필요', result[3])
        self.assertNotIn('오류 사유', result[3])
        self.assertFalse(result[11]['interactive'])
        self.assertIsNone(result[9])
        self.assertTrue(preparation.prepare.call_args.kwargs['from_txt'])
        self.assertEqual(paths, preparation.prepare.call_args.args[1]())
        originals.assert_called_with(*paths, req)
        restore.assert_not_called()
        preparation.accept.assert_not_called()

        recovered = callbacks['recover']('waiting', False, False, 100, req)
        self.assertEqual(result[OUTPUT_COUNT:], recovered[OUTPUT_COUNT:])
        restore.assert_called_once()
        self.assertEqual(paths, preparation.prepare.call_args.args[1]())
        originals.assert_called_with(None, None, None, req)
        manager.invalidate_session.reset_mock()
        editing = make_lyrics_preparation_callbacks(manager, preparation, originals, callbacks['reset_view'],
                                                    callbacks['skip_view'])
        edited = editing['edit']('view', '가사를 수정', req, recovered[-1])
        self.assertIs(edited[0], False)
        self.assertEqual(callbacks['skip_view'](), edited[2:])
        self.assertTrue(preparation.edit.call_args.kwargs['commit_if_current']())
        manager.invalidate_session.assert_not_called()
        manager.current_session_job.return_value = 'replacement'
        self.assertFalse(preparation.edit.call_args.kwargs['commit_if_current']())
        preparation.accept.assert_not_called()

    def test_new_session_action_during_recovery_preserves_editor_and_skips_stale_outputs(self):
        req = SimpleNamespace(session_hash='browser')
        sessions, manager = SessionRegistry(), Mock()
        manager.session_revision = sessions.revision
        manager.invalidate_session = sessions.invalidate
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        store = LyricsPreparationStore(root)
        paths = tuple(root / f'source.{ext}' for ext in ('svp', 'txt', 'wav'))
        for path in paths:
            path.write_bytes(b'source')
        newer = {}

        def reset_inputs(identity, *, current):
            sessions.invalidate(identity)
            newer.update(store.prepare(identity, paths, from_txt=True))
            return store.reset(identity, current=current)

        show = Mock()
        callbacks = make_callbacks(manager, reset_inputs_if_current=reset_inputs, show_lyrics_review=show)
        result = callbacks['recover']('waiting', False, False, 100, req)
        self.assertTrue(store.current_view(req.session_hash, newer['id']))
        manager.recover.assert_not_called()
        show.assert_not_called()
        self.assertTrue(all(value == {'__type__': 'update'} for value in result))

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
