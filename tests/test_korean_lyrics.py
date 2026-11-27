"""Korean spelling, measured unit windows and serialized note ownership."""

from copy import deepcopy
import unittest
import unicodedata

from svp_alignment.alignment.general_lyrics import parse_words, source_syllable_parts, syllable_evidence
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.alignment.lyric_symbols import render_word_group
from svp_alignment.alignment.review_edits import apply_review_edit
from svp_alignment.verification.general_lyrics import verify_placement


def score_notes(count):
    return [dict(note_index=index, locator=('library', 0, 'notes', index),
                 lyrics='la', pitch=60 + index, start_s=index * .2, end_s=(index + 1) * .2)
            for index in range(count)]


def word_span(source, end=1., units=None):
    return dict(word_index=0, source=source, start=0., end=end, p=None, chars=[],
                status='AUTO', alignment_unit='word', observed_units=units or [])


def rendered_notes(notes, alignment):
    return [dict(note, lyrics=alignment['lyric_fields'].get(index, note['lyrics']))
            for index, note in enumerate(notes)]


class KoreanLyricsTests(unittest.TestCase):
    def test_repeated_korean_tokens_keep_exact_txt_and_syllable_locations(self):
        words = parse_words('첫눈에 DNA가\n첫눈에')
        self.assertEqual([(1, 1), (1, 5), (2, 1)],
                         [(word['line'], word['column']) for word in words])
        spans = [dict(word_span(word['source']), word_index=index)
                 for index, word in enumerate(words)]
        evidence = syllable_evidence(words, spans)
        for index, source in enumerate(('첫눈에', 'DNA가', '첫눈에')):
            parts = [item for item in evidence if item['word'] == index]
            self.assertEqual(source, ''.join(item['source_text'] for item in parts))
            self.assertEqual(source, ''.join(source[item['source_start']:item['source_end']]
                                            for item in parts))
        self.assertEqual(['첫', '눈', '에', 'D', 'N', 'A', '가', '첫', '눈', '에'],
                         [item['source_text'] for item in evidence])
        self.assertTrue(all(item['basis'] != 'UNSUPPORTED_SYLLABIFICATION' for item in evidence))

    def test_decomposed_hangul_uses_complete_blocks_without_normalizing_source(self):
        source = unicodedata.normalize('NFD', '첫눈에')
        parts, cuts, basis = source_syllable_parts(source)
        self.assertEqual('HANGUL_SYLLABLE_BLOCKS', basis)
        self.assertEqual(['첫', '눈', '에'], [part[2] for part in parts])
        self.assertEqual([0, 3, 6, 8], cuts)
        self.assertEqual(source, ''.join(source[start:end] for start, end in zip(cuts, cuts[1:])))
        rendered = render_word_group(parse_words(source),
                                     syllable_evidence(parse_words(source), [word_span(source)]),
                                     0, [0, 1, 2], {0: [0], 1: [1], 2: [2]})
        self.assertEqual(source, ''.join(rendered['lyric_fields'].values()))
        self.assertEqual(['첫', '눈', '에'], [unicodedata.normalize('NFC', text)
                                           for text in rendered['lyric_fields'].values()])

    def test_korean_separators_are_preserved_in_exact_source_fragments(self):
        source = '별-빛'
        words = parse_words(source)
        evidence = syllable_evidence(words, [word_span(source)])
        self.assertEqual(['별-', '빛'], [item['source_text'] for item in evidence])
        self.assertEqual(['별', '빛'], [item['spelling'] for item in evidence])

    def test_existing_plus_count_cannot_change_written_korean_syllable_count(self):
        notes = score_notes(5)
        for index, note in enumerate(notes):
            note['lyrics'] = '첫눈에' if index == 0 else '+'
        evidence = syllable_evidence(parse_words('첫눈에'), [word_span('첫눈에')], notes)
        self.assertEqual(['첫', '눈', '에'], [item['spelling'] for item in evidence])

    def test_korean_notes_receive_syllable_text_and_verify_without_plus_chains(self):
        words, notes = parse_words('첫눈에'), score_notes(3)
        alignment = match_words_to_notes(words, [word_span('첫눈에', .6)], notes)
        self.assertEqual({0: '첫', 1: '눈', 2: '에'}, alignment['lyric_fields'])
        self.assertEqual(['WORD_START', 'TEXT_FRAGMENT', 'TEXT_FRAGMENT'],
                         [alignment['note_actions'][index]['action'] for index in range(3)])
        self.assertTrue(all(action['representation'] == 'TEXT_FRAGMENTS'
                            for action in alignment['note_actions'].values()))
        self.assertEqual('PASS', verify_placement(words, alignment, rendered_notes(notes, alignment))['source_accounting'])

    def test_dna_with_korean_particle_keeps_original_latin_spelling(self):
        words, notes = parse_words('DNA가'), score_notes(4)
        alignment = match_words_to_notes(words, [word_span('DNA가', .8)], notes)
        self.assertEqual({0: 'D', 1: 'N', 2: 'A', 3: '가'}, alignment['lyric_fields'])
        self.assertEqual('PASS', verify_placement(words, alignment, rendered_notes(notes, alignment))['symbol_chains'])

    def test_compressed_korean_still_reconstructs_every_original_syllable(self):
        words, notes = parse_words('알아보게'), score_notes(2)
        alignment = match_words_to_notes(words, [word_span('알아보게', .4)], notes)
        self.assertEqual('알아보게', ''.join(alignment['lyric_fields'].values()))
        self.assertEqual([0, 1, 2, 3], [item for ids in alignment['assignments'].values() for item in ids])
        self.assertEqual(1, verify_placement(words, alignment, rendered_notes(notes, alignment))['placed_words'])

    def test_korean_sustain_owns_the_preceding_syllable_fragment(self):
        words = parse_words('별빛')
        evidence = syllable_evidence(words, [word_span('별빛')])
        rendered = render_word_group(words, evidence, 0, [0, 1, 2, 3], {0: [0], 2: [1]})
        self.assertEqual({0: '별', 1: '-', 2: '빛', 3: '-'}, rendered['lyric_fields'])
        self.assertEqual({1: 0, 3: 2}, rendered['continuations'])
        self.assertEqual((0, 2), (rendered['note_actions'][1]['owner_note'],
                                 rendered['note_actions'][3]['owner_note']))

    def test_user_syllable_review_renders_korean_fragments_through_shared_renderer(self):
        words, notes = parse_words('별빛'), score_notes(2)
        alignment = match_words_to_notes(words, [word_span('별빛', .4)], notes)
        compressed = apply_review_edit(alignment, notes, note_number=1, end_note_number=2,
                                       action='WORD_START', word_index=0)
        edited = apply_review_edit(compressed, notes, note_number=2, action='NEXT_SYLLABLE',
                                   word_index=0, syllable_index=1, confirmed=True)
        self.assertEqual({0: '별', 1: '빛'}, edited['lyric_fields'])
        self.assertEqual('PASS', verify_placement(words, edited, rendered_notes(notes, edited))['source_order'])

    def test_word_only_korean_keeps_word_window_without_inventing_internal_times(self):
        evidence = syllable_evidence(parse_words('첫눈에'), [word_span('첫눈에', 3.)])
        self.assertEqual([(0., 3.)] * 3, [(item['onset'], item['end']) for item in evidence])
        self.assertTrue(all(item['alignment_unit'] == 'word' and item['p'] is None for item in evidence))
        self.assertTrue(all('관측하지 못했습니다' in item['reason'] for item in evidence))

    def test_model_observed_syllables_supply_real_windows_with_offset_once(self):
        units = [dict(text=text, start=start, end=end)
                 for text, start, end in [('첫', .05, .18), ('눈', .2, .35), ('에', .4, .6)]]
        source = unicodedata.normalize('NFD', '첫눈에')
        evidence = syllable_evidence(parse_words(source), [word_span(source, .6, units)], audio_offset=2.)
        self.assertEqual([(2.05, 2.18), (2.2, 2.35), (2.4, 2.6)],
                         [(item['onset'], item['end']) for item in evidence])
        self.assertTrue(all(item['alignment_unit'] == 'syllable'
                            and item['boundary_basis'] == 'MODEL_SYLLABLE_OBSERVATION'
                            and item['p'] is None for item in evidence))
        self.assertTrue(all('개별 음절·문자 시각' not in item['reason'] for item in evidence))
        self.assertTrue(all((item['word_start'], item['word_end']) == (2., 2.6) for item in evidence))

    def test_mixed_script_model_units_match_exact_original_fragments(self):
        units = [dict(text='D', start=.05, end=.1), dict(text='N', start=.1, end=.15),
                 dict(text='A', start=.15, end=.2), dict(text='가', start=.25, end=.4)]
        evidence = syllable_evidence(parse_words('DNA가'), [word_span('DNA가', .4, units)])
        self.assertEqual([('D', .05, .1), ('N', .1, .15), ('A', .15, .2), ('가', .25, .4)],
                         [(item['source_text'], item['onset'], item['end']) for item in evidence])
        self.assertTrue(all(item['alignment_unit'] == 'syllable' for item in evidence))

    def test_a_model_word_or_crossing_unit_is_not_divided_into_syllable_times(self):
        for texts in (['첫눈에'], ['첫눈', '에']):
            units = [dict(text=text, start=index * .2, end=(index + 1) * .2)
                     for index, text in enumerate(texts)]
            evidence = syllable_evidence(parse_words('첫눈에'), [word_span('첫눈에', 1., units)])
            self.assertEqual([(0., 1.)] * 3, [(item['onset'], item['end']) for item in evidence])
            self.assertTrue(all(item['alignment_unit'] == 'word' for item in evidence))

    def test_invalid_or_mismatched_observations_fall_back_to_honest_word_window(self):
        original = [dict(text='별', start=.05, end=.2), dict(text='빛', start=.25, end=.4)]
        for field, value in [('text', '다'), ('start', .1), ('end', 2.), ('start', True),
                             ('start', float('nan')), ('end', None)]:
            units = deepcopy(original)
            units[1][field] = value
            with self.subTest(field=field, value=value):
                evidence = syllable_evidence(parse_words('별빛'), [word_span('별빛', 1., units)])
                self.assertEqual([(0., 1.)] * 2, [(item['onset'], item['end']) for item in evidence])
                self.assertTrue(all(item['alignment_unit'] == 'word' for item in evidence))


if __name__ == '__main__':
    unittest.main()
