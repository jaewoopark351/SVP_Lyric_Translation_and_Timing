"""Immutable source-review storage failures cannot change the selected source."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from svp_alignment.jobs.lyrics_preparation import LyricsPreparationStore
from svp_alignment.jobs.lyrics_preparation_artifacts import LyricsPreparationArtifacts
from svp_alignment.verification.lyrics_review import reviewed_lyrics


BASE = Path(__file__).resolve().parents[1] / 'work' / 'gui-validation'


def recognition(*args, **kwargs):
    return dict(recognized_text='Go More', recognized_units=[], duration_s=2.)


class LyricsPreparationArtifactTests(unittest.TestCase):
    def setUp(self):
        BASE.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix='lyrics-artifacts-', dir=BASE)
        self.root = Path(self.temporary.name).resolve()
        self.assertTrue(self.root.is_relative_to(BASE.resolve()))
        source = self.root / '원본 폴더'
        source.mkdir()
        self.paths = tuple(source / name for name in ('연습.svp', '가사.txt', '보컬.wav'))
        # These tests exercise storage/lineage only and never parse audio or SVP.
        for path, value in zip(self.paths, (b'{}', b'Go', b'wave-original')):
            path.write_bytes(value)
        self.original = [path.read_bytes() for path in self.paths]
        self.store = LyricsPreparationStore(self.root, recognizer=recognition)
        self.evidence = self.store.prepare('browser', self.paths)

    def tearDown(self):
        self.assertEqual(self.original, [path.read_bytes() for path in self.paths])
        self.temporary.cleanup()

    def accept(self, text):
        return self.store.accept('browser', self.evidence['id'], self.paths, text, confirmed=True)

    def test_fsync_failure_preserves_previous_version_and_unselected_partial_artifact(self):
        previous = self.accept('Go More')
        old_files = {path: path.read_bytes() for path in Path(previous['path']).parent.iterdir()}
        with patch('svp_alignment.jobs.lyrics_preparation_artifacts.os.fsync',
                   side_effect=OSError('storage interrupted')):
            with self.assertRaisesRegex(OSError, 'storage interrupted'):
                self.accept('Go More Go')
        self.assertEqual(previous['path'], self.store.resolve('browser', self.paths)[1])
        self.assertEqual(old_files, {path: path.read_bytes() for path in old_files})
        versions = list(Path(previous['path']).parent.parent.glob('accepted-*'))
        self.assertEqual(2, len(versions))
        partial, = [folder for folder in versions if folder != Path(previous['path']).parent]
        self.assertTrue((partial / 'lyrics.txt').is_file())
        self.assertFalse((partial / 'review.json').exists())

    def test_cancel_after_durable_write_preserves_both_versions_without_activating_new_one(self):
        previous = self.accept('Go More')
        checks = iter((False, True))
        with self.assertRaises(InterruptedError):
            self.store.accept('browser', self.evidence['id'], self.paths, 'Go More Go',
                              confirmed=True, cancelled=lambda: next(checks))
        self.assertEqual(previous['path'], self.store.resolve('browser', self.paths)[1])
        versions = list(Path(previous['path']).parent.parent.glob('accepted-*'))
        self.assertEqual(2, len(versions))
        for folder in versions:
            proof = reviewed_lyrics((self.paths[0], folder / 'lyrics.txt', self.paths[2]))
            self.assertTrue(proof['confirmed'])
        self.assertEqual('Go More', Path(previous['path']).read_text(encoding='utf-8'))

    def test_candidate_evidence_is_exclusive_and_repeated_creation_cannot_overwrite_it(self):
        artifacts = LyricsPreparationArtifacts(self.root)
        folder = artifacts.storage / self.evidence['id']
        before = (folder / 'preparation.json').read_bytes()
        with self.assertRaises(FileExistsError):
            artifacts.create_preparation(self.evidence['id'])
        with self.assertRaises(FileExistsError):
            artifacts.write_preparation(folder, {'replacement': True})
        self.assertEqual(before, (folder / 'preparation.json').read_bytes())

    def test_selected_source_cannot_fall_back_to_an_ordinary_txt_after_path_change(self):
        self.accept('Go More')
        self.store._sessions['browser']['accepted_path'] = str(self.paths[1])
        with self.assertRaises(ValueError):
            self.store.resolve('browser', self.paths)
        # Ordinary uploads retain their separate, supported verification path.
        self.assertIsNone(reviewed_lyrics(self.paths))


if __name__ == '__main__':
    unittest.main()
