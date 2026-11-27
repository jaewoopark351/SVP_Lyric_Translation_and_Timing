"""Known initialism candidates preserve source and honest model evidence."""

from copy import deepcopy
import unittest

from svp_alignment.alignment.general_lyrics import parse_words, source_syllable_parts, syllable_evidence
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.verification.general_lyrics import verify_placement


def observed_dna(source='DNA'):
    labels = 'dna' if source == 'DNA' else 'dnaga'
    windows = [(0., .1), (.2, .3), (.4, .5), (.6, .7), (.7, .8)]
    scores = [.9, .8, .7, .6, .5]
    chars = [dict(char=char, start=windows[index][0], end=windows[index][1], p=scores[index])
             for index, char in enumerate(labels)]
    units = [dict(text=letter, normalized=letter.lower(), char_start=index, char_end=index + 1,
                  start=windows[index][0], end=windows[index][1], p=scores[index])
             for index, letter in enumerate('DNA')]
    if source != 'DNA':
        units.append(dict(text=source[3:], normalized='ga', char_start=3, char_end=5,
                          start=.6, end=.8, p=.55))
    return dict(word_index=0, source=source, start=0., end=.6 if source == 'DNA' else .8,
                p=None, chars=chars, observed_units=units, observation_method='CTC', status='AUTO')


def notes(count):
    return [dict(note_index=index, locator=('library', 0, 'notes', index),
                 lyrics='la', pitch=60 + index, start_s=index * .2, end_s=(index + 1) * .2)
            for index in range(count)]


class InitialismLyricsTests(unittest.TestCase):
    def test_dna_letter_count_is_independent_of_existing_plus_count(self):
        for count in (None, 1, 2, 3, 5):
            with self.subTest(count=count):
                parts, cuts, basis = source_syllable_parts('DNA', count)
                self.assertEqual(['d', 'n', 'a'], [part[2] for part in parts])
                self.assertEqual([0, 1, 2, 3], cuts)
                self.assertEqual('LEXICAL_INITIALISM', basis)

    def test_mixed_initialism_and_repeated_tokens_keep_exact_source_ranges(self):
        words = parse_words('DNA DNA가\nDNA')
        spans = [dict(word_index=index, source=word['source'], start=float(index),
                      end=float(index + 1), p=None, chars=[], alignment_unit='word', status='AUTO')
                 for index, word in enumerate(words)]
        evidence = syllable_evidence(words, spans)
        self.assertEqual([(1, 1), (1, 5), (2, 1)],
                         [(word['line'], word['column']) for word in words])
        self.assertEqual(['D', 'N', 'A', 'D', 'N', 'A', '가', 'D', 'N', 'A'],
                         [item['source_text'] for item in evidence])
        for index, word in enumerate(words):
            selected = [item for item in evidence if item['word'] == index]
            self.assertEqual(word['source'], ''.join(item['source_text'] for item in selected))
            self.assertTrue(all((item['onset'], item['end']) == (float(index), float(index + 1))
                                and item['p'] is None and item['alignment_unit'] == 'word'
                                for item in selected))

    def test_capitalized_ordinary_words_keep_existing_syllabification(self):
        for source, expected in [('LOVE', ['love']), ('STARS', ['stars']),
                                 ('DNAse', ['dnase'])]:
            with self.subTest(source=source):
                parts, _, basis = source_syllable_parts(source)
                self.assertEqual(expected, [part[2] for part in parts])
                self.assertNotEqual('LEXICAL_INITIALISM', basis)

    def test_standalone_uses_exact_char_windows_without_invented_scores_or_phones(self):
        span = observed_dna()
        evidence = syllable_evidence(parse_words('DNA'), [span], audio_offset=2.)
        self.assertEqual([(2., 2.1), (2.2, 2.3), (2.4, 2.5)],
                         [(item['onset'], item['end']) for item in evidence])
        self.assertTrue(all(item['boundary_basis'] == 'MODEL_CHARACTER_OBSERVATION'
                            and item['p'] is None and '확인이 필요합니다' in item['reason']
                            for item in evidence))
        self.assertEqual(span, observed_dna())

    def test_mixed_ctc_units_preserve_measured_times_and_actual_character_score_means(self):
        source, span = 'DNA가', observed_dna('DNA가')
        evidence = syllable_evidence(parse_words(source), [span])
        self.assertEqual([('D', 0., .1, .9), ('N', .2, .3, .8),
                          ('A', .4, .5, .7), ('가', .6, .8, .55)],
                         [(item['source_text'], item['onset'], item['end'], item['p'])
                          for item in evidence])
        self.assertTrue(all(item['boundary_basis'] == 'MODEL_SYLLABLE_OBSERVATION'
                            and item['observation_method'] == 'CTC' and item['reason']
                            for item in evidence))

    def test_whole_word_unit_does_not_invent_initialism_letter_boundaries(self):
        span = dict(word_index=0, source='DNA가', start=0., end=.8, p=None, chars=[],
                    observed_units=[dict(text='DNA', start=.05, end=.5),
                                    dict(text='가', start=.6, end=.8)],
                    alignment_unit='word', status='AUTO')
        evidence = syllable_evidence(parse_words('DNA가'), [span])
        self.assertEqual([(0., .8)] * 4, [(item['onset'], item['end']) for item in evidence])
        self.assertTrue(all(item['alignment_unit'] == 'word' and item['p'] is None
                            for item in evidence))

    def test_acronym_attacks_keep_valid_symbol_chains_and_require_review(self):
        for source, expected in [('DNA', {0: 'DNA', 1: '+', 2: '+'}),
                                 ('DNA가', {0: 'D', 1: 'N', 2: 'A', 3: '가'})]:
            with self.subTest(source=source):
                words, original = parse_words(source), notes(len(expected))
                before = deepcopy(original)
                alignment = match_words_to_notes(words, [observed_dna(source)], original)
                self.assertEqual(expected, alignment['lyric_fields'])
                updated = [dict(note, lyrics=alignment['lyric_fields'].get(index, note['lyrics']))
                           for index, note in enumerate(original)]
                result = verify_placement(words, alignment, updated)
                self.assertEqual(('PASS', 'PASS', 'PASS'),
                                 tuple(result[key] for key in ('source_order', 'source_accounting', 'symbol_chains')))
                self.assertTrue(all(action['review_status'] == 'NEEDS_REVIEW'
                                    for action in alignment['note_actions'].values()))
                self.assertEqual(before, original)


if __name__ == '__main__':
    unittest.main()
