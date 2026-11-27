"""The heavy ASR route requests real Korean units and preserves SDK results."""

from contextlib import nullcontext
import gc
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import weakref

from svp_alignment.audio import asr_inference
from svp_alignment.audio.korean_aligner import KoreanSyllableAligner
from svp_alignment.audio.model_catalog import HEAVY_MODEL
from svp_alignment.audio.transcript import QWEN_KOREAN_UNITS, normalize_words
from svp_alignment.alignment.general_lyrics import parse_words, syllable_evidence


class KoreanAlignerTests(unittest.TestCase):
    def test_scalar_korean_input_keeps_latin_runs_and_returns_actual_output_objects(self):
        output = [SimpleNamespace(items=[SimpleNamespace(text='첫', start_time=.1, end_time=.2)])]
        backend = SimpleNamespace(align=Mock(return_value=output))
        adapter = KoreanSyllableAligner(backend)
        audio = object()
        actual = adapter.align(audio, '첫눈에 DNA가, 보여!', 'Korean')
        self.assertIs(output, actual)
        backend.align.assert_called_once_with(audio=audio, text='첫 눈 에 dna 가 보 여', language='Korean')

    def test_mixed_language_batch_rewrites_only_korean_text(self):
        backend = SimpleNamespace(align=Mock(return_value=[]))
        audio, languages = [object(), object()], ['Korean', 'English']
        source = ['안녕 DNA가', "Hello, I'm here!"]
        KoreanSyllableAligner(backend).align(audio, source, languages)
        backend.align.assert_called_once_with(audio=audio, text=['안 녕 dna 가', "Hello, I'm here!"],
                                              language=languages)
        self.assertEqual('안녕 DNA가', source[0])

    def test_korean_scalar_language_broadcasts_without_changing_batch_shape(self):
        backend = SimpleNamespace(align=Mock(return_value=[]))
        KoreanSyllableAligner(backend).align(['a', 'b'], ['첫눈에', '알아보게'], 'Korean')
        backend.align.assert_called_once_with(audio=['a', 'b'], text=['첫 눈 에', '알 아 보 게'], language='Korean')

    def test_non_korean_or_invalid_batch_is_delegated_for_sdk_validation(self):
        backend = SimpleNamespace(align=Mock(return_value=[]))
        adapter = KoreanSyllableAligner(backend)
        texts, languages = ['Hello, WORLD!'], ['English']
        adapter.align('audio', texts, languages)
        self.assertIs(texts, backend.align.call_args.kwargs['text'])
        self.assertIs(languages, backend.align.call_args.kwargs['language'])
        adapter.align('audio', '안녕', ['Korean', 'English'])
        self.assertEqual('안녕', backend.align.call_args.kwargs['text'])

    def test_model_errors_are_unchanged_and_adapter_holds_no_extra_model_lifetime(self):
        backend = Mock()
        backend.align.side_effect = RuntimeError('actual model failure')
        reference = weakref.ref(backend)
        adapter = KoreanSyllableAligner(backend)
        with self.assertRaisesRegex(RuntimeError, 'actual model failure'):
            adapter.align('audio', '첫눈에', 'Korean')
        del adapter, backend
        gc.collect()
        self.assertIsNone(reference())

    def test_heavy_inference_installs_adapter_and_maps_syllable_observations_after_sdk(self):
        words = normalize_words(parse_words('첫눈에 DNA가'), HEAVY_MODEL, 'kor')
        actual_items = [SimpleNamespace(text=text, start_time=start, end_time=end)
                        for text, start, end in [('첫', .1, .2), ('눈', .25, .35), ('에', .4, .5),
                                                 ('dna', .6, .7), ('가', .75, .9)]]
        backend = SimpleNamespace(align=Mock(return_value=[SimpleNamespace(items=actual_items)]))
        holder = {}

        def transcribe(**kwargs):
            self.assertEqual('Korean', kwargs['language'])
            self.assertTrue(kwargs['return_time_stamps'])
            model = holder['model']
            self.assertIsInstance(model.forced_aligner, KoreanSyllableAligner)
            result = model.forced_aligner.align(audio=['sdk-chunk'], text=['첫눈에 DNA가'], language=['Korean'])[0]
            return [SimpleNamespace(text='첫눈에 DNA가', language='Korean', time_stamps=result)]

        def load_model(*args, **kwargs):
            model = SimpleNamespace(forced_aligner=backend, transcribe=transcribe)
            holder['model'] = model
            return model

        torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False, empty_cache=Mock(),
                                                      OutOfMemoryError=MemoryError),
                                get_num_threads=lambda: 8, set_num_threads=Mock(),
                                float32='fp32', inference_mode=nullcontext)
        modules = {'torch': torch, 'qwen_asr': SimpleNamespace(Qwen3ASRModel=SimpleNamespace(from_pretrained=load_model)),
                   'qwen_asr.inference.qwen3_asr': SimpleNamespace(MAX_FORCE_ALIGN_INPUT_SECONDS=60)}
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory(prefix='korean-aligner-', dir=root / 'work') as directory:
            raw = Path(directory) / 'observations.json'
            with patch.dict('sys.modules', modules):
                mapped, device, metadata = asr_inference.align_asr(
                    b'waveform', words, 'asr-model', 'aligner-model', 'kor', 1., Mock(), raw)
            self.assertEqual('cpu', device)
            self.assertEqual(QWEN_KOREAN_UNITS, metadata['korean_units'])
            self.assertEqual(5, metadata['recognized_unit_count'])
            self.assertEqual(5, metadata['recognized_word_count'])  # Saved metadata compatibility.
            self.assertEqual(QWEN_KOREAN_UNITS, json.loads(raw.read_text(encoding='utf-8'))['korean_units'])
            self.assertEqual([('첫', .1, .2), ('눈', .25, .35), ('에', .4, .5),
                              ('D', .6, .9), ('N', .6, .9), ('A', .6, .9), ('가', .6, .9)],
                             [(item['source_text'], item['onset'], item['end'])
                              for item in syllable_evidence(words, mapped)])
            self.assertEqual(2, metadata['matched_word_count'])
        backend.align.assert_called_once_with(audio=['sdk-chunk'], text=['첫 눈 에 dna 가'], language=['Korean'])


if __name__ == '__main__':
    unittest.main()
