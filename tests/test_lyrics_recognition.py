"""The review adapter reuses worker resources and retains raw full-WAV evidence."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from svp_alignment.audio.lyrics_recognition import recognize_lyrics
from svp_alignment.audio.model_catalog import HEAVY_MODEL
from svp_alignment.audio.models import ROOT, digest_file


class LyricsRecognitionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='lyrics-recognition-test-', dir=ROOT / 'work')
        self.addCleanup(self.temporary.cleanup)
        self.workspace = Path(self.temporary.name).resolve()
        self.assertTrue(self.workspace.is_relative_to((ROOT / 'work').resolve()))
        self.wav = self.workspace / 'reference.wav'
        self.wav.write_bytes(b'immutable original WAV bytes; worker mocked')
        self.words = [dict(source='가나다', word_index=0, line=1, column=1)]
        self.units = [dict(text='가', start_time=180., end_time=180.),
                      dict(text='나', start_time=180.2, end_time=180.3),
                      dict(text='다', start_time=180.3, end_time=180.4)]
        self.raw = dict(source='official-qwen-asr-returned-items-before-reference-mapping',
                        duration=200., language='Korean', recognized_language='Korean',
                        recognized_text='가나다', items=self.units)
        self.provenance = dict(model_id=HEAVY_MODEL, model_sha256='model',
                               wav_sha256=digest_file(self.wav), audio=dict(duration=200.),
                               recognition=dict(recognized_text='가나다'), cache_reused=False)

    def worker(self, wav, words, workspace, **kwargs):
        folder = Path(workspace) / 'audio/attempt-test'
        folder.mkdir(parents=True, exist_ok=True)
        raw = folder / 'asr-observations.json'
        raw.write_text(json.dumps(self.raw), encoding='utf-8')
        provenance = dict(deepcopy(self.provenance), raw_observations_path=str(raw),
                          raw_observations_sha256=digest_file(raw))
        self.written_raw = raw
        return [], provenance

    def run_recognition(self, **kwargs):
        return recognize_lyrics(self.wav, self.words, self.workspace, **kwargs)

    def test_full_worker_contract_and_invalid_unit_evidence_are_preserved(self):
        before = deepcopy((self.words, self.units))
        with patch('svp_alignment.audio.lyrics_recognition.align_words', side_effect=self.worker) as worker:
            result = self.run_recognition()
        self.assertEqual(before, (self.words, self.units))
        self.assertEqual(HEAVY_MODEL, worker.call_args.kwargs['model_choice'])
        self.assertEqual('auto', worker.call_args.kwargs['language'])
        self.assertNotIn('observation_window', worker.call_args.kwargs)
        self.assertEqual(self.units, result['recognized_units'])
        self.assertEqual(180.2, result['recognized_units'][1]['start_time'])
        self.assertEqual([0], [item['unit_index'] for item in result['timing_issues']])
        self.assertEqual([1, 2], result['timing_valid_unit_indices'])
        self.assertEqual(digest_file(self.written_raw), result['raw_evidence']['sha256'])
        self.assertEqual('REVIEW_REQUIRED', result['status'])
        self.assertEqual('NOT_VERIFIED', result['overall'])

    def test_explicit_language_progress_and_cancel_are_forwarded_to_existing_worker(self):
        events = []
        progress = lambda label, fraction: events.append((label, fraction))
        cancelled = lambda: False
        with patch('svp_alignment.audio.lyrics_recognition.align_words', side_effect=self.worker) as worker:
            self.run_recognition(language='kor', progress=progress, cancelled=cancelled)
        self.assertEqual('kor', worker.call_args.kwargs['language'])
        self.assertIs(progress, worker.call_args.kwargs['progress'])
        self.assertIs(cancelled, worker.call_args.kwargs['cancelled'])

    def test_empty_reference_or_unknown_auto_language_fails_before_worker(self):
        with patch('svp_alignment.audio.lyrics_recognition.align_words') as worker:
            with self.assertRaises(ValueError):
                recognize_lyrics(self.wav, [], self.workspace)
            with self.assertRaises(ValueError):
                recognize_lyrics(self.wav, [dict(source='你好')], self.workspace)
            worker.assert_not_called()

    def test_performance_comparison_can_use_text_only_recognition_for_other_scripts(self):
        self.raw.update(recognized_text='你好', items=[])
        self.provenance['recognition']['recognized_text'] = '你好'
        with patch('svp_alignment.audio.lyrics_recognition.align_words', side_effect=self.worker) as worker:
            result = recognize_lyrics(self.wav, [{'source': '你好'}], self.workspace,
                                      language='mul', performance_comparison=True)
        self.assertEqual('text', worker.call_args.kwargs['performance_mode'])
        self.assertEqual('你好', result['recognized_text'])
        self.assertEqual([], result['recognized_units'])
        self.assertEqual([], result['issues'])

    def test_cancel_before_launch_and_worker_cancellation_propagate(self):
        with patch('svp_alignment.audio.lyrics_recognition.align_words') as worker:
            with self.assertRaises(InterruptedError):
                self.run_recognition(cancelled=lambda: True)
            worker.assert_not_called()
        with patch('svp_alignment.audio.lyrics_recognition.align_words', side_effect=InterruptedError('cancelled')):
            with self.assertRaises(InterruptedError):
                self.run_recognition()

    def test_changed_raw_or_original_wave_hash_is_rejected(self):
        for target in ('raw', 'wav'):
            with self.subTest(target=target):
                def altered(*args, **kwargs):
                    words, provenance = self.worker(*args, **kwargs)
                    if target == 'raw':
                        self.written_raw.write_text('{}', encoding='utf-8')
                    else:
                        provenance['wav_sha256'] = 'other'
                    return words, provenance
                with patch('svp_alignment.audio.lyrics_recognition.align_words', side_effect=altered):
                    with self.assertRaisesRegex(ValueError, '해시'):
                        self.run_recognition()

    def test_wrong_model_mismatched_text_or_duration_is_rejected(self):
        for target in ('model', 'text', 'duration'):
            with self.subTest(target=target):
                def changed(*args, **kwargs):
                    words, provenance = self.worker(*args, **kwargs)
                    if target == 'model':
                        provenance['model_id'] = 'other'
                    elif target == 'text':
                        provenance['recognition']['recognized_text'] = 'different'
                    else:
                        provenance['audio']['duration'] = 201.
                    return words, provenance
                with patch('svp_alignment.audio.lyrics_recognition.align_words', side_effect=changed):
                    with self.assertRaises(ValueError):
                        self.run_recognition()

    def test_raw_text_and_unit_path_mismatch_is_visible_without_fake_timestamps(self):
        self.raw['items'] = [dict(text='다른', start_time=180., end_time=180.1)]
        with patch('svp_alignment.audio.lyrics_recognition.align_words', side_effect=self.worker):
            result = self.run_recognition()
        self.assertIn('RECOGNIZED_TEXT_AND_UNIT_PATH_DIFFER', result['issues'])
        self.assertEqual(self.raw['items'], result['recognized_units'])

    def test_other_workspace_and_wrong_raw_location_are_rejected(self):
        with patch('svp_alignment.audio.lyrics_recognition.align_words') as worker:
            with self.assertRaises(ValueError):
                recognize_lyrics(self.wav, self.words, ROOT / 'outputs')
            worker.assert_not_called()

        def relocated(*args, **kwargs):
            words, provenance = self.worker(*args, **kwargs)
            provenance['raw_observations_path'] = str(self.wav)
            return words, provenance

        with patch('svp_alignment.audio.lyrics_recognition.align_words', side_effect=relocated):
            with self.assertRaisesRegex(ValueError, '원시 자료'):
                self.run_recognition()


if __name__ == '__main__':
    unittest.main()
