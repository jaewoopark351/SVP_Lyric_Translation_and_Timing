"""Explicit repeated lyric fragments keep their source and observed boundaries."""

from copy import deepcopy
import unittest

from svp_alignment.alignment.general_lyrics import parse_words, source_syllable_parts, syllable_evidence
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.alignment.lyric_symbols import render_word_group
from svp_alignment.verification.general_lyrics import verify_placement


def word_span(source, chars=None, start=0., end=1.):
    return dict(word_index=0, source=source, start=start, end=end, p=None,
                chars=chars or [], status='AUTO', alignment_unit='character' if chars else 'word')


class RepeatedLyricsTests(unittest.TestCase):
    def test_explicit_repeats_keep_one_exact_source_segment_per_candidate(self):
        for source, expected in [('I-I', ['I-', 'I']),
                                 ('La-la-la-la-la', ['La-', 'la-', 'la-', 'la-', 'la']),
                                 ('Ma-ma', ['Ma-', 'ma']), ('la‐LA‑la', ['la‐', 'LA‑', 'la'])]:
            for count in (None, 1, 2, 8):
                with self.subTest(source=source, original_count=count):
                    parts, cuts, basis = source_syllable_parts(source, count)
                    self.assertEqual('LEXICAL_REPEAT_ORTHOGRAPHY', basis)
                    self.assertEqual(expected, [source[first:last] for first, last in zip(cuts, cuts[1:])])
                    self.assertEqual(len(expected), len(parts))
                    self.assertEqual(source, ''.join(source[first:last] for first, last in zip(cuts, cuts[1:])))

    def test_ordinary_compounds_and_dna_keep_existing_policies(self):
        for source in ('mother-in-law', 'take-it', 'oh-whoa', 'LOVE', 'I-you', 'la--la'):
            with self.subTest(source=source):
                self.assertNotEqual('LEXICAL_REPEAT_ORTHOGRAPHY', source_syllable_parts(source)[2])
        parts, _, basis = source_syllable_parts('DNA', 1)
        self.assertEqual(('LEXICAL_INITIALISM', ['d', 'n', 'a']), (basis, [part[2] for part in parts]))

    def test_repeated_source_tokens_preserve_independent_line_and_column_identity(self):
        words = parse_words('La-la-la-la-la\nI-I La-la')
        spans = [dict(word_span(word['source']), word_index=index) for index, word in enumerate(words)]
        evidence = syllable_evidence(words, spans)
        self.assertEqual([(1, 1), (2, 1), (2, 5)], [(word['line'], word['column']) for word in words])
        self.assertEqual([5, 2, 2], [sum(item['word'] == index for item in evidence) for index in range(3)])
        for index, word in enumerate(words):
            self.assertEqual(word['source'], ''.join(item['source_text'] for item in evidence if item['word'] == index))

    def test_matching_ctc_characters_supply_exact_repeat_windows_without_interpolation(self):
        source = 'La-la-la-la-la'
        letters = source.replace('-', '').lower()
        chars = [dict(char=letter, start=index / 10, end=(index + 1) / 10, p=.8)
                 for index, letter in enumerate(letters)]
        span = word_span(source, chars=chars)
        before = deepcopy(span)
        evidence = syllable_evidence(parse_words(source), [span], audio_offset=2.)
        self.assertEqual([(2. + index / 5, 2. + (index + 1) / 5) for index in range(5)],
                         [(item['onset'], item['end']) for item in evidence])
        self.assertEqual(['la'] * 5, [item['spelling'] for item in evidence])
        self.assertTrue(all(item['boundary_basis'] == 'MODEL_CHARACTER_OBSERVATION'
                            and item['p'] is None and item['reason'] for item in evidence))
        self.assertEqual(before, span)

    def test_whole_word_qwen_units_never_become_invented_repeat_timestamps_or_scores(self):
        for source, count in [('I-I', 2), ('La-la-la-la-la', 5)]:
            span = dict(word_span(source, start=.1, end=1.3),
                        observed_units=[dict(text=source, start=.2, end=1.2)])
            evidence = syllable_evidence(parse_words(source), [span])
            with self.subTest(source=source):
                self.assertEqual([(.1, 1.3)] * count, [(item['onset'], item['end']) for item in evidence])
                self.assertTrue(all(item['alignment_unit'] == 'word' and item['p'] is None for item in evidence))

    def test_repeat_word_and_compressed_fragments_have_valid_source_and_symbol_chains(self):
        for source, count in [('I-I', 2), ('La-la-la-la-la', 5)]:
            words = parse_words(source)
            original = [dict(note_index=index, locator=('library', 0, 'notes', index),
                             lyrics='la', pitch=60, start_s=index * .2, end_s=(index + 1) * .2)
                        for index in range(count)]
            alignment = match_words_to_notes(words, [word_span(source, end=count * .2)], original)
            updated = [dict(note, lyrics=alignment['lyric_fields'].get(index, note['lyrics']))
                       for index, note in enumerate(original)]
            with self.subTest(source=source):
                checked = verify_placement(words, alignment, updated)
                self.assertEqual('PASS', checked['source_accounting'])
                self.assertEqual('PASS', checked['symbol_chains'])
                self.assertTrue(all(action['review_status'] == 'NEEDS_REVIEW'
                                    for action in alignment['note_actions'].values()))
        words = parse_words('La-la-la-la-la')
        evidence = syllable_evidence(words, [word_span(words[0]['source'])])
        rendered = render_word_group(words, evidence, 0, [0, 1], {0: [0, 1], 1: [2, 3, 4]})
        self.assertEqual({0: 'La-la-', 1: 'la-la-la'}, rendered['lyric_fields'])


if __name__ == '__main__':
    unittest.main()
