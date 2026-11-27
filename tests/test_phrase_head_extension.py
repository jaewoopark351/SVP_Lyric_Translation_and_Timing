"""Recover measured phrase starts without taking ownership from another word."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from svp_alignment.alignment.general_lyrics import parse_words
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.verification.general_lyrics import verify_placement


def score():
    return [dict(start_s=start, end_s=end, lyrics='la', pitch=60 + index,
                 track_index=0, reference_path=('tracks', 0, 'groups', 0),
                 locator=('library', 0, 'notes', index))
            for index, (start, end) in enumerate(
                ((0., .2), (1., 1.2), (1.2, 1.5), (1.5, 1.8), (2., 2.2)))]


def observed(word, units):
    return dict(word, start=units[0][1], end=units[-1][2], p=None, chars=[],
                alignment_unit='word', status='AUTO',
                observed_units=[dict(text=text, start=start, end=end)
                                for text, start, end in units])


def example(text='앞\n가나 뒤'):
    words = parse_words(text)
    observations = [observed(word, units) for word, units in zip(words, (
        [('앞', 0., .1)], [('가', 1.18, 1.28), ('나', 1.55, 1.7)], [('뒤', 2., 2.1)]))]
    return words, observations, score()


class PhraseHeadExtensionTests(unittest.TestCase):
    def run_alignment(self, words, observations, notes, *, extend=True):
        original = deepcopy((words, observations, notes))
        if extend:
            alignment = match_words_to_notes(words, observations, notes)
        else:
            with patch('svp_alignment.alignment.general_matching._extend_phrase_heads',
                       side_effect=lambda by_word, syllables, score, heads: heads):
                alignment = match_words_to_notes(words, observations, notes)
        self.assertEqual(original, (words, observations, notes))
        after = [dict(note, lyrics=alignment['lyric_fields'].get(index, note['lyrics']))
                 for index, note in enumerate(notes)]
        verified = verify_placement(words, alignment, after)
        self.assertEqual('PASS', verified['symbol_chains'])
        self.assertEqual('PASS', verified['source_accounting'])
        return alignment

    def assert_unchanged(self, words, observations, notes):
        before = self.run_alignment(words, observations, notes, extend=False)
        after = self.run_alignment(words, observations, notes)
        self.assertEqual(before, after)
        return after

    def test_measured_line_start_recovers_only_the_unowned_post_rest_note(self):
        words, observations, notes = example()
        before = self.run_alignment(words, observations, notes, extend=False)
        after = self.run_alignment(words, observations, notes)
        self.assertEqual([2, 3], before['word_spans'][1])
        self.assertNotIn(1, before['lyric_fields'])
        self.assertEqual([1, 2, 3], after['word_spans'][1])
        self.assertEqual({0: '앞', 1: '가', 2: '-', 3: '나', 4: '뒤'}, after['lyric_fields'])
        for word in (0, 2):
            self.assertEqual(before['word_spans'][word], after['word_spans'][word])
            for index in before['word_spans'][word]:
                self.assertEqual(before['note_actions'][index], after['note_actions'][index])
        self.assertEqual(before['syllables'], after['syllables'])

    def test_previous_words_owned_note_cannot_be_reassigned(self):
        words, observations, notes = example('앞서\n가나 뒤')
        observations[0] = observed(words[0], [('앞', 0., .1), ('서', 1.05, 1.15)])
        after = self.assert_unchanged(words, observations, notes)
        self.assertEqual([0, 1], after['word_spans'][0])
        self.assertEqual('서', after['lyric_fields'][1])
        self.assertEqual([2, 3], after['word_spans'][1])

    def test_consonant_lead_outside_the_previous_interval_does_not_fill_it(self):
        words, observations, notes = example()
        notes[1].update(start_s=.8, end_s=.9)
        after = self.assert_unchanged(words, observations, notes)
        self.assertEqual([2, 3], after['word_spans'][1])
        self.assertNotIn(1, after['lyric_fields'])

    def test_word_in_the_middle_of_a_txt_line_does_not_extend(self):
        words, observations, notes = example('앞 가나 뒤')
        after = self.assert_unchanged(words, observations, notes)
        self.assertNotEqual(1, words[1]['column'])
        self.assertEqual([2, 3], after['word_spans'][1])
        self.assertNotIn(1, after['lyric_fields'])

    def test_previous_note_from_another_physical_reference_does_not_extend(self):
        for field, value in (
                ('track_index', 2),
                ('reference_path', ('tracks', 0, 'groups', 1)),
                ('locator', ('library', 1, 'notes', 0))):
            with self.subTest(field=field):
                words, observations, notes = example()
                notes[1][field] = value
                after = self.assert_unchanged(words, observations, notes)
                self.assertEqual([2, 3], after['word_spans'][1])
                self.assertNotIn(1, after['lyric_fields'])

    def test_unused_note_without_a_score_rest_does_not_extend(self):
        words, observations, notes = example()
        notes[0]['end_s'] = .95
        observations[0] = dict(words[0], start=None, end=None, p=None, chars=[],
                               status='UNKNOWN', reason='No supported observation')
        after = self.assert_unchanged(words, observations, notes)
        self.assertEqual([2, 3], after['word_spans'][1])
        self.assertNotIn(1, after['lyric_fields'])

    def test_shared_word_window_without_measured_syllables_does_not_extend(self):
        words, observations, notes = example()
        observations[1] = dict(words[1], start=1.18, end=1.7, p=None, chars=[],
                               alignment_unit='word', status='AUTO', observed_units=[])
        after = self.assert_unchanged(words, observations, notes)
        self.assertEqual([2, 3], after['word_spans'][1])
        self.assertNotIn(1, after['lyric_fields'])
        self.assertTrue(all(item['alignment_unit'] == 'word'
                            for item in after['syllables'] if item['word'] == 1))

    def test_infeasible_new_layout_keeps_the_existing_feasible_word(self):
        words, observations, notes = example()
        notes[1].update(start_s=.5, end_s=1.2)
        after = self.assert_unchanged(words, observations, notes)
        self.assertEqual([2, 3], after['word_spans'][1])
        self.assertNotIn(1, after['lyric_fields'])
        self.assertNotIn(1, after['unplaced'])

    def test_onset_at_the_previous_notes_end_keeps_the_current_head(self):
        words, observations, notes = example()
        observations[1] = observed(words[1], [('가', 1.2, 1.28), ('나', 1.55, 1.7)])
        after = self.assert_unchanged(words, observations, notes)
        self.assertEqual([2, 3], after['word_spans'][1])
        self.assertNotIn(1, after['lyric_fields'])

    def test_overlapping_previous_interval_does_not_extend(self):
        words, observations, notes = example()
        notes[1]['end_s'] = 1.25
        after = self.assert_unchanged(words, observations, notes)
        self.assertEqual([2, 3], after['word_spans'][1])
        self.assertNotIn(1, after['lyric_fields'])


if __name__ == '__main__':
    unittest.main()
