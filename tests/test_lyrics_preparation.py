"""Review missing source lyrics, persist lineage, then use the real job lifecycle."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

from svp_alignment.alignment.source_lyrics import read_text, read_words
from svp_alignment.jobs.lyrics_preparation import LyricsPreparationStore
from svp_alignment.jobs.manager import JobManager
from svp_alignment.ui.callbacks import make_callbacks, OUTPUT_COUNT
from svp_alignment.ui.lyrics_preparation_callbacks import make_lyrics_preparation_callbacks
from svp_alignment.verification.lyrics_review import reviewed_lyrics
from svp_alignment.verification.lyrics_only import verify_lyrics_only
from svp_alignment.project import read_project
from tests.test_general_jobs import synthetic_project, deterministic_alignment


ROOT = Path(__file__).resolve().parents[1]


def recognize(wav, words, workspace, **options):
    if options.get('cancelled') and options['cancelled']():
        raise InterruptedError('cancelled')
    return {'recognized_text': 'cat dog cat', 'recognized_units': [],
            'recognized_language': 'eng', 'duration_s': 4.0,
            'raw_evidence': {}, 'provenance': {'test_only': True}, 'timing_issues': [],
            'status': 'REVIEW_REQUIRED'}


class LyricsPreparationTests(unittest.TestCase):
    def setUp(self):
        base = ROOT / 'work' / 'gui-validation'
        base.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix='lyrics-review-', dir=base)
        self.root = Path(self.temporary.name).resolve()
        source = self.root / '원본 폴더'
        source.mkdir()
        self.paths = (source / '연습.svp', source / '가사.txt', source / '보컬.wav')
        self.paths[0].write_text(json.dumps(synthetic_project()), encoding='utf-8')
        self.paths[1].write_text('cat\n', encoding='utf-8')
        with wave.open(str(self.paths[2]), 'wb') as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(16000)
            stream.writeframes(b'\0\0' * 64000)
        self.original = [path.read_bytes() for path in self.paths]
        self.store = LyricsPreparationStore(self.root, recognizer=recognize)
        self.manager = JobManager(self.root)

    def tearDown(self):
        self.assertEqual(self.original, [path.read_bytes() for path in self.paths])
        self.temporary.cleanup()

    def prepared(self):
        evidence = self.store.prepare('browser', self.paths)
        self.assertEqual('REVIEW_REQUIRED', evidence['status'])
        self.assertEqual('NOT_VERIFIED', evidence['overall'])
        return evidence

    def accepted(self, text='cat dog\n'):
        evidence = self.prepared()
        return self.store.accept('browser', evidence['id'], self.paths, text, confirmed=True)

    def test_candidate_cannot_silently_replace_original_and_requires_confirmation(self):
        evidence = self.prepared()
        self.assertEqual(self.paths, self.store.resolve('browser', self.paths))
        for value in (False, 1, None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, '확인란'):
                self.store.accept('browser', evidence['id'], self.paths, 'cat dog', confirmed=value)
        self.assertFalse(list(self.store.storage.glob('*/accepted-*')))

    def test_repeated_acceptance_is_immutable_and_keeps_original_lineage(self):
        evidence = self.prepared()
        first = self.store.accept('browser', evidence['id'], self.paths, 'cat dog\n', confirmed=True)
        second = self.store.accept('browser', evidence['id'], self.paths, 'cat dog cat\n', confirmed=True)
        self.assertNotEqual(first['path'], second['path'])
        self.assertEqual('cat dog\n', read_text(first['path']))
        effective = self.store.resolve('browser', self.paths)
        self.assertEqual(second['path'], str(effective[1]))
        proof = reviewed_lyrics(effective)
        self.assertEqual(1, proof['original_word_count'])
        self.assertEqual(3, proof['accepted_word_count'])
        self.assertEqual([str(path) for path in self.paths], [item['path'] for item in proof['original_inputs']])
        self.assertEqual('NOT_VERIFIED', proof['overall'])

    def test_cross_session_stale_candidate_and_replaced_input_are_rejected(self):
        first = self.prepared()
        with self.assertRaisesRegex(ValueError, '변경'):
            self.store.accept('different-browser', first['id'], self.paths, 'cat dog', confirmed=True)
        second = self.prepared()
        with self.assertRaisesRegex(ValueError, '변경'):
            self.store.accept('browser', first['id'], self.paths, 'cat dog', confirmed=True)
        alternative = self.root / 'different.txt'
        alternative.write_text('dog', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '변경'):
            self.store.accept('browser', second['id'], (self.paths[0], alternative, self.paths[2]), 'cat dog', confirmed=True)

    def test_editing_or_resetting_detaches_accepted_choice_without_deleting_it(self):
        accepted = self.accepted()
        self.assertTrue(self.store.edit('browser', accepted['preparation_id']))
        self.assertEqual(self.paths, self.store.resolve('browser', self.paths))
        self.assertTrue(Path(accepted['path']).is_file())
        self.store.reset('browser')
        self.assertFalse(self.store.edit('browser', accepted['preparation_id']))

    def test_cancelled_preparation_has_no_accepted_source(self):
        with self.assertRaises(InterruptedError):
            self.store.prepare('browser', self.paths, cancelled=lambda: True)
        self.assertEqual(self.paths, self.store.resolve('browser', self.paths))
        self.assertFalse(list(self.store.storage.glob('*/accepted-*')))

    def test_edit_during_acceptance_cannot_reactivate_stale_reviewed_source(self):
        evidence = self.prepared()
        actual_inputs = self.store._inputs

        def edited_while_hashing(paths):
            self.store.edit('browser', evidence['id'])
            return actual_inputs(paths)

        with patch.object(self.store, '_inputs', side_effect=edited_while_hashing):
            with self.assertRaisesRegex(ValueError, '변경'):
                self.store.accept('browser', evidence['id'], self.paths, 'cat dog', confirmed=True)
        self.assertEqual(self.paths, self.store.resolve('browser', self.paths))

    def test_job_session_change_during_acceptance_cannot_bind_hidden_source(self):
        evidence = self.prepared()
        checks = iter((False, True))
        with self.assertRaises(InterruptedError):
            self.store.accept('browser', evidence['id'], self.paths, 'cat dog', confirmed=True,
                              cancelled=lambda: next(checks))
        self.assertEqual(self.paths, self.store.resolve('browser', self.paths))

    def test_slow_accept_cannot_replace_a_newer_accepted_version(self):
        token = self.prepared()['id']
        entered, release = Event(), Event()
        write = self.store._artifacts.write_accepted

        def slow_first(folder, evidence, paths, original, text, count):
            result = write(folder, evidence, paths, original, text, count)
            if text == 'first':
                entered.set()
                if not release.wait(5):
                    raise TimeoutError('first writer was not released')
            return result

        with patch.object(self.store._artifacts, 'write_accepted', side_effect=slow_first):
            with ThreadPoolExecutor(max_workers=2) as pool:
                old = pool.submit(self.store.accept, 'browser', token, self.paths, 'first', confirmed=True)
                try:
                    self.assertTrue(entered.wait(5))
                    newer = pool.submit(self.store.accept, 'browser', token, self.paths, 'second', confirmed=True)
                    latest = newer.result(timeout=5)
                finally:
                    release.set()
                with self.assertRaisesRegex(ValueError, '변경'):
                    old.result(timeout=5)
        self.assertEqual(latest['path'], self.store.resolve('browser', self.paths)[1])
        texts = {read_text(file) for file in self.store.storage.glob('*/accepted-*/lyrics.txt')}
        self.assertEqual({'first', 'second'}, texts)

    def test_view_changed_during_validation_discards_the_former_accepted_source(self):
        accepted = self.accepted()
        validate = self.store._artifacts.validate_accepted

        def edit_while_validating(paths):
            result = validate(paths)
            self.store.edit('browser', accepted['view_token'], 'new text', browser_view=True)
            return result

        with patch.object(self.store._artifacts, 'validate_accepted', side_effect=edit_while_validating):
            with self.assertRaisesRegex(ValueError, '선택이 변경'):
                self.store.resolve('browser', self.paths)
        self.assertEqual(self.paths, self.store.resolve('browser', self.paths))

    def test_changed_job_revision_at_activation_keeps_prior_accepted_version(self):
        previous = self.accepted('cat')
        revision = self.manager.session_revision('browser')
        self.manager.invalidate_session('browser')
        self.manager.sessions.bind('browser', 'newer-job')
        with self.assertRaises(InterruptedError):
            self.store.accept('browser', previous['view_token'], self.paths, 'dog',
                              confirmed=True, browser_view=True, commit_if_current=lambda:
                              self.manager.invalidate_session('browser', expected_revision=revision))
        self.assertEqual('newer-job', self.manager.current_session_job('browser'))
        self.assertEqual(previous['path'], self.store.resolve('browser', self.paths)[1])

    def test_original_mutation_fails_lineage_validation(self):
        self.accepted()
        self.paths[1].write_text('changed', encoding='utf-8')
        try:
            with self.assertRaisesRegex(ValueError, '입력'):
                self.store.resolve('browser', self.paths)
        finally:
            self.paths[1].write_bytes(self.original[1])

    def test_sidecar_and_preparation_tampering_fail_closed(self):
        accepted = self.accepted()
        effective = (self.paths[0], Path(accepted['path']), self.paths[2])
        for path in (Path(accepted['path']).parent / 'review.json',
                     Path(accepted['preparation_evidence']['path'])):
            before = path.read_bytes()
            path.write_text('{}', encoding='utf-8')
            try:
                with self.assertRaisesRegex(ValueError, '출처 검증 실패'):
                    reviewed_lyrics(effective)
            finally:
                path.write_bytes(before)

    def test_empty_lyrics_cannot_be_accepted(self):
        evidence = self.prepared()
        with self.assertRaises(ValueError):
            self.store.accept('browser', evidence['id'], self.paths, '  \n', confirmed=True)

    def test_ordinary_txt_and_existing_korean_encodings_remain_supported(self):
        self.assertIsNone(reviewed_lyrics(self.paths))
        for encoding in ('utf-8-sig', 'cp949', 'utf-16'):
            path = self.root / (encoding + '.txt')
            path.write_bytes('한글 반복\n한글 반복\n'.encode(encoding))
            self.assertEqual(['한글', '반복', '한글', '반복'], [item['source'] for item in read_words(path)])

    def test_normal_job_preserves_source_and_saves_reviewed_text_lineage(self):
        self.accepted()
        effective = self.store.resolve('browser', self.paths)
        ready = self.manager.inspect(*effective, compare_performance=True)
        self.assertEqual('READY', ready['status'], ready.get('error'))
        self.assertNotIn('compare_performance', ready['input_summary'])
        self.assertEqual(2, ready['input_summary']['word_count'])
        self.assertEqual(1, ready['input_summary']['lyrics_review']['original_word_count'])
        with patch('svp_alignment.audio.alignment.align_words', side_effect=deterministic_alignment):
            review = self.manager.run(ready['job_id'])
        self.assertEqual('REVIEW_READY', review['status'], review.get('error'))
        complete = self.manager.export(ready['job_id'])
        self.assertEqual('COMPLETED', complete['status'], complete.get('error'))
        self.assertEqual(4, len(complete['files']))
        original = read_project(self.paths[0], uploaded=True)
        updated = read_project(complete['files'][0], uploaded=True)
        verify_lyrics_only(original, updated.data)
        restored = JobManager(self.root).recover(ready['job_id'])
        self.assertEqual(complete['input_summary']['lyrics_review'], restored['input_summary']['lyrics_review'])

    def test_ui_uses_reviewed_source_only_after_acceptance_and_resets_when_edited(self):
        request = SimpleNamespace(session_hash='browser')
        ordinary = make_callbacks(self.manager)
        callbacks = make_lyrics_preparation_callbacks(
            self.manager, self.store, lambda *args: self.paths,
            ordinary['reset_view'], ordinary['skip_view'])
        candidate = callbacks['prepare'](*self.paths, 'auto', request, progress=lambda *args, **kw: None)
        self.assertEqual(5 + OUTPUT_COUNT, len(candidate))
        rejected = callbacks['accept'](candidate[0], 'cat dog', False, *self.paths, request)
        self.assertIn('확인란', rejected[4])
        accepted = callbacks['accept'](candidate[0], 'cat dog', True, *self.paths, request)
        self.assertIn('확정한 전곡', accepted[4])
        self.assertNotEqual(self.paths[1], self.store.resolve('browser', self.paths)[1])
        # A browser event retains the preparation version visible at dispatch.
        self.assertNotEqual(candidate[0], accepted[0])
        revision = self.manager.session_revision('browser')
        for token, text in ((candidate[0], 'cat'), (candidate[0], 'cat d'),
                            (accepted[0], 'cat dog')):
            delayed = callbacks['edit'](token, text, request)
            self.assertEqual(ordinary['skip_view'](), delayed[2:])
            self.assertEqual(revision, self.manager.session_revision('browser'))
            self.assertNotEqual(self.paths[1], self.store.resolve('browser', self.paths)[1])
        edited = callbacks['edit'](accepted[0], 'cat', request)
        self.assertEqual(2 + OUTPUT_COUNT, len(edited))
        self.assertFalse(edited[0])
        self.assertEqual(self.paths, self.store.resolve('browser', self.paths))
        # Returning to the previously confirmed spelling is still an edit.
        callbacks['edit'](accepted[0], 'cat dog', request)
        self.assertEqual(self.paths, self.store.resolve('browser', self.paths))

    def test_keystrokes_in_flight_on_either_side_of_confirm_follow_browser_order(self):
        request = SimpleNamespace(session_hash='browser')
        ordinary = make_callbacks(self.manager)
        callbacks = make_lyrics_preparation_callbacks(
            self.manager, self.store, lambda *args: self.paths,
            ordinary['reset_view'], ordinary['skip_view'])
        prepared = callbacks['load_original'](*self.paths, request)
        token = prepared[0]
        callbacks['edit'](f'{token}@10', 'cat d', request)
        accepted = callbacks['accept'](f'{token}@12', 'cat dog', True, *self.paths, request)
        self.assertEqual({'__type__': 'update'}, accepted[1])  # Keep any newer typing on screen.
        self.assertIn('확정한 전곡', accepted[4])
        revision = self.manager.session_revision('browser')
        self.manager.sessions.bind('browser', 'active-job')
        # This keystroke was typed before the click, but arrived later.
        callbacks['edit'](f'{token}@11', 'cat do', request)
        self.assertEqual(revision, self.manager.session_revision('browser'))
        self.assertEqual('active-job', self.manager.current_session_job('browser'))
        self.assertNotEqual(self.paths[1], self.store.resolve('browser', self.paths)[1])
        # This keystroke used the same displayed token after the click, before its response.
        changed = callbacks['edit'](f'{token}@14', 'cat dogs', request)
        self.assertFalse(changed[0])
        self.assertEqual(self.paths, self.store.resolve('browser', self.paths))
        self.assertIsNone(self.manager.current_session_job('browser'))
        callbacks['accept'](f'{token}@13', 'old text', True, *self.paths, request)
        self.assertEqual(self.paths, self.store.resolve('browser', self.paths))
        confirmed = callbacks['accept'](f'{token}@15', 'cat dogs', True, *self.paths, request)
        self.assertIn('확정한 전곡', confirmed[4])
        self.assertEqual('cat dogs', read_text(self.store.resolve('browser', self.paths)[1]))


if __name__ == '__main__':
    unittest.main()
