"""Exercise original-TXT review independently of candidate recognition."""

from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from svp_alignment.alignment.source_lyrics import read_text
from svp_alignment.audio.model_catalog import LARGE_ENGLISH_MODEL
from svp_alignment.audio.repeated_stanzas import repeat_request
from svp_alignment.ui.callbacks import make_callbacks
from svp_alignment.ui.lyrics_preparation_callbacks import make_lyrics_preparation_callbacks
from svp_alignment.verification.lyrics_review import reviewed_lyrics
from tests import test_lyrics_preparation as review_tests


class OriginalLyricsEditorTests(unittest.TestCase):
    setUp = review_tests.LyricsPreparationTests.setUp
    tearDown = review_tests.LyricsPreparationTests.tearDown

    def test_loading_and_accepting_preserves_source_and_records_manual_edit(self):
        self.store._recognizer = Mock(side_effect=AssertionError('unexpected ASR'))
        # Match the encodings and line endings supported by a normal TXT upload.
        txt = self.root / '한글.txt'
        txt.write_bytes('한 줄\r\n두 줄\r\n'.encode('cp949'))
        paths = (self.paths[0], txt, self.paths[2])
        evidence = self.store.prepare('browser', paths, from_txt=True)
        self.assertEqual('한 줄\r\n두 줄\r\n', evidence['original_text'])
        self.assertEqual(paths, self.store.resolve('browser', paths))
        displayed = evidence['original_text'].replace('\r\n', '\n')
        same = self.store.accept('browser', evidence['id'], paths, displayed, confirmed=True)
        self.assertFalse(same['candidate_edited'])
        text = '한 줄\r\n다음 줄\r\n'
        accepted = self.store.accept('browser', evidence['id'], paths, text, confirmed=True)
        effective = self.store.resolve('browser', paths)
        self.assertEqual(text, read_text(effective[1]))
        self.assertEqual('uploaded TXT + explicit text review', reviewed_lyrics(effective)['source'])
        self.assertTrue(accepted['candidate_edited'])
        self.assertEqual(evidence['original_text'].encode('cp949'), txt.read_bytes())
        self.store._recognizer.assert_not_called()

    def test_slow_fingerprint_cannot_replace_a_newer_preparation(self):
        fingerprint = self.store._inputs
        newer = {}

        def change_selection_during_hash(paths):
            with patch.object(self.store, '_inputs', side_effect=fingerprint):
                newer.update(self.store.prepare('browser', paths, from_txt=True))
            return fingerprint(paths)

        with patch.object(self.store, '_inputs', side_effect=change_selection_during_hash):
            with self.assertRaises(InterruptedError):
                self.store.prepare('browser', self.paths)
        result = self.store.accept('browser', newer['id'], self.paths, 'cat dog', confirmed=True)
        self.assertEqual('cat dog', read_text(result['path']))

    def test_text_can_be_supplied_by_editing_an_empty_source(self):
        txt = self.root / '빈 가사.txt'
        txt.write_bytes(b'')
        paths = (self.paths[0], txt, self.paths[2])
        evidence = self.store.prepare('browser', paths, from_txt=True)
        with self.assertRaisesRegex(ValueError, '단어'):
            self.store.accept('browser', evidence['id'], paths, '', confirmed=True)
        accepted = self.store.accept('browser', evidence['id'], paths, 'cat dog', confirmed=True)
        self.assertEqual((0, 2), (accepted['original_word_count'], accepted['accepted_word_count']))
        self.assertEqual(b'', txt.read_bytes())

    def test_edited_upload_keeps_the_same_repeat_detection_as_a_plain_txt(self):
        text = 'Fold the red paper cranes\nSend them across the water'
        evidence = self.store.prepare('browser', self.paths, from_txt=True)
        review = self.store.accept('browser', evidence['id'], self.paths, text, confirmed=True)
        plain = dict(paths=self.store.resolve('browser', self.paths), model_id=LARGE_ENGLISH_MODEL)
        self.assertEqual({'repeat_text': text}, repeat_request(plain))
        self.assertEqual(repeat_request(plain), repeat_request(dict(plain, lyrics_review=review)))
        asr = self.store.prepare('browser', self.paths)
        reviewed_asr = self.store.accept('browser', asr['id'], self.paths, text, confirmed=True)
        self.assertEqual({}, repeat_request(dict(plain, lyrics_review=reviewed_asr)))
        self.assertEqual({}, repeat_request(dict(plain, lyrics_review=review, selection={'mode': 'parallel'})))

    def test_failed_reload_detaches_previously_accepted_source(self):
        request = SimpleNamespace(session_hash='browser')
        job_ui = make_callbacks(self.manager)
        resolve = Mock(return_value=self.paths)
        callbacks = make_lyrics_preparation_callbacks(
            self.manager, self.store, resolve, job_ui['reset_view'], job_ui['skip_view'])
        loaded = callbacks['load_original'](*self.paths, request)
        self.assertEqual(read_text(self.paths[1]), loaded[1])
        callbacks['accept'](loaded[0], 'cat dog', True, *self.paths, request)
        saved = Path(self.store.resolve('browser', self.paths)[1])
        self.assertEqual('cat dog', read_text(saved))
        resolve.side_effect = ValueError('missing upload')
        failed = callbacks['load_original'](*self.paths, request)
        self.assertIsNone(failed[0])
        self.assertEqual(self.paths, self.store.resolve('browser', self.paths))
        self.assertEqual('cat dog', read_text(saved))
