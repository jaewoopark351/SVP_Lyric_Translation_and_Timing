"""Script-based Korean model selection preserves explicit and restored choices."""

from copy import deepcopy
import unicodedata
import unittest

from svp_alignment.audio.model_catalog import (
    ENGLISH_MODEL, HEAVY_MODEL, LARGE_ENGLISH_MODEL, MULTILINGUAL_MODEL, QWEN_MODEL,
    korean_lyrics, qwen_language, resolve_model, saved_model_choice,
)


class KoreanModelTests(unittest.TestCase):
    def test_automatic_korean_and_mixed_english_use_known_text_mms_alignment(self):
        for text in ('처음부터', '우리 DNA is destiny', 'Café 안녕', 'DNA첫눈에', '안녕! 123'):
            with self.subTest(text=text):
                words = [{'source': token} for token in text.split()]
                self.assertTrue(korean_lyrics(words))
                self.assertEqual(MULTILINGUAL_MODEL, resolve_model(words))
                self.assertEqual('Korean', qwen_language(words, 'auto'))
                self.assertEqual(QWEN_MODEL, resolve_model(words, model_choice=QWEN_MODEL))
                self.assertEqual(HEAVY_MODEL, resolve_model(words, model_choice=HEAVY_MODEL))

    def test_decomposed_and_compatibility_hangul_keep_original_text(self):
        for source in (unicodedata.normalize('NFD', '안녕'), 'ㅎㅏㄴㄱㅡㄹ', '\uffa1\uffc2', '\ua960\ud7b0'):
            with self.subTest(source=source):
                words = [{'source': source, 'line': 7, 'column': 2}]
                original = deepcopy(words)
                self.assertEqual(MULTILINGUAL_MODEL, resolve_model(words))
                self.assertEqual('Korean', qwen_language(words, 'auto'))
                self.assertEqual(original, words)

    def test_hangul_mixed_with_other_scripts_requires_explicit_language(self):
        for source in ('안녕 日本語', '안녕 カナ', '안녕 你好', '안녕 Привет', '안녕 Ελληνικά'):
            with self.subTest(source=source):
                words = [{'source': source}]
                self.assertFalse(korean_lyrics(words))
                self.assertEqual(MULTILINGUAL_MODEL, resolve_model(words))
                for choice in (QWEN_MODEL, HEAVY_MODEL):
                    with self.assertRaisesRegex(ValueError, '언어를 명시'):
                        resolve_model(words, model_choice=choice)

    def test_explicit_language_and_model_selection_still_take_precedence(self):
        words = [{'source': '안녕 DNA'}]
        self.assertEqual(LARGE_ENGLISH_MODEL, resolve_model(words, 'eng'))
        self.assertEqual(QWEN_MODEL, resolve_model(words, 'ja'))
        self.assertEqual('Japanese', qwen_language(words, 'jpn'))
        self.assertEqual(MULTILINGUAL_MODEL, resolve_model(words, 'mul'))
        self.assertEqual(MULTILINGUAL_MODEL, resolve_model(words, model_choice=MULTILINGUAL_MODEL))
        self.assertEqual(ENGLISH_MODEL, resolve_model(words, model_choice=ENGLISH_MODEL))
        for language in ('kor', 'ko', 'Korean'):
            self.assertEqual(MULTILINGUAL_MODEL, resolve_model(words, language))
            self.assertEqual('Korean', qwen_language(words, language))

    def test_ascii_empty_and_unidentified_scripts_keep_existing_behavior(self):
        for words in ([], [{'source': 'Hello DNA'}], [{'source': '123 !'}]):
            self.assertFalse(korean_lyrics(words))
            self.assertEqual(LARGE_ENGLISH_MODEL, resolve_model(words))
            self.assertEqual('English', qwen_language(words, 'auto'))
        for source in ('Café', 'こんにちは', '你好', 'Привет'):
            self.assertFalse(korean_lyrics([{'source': source}]))
            self.assertEqual(MULTILINGUAL_MODEL, resolve_model([{'source': source}]))

    def test_restored_model_choice_never_reinterprets_old_korean_jobs(self):
        self.assertEqual(MULTILINGUAL_MODEL, saved_model_choice({'mode': 'general', 'language': 'kor'}))
        self.assertEqual(MULTILINGUAL_MODEL, saved_model_choice(
            {'mode': 'general', 'language': 'auto'}, {'model_id': MULTILINGUAL_MODEL}))
        self.assertEqual(HEAVY_MODEL, saved_model_choice(
            {'mode': 'general', 'language': 'kor', 'model_choice': HEAVY_MODEL}))
        self.assertEqual('auto', saved_model_choice(
            {'mode': 'general', 'language': 'kor', 'model_choice': 'auto'}))


if __name__ == '__main__':
    unittest.main()
