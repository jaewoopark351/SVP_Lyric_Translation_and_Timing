"""Measured syllables constrain fixed-note layouts without moving observations."""

from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from svp_alignment.alignment.general_lyrics import parse_words
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.verification.general_lyrics import verify_placement


FIXTURE = Path(__file__).with_name('fixtures') / 'buzz_syllable_placement.json'


def notes(*spans):
    return [dict(note_index=index, locator=('library', 0, 'notes', index),
                 pitch=60, lyrics='la', start_s=start, end_s=end)
            for index, (start, end) in enumerate(spans)]


def observed_word(word, units, start=None, end=None):
    return dict(word, start=units[0][1] if start is None else start,
                end=units[-1][2] if end is None else end, p=None,
                chars=[], alignment_unit='word', status='AUTO',
                observed_units=[dict(text=text, start=begin, end=stop)
                                for text, begin, stop in units])


class ObservedSyllablePlacementTests(unittest.TestCase):
    def check(self, words, score, observations):
        original_score, original_observations = deepcopy(score), deepcopy(observations)
        alignment = match_words_to_notes(words, observations, score)
        after = [dict(note, lyrics=alignment['lyric_fields'].get(index, note['lyrics']))
                 for index, note in enumerate(score)]
        verified = verify_placement(words, alignment, after)
        self.assertEqual('PASS', verified['source_accounting'])
        self.assertEqual('PASS', verified['symbol_chains'])
        self.assertEqual(original_score, score)
        self.assertEqual(original_observations, observations)
        return alignment

    def test_distant_internal_observation_does_not_get_a_capped_cost_assignment(self):
        words = parse_words('가나')
        observations = [observed_word(words[0], [('가', 0., .1), ('나', 5., 5.1)])]
        alignment = self.check(words, notes((0., .2), (.2, .4)), observations)
        self.assertEqual({}, alignment['lyric_fields'])
        self.assertEqual({0}, set(alignment['unplaced']))
        self.assertIn('내부 음절', alignment['unplaced'][0])
        self.assertTrue(all(action['action'] == 'UNASSIGNED_ORIGINAL'
                            for action in alignment['note_actions'].values()))
        self.assertEqual(5., alignment['syllables'][1]['onset'])

    def test_infeasible_word_leaves_following_word_and_original_notes_separate(self):
        words = parse_words('가나 다')
        observations = [observed_word(words[0], [('가', 0., .1), ('나', 5., 5.1)]),
                        observed_word(words[1], [('다', 5.2, 5.4)])]
        alignment = self.check(words, notes((0., .2), (.2, .4), (5.2, 5.4)), observations)
        self.assertEqual({2: '다'}, alignment['lyric_fields'])
        self.assertEqual({1: [2]}, alignment['word_spans'])
        self.assertEqual({0}, set(alignment['unplaced']))
        self.assertEqual({}, alignment['continuations'])

    def test_reconstructed_infeasible_group_is_held_whole_instead_of_rendered_empty(self):
        words = parse_words('가나 다')
        observations = [observed_word(words[0], [('가', 0., .1), ('나', 5., 5.1)]),
                        observed_word(words[1], [('다', 5.2, 5.4)])]
        with patch('svp_alignment.alignment.general_matching._word_heads',
                   return_value={0: 0, 1: 2}):
            alignment = self.check(words, notes((0., .2), (.2, .4), (5.2, 5.4)), observations)
        self.assertEqual({2: '다'}, alignment['lyric_fields'])
        self.assertEqual({1: [2]}, alignment['word_spans'])
        self.assertIn('단어 전체', alignment['unplaced'][0])

    def test_two_measured_syllables_inside_one_long_note_remain_a_compressed_candidate(self):
        words = parse_words('가나')
        observations = [observed_word(words[0], [('가', 0., .1), ('나', .8, .9)])]
        alignment = self.check(words, notes((0., 1.)), observations)
        self.assertEqual({0: '가나'}, alignment['lyric_fields'])
        self.assertEqual({0: [0, 1]}, alignment['assignments'])
        self.assertEqual({}, alignment['unplaced'])
        self.assertEqual('NEEDS_REVIEW', alignment['note_actions'][0]['review_status'])
        self.assertEqual(.8, alignment['syllables'][1]['onset'])

    def test_compression_cannot_hide_a_syllable_outside_the_actual_note(self):
        words = parse_words('가나')
        observations = [observed_word(words[0], [('가', 0., .1), ('나', 2., 2.1)])]
        alignment = self.check(words, notes((0., 1.)), observations)
        self.assertEqual({}, alignment['lyric_fields'])
        self.assertEqual({0}, set(alignment['unplaced']))

    def test_measured_syllables_before_a_rest_do_not_continue_past_it(self):
        words = parse_words('가나')
        observations = [observed_word(words[0], [('가', 0., .1), ('나', .2, .3)], end=4.)]
        alignment = self.check(words, notes((0., .2), (.2, .4), (3., 3.2)), observations)
        self.assertEqual({0: '가', 1: '나'}, alignment['lyric_fields'])
        self.assertEqual('UNASSIGNED_ORIGINAL', alignment['note_actions'][2]['action'])

    def test_saved_in_note_korean_compressions_keep_the_next_words_in_place(self):
        fixture = json.loads(FIXTURE.read_text(encoding='utf-8'))
        for case in fixture['cases']:
            with self.subTest(case=case['name']):
                alignment = self.check(case['words'], case['notes'], case['aligned_words'])
                self.assertEqual({index: text for index, text in
                                  enumerate(case['expected_lyric_fields']) if text is not None},
                                 alignment['lyric_fields'])
                self.assertEqual({}, alignment['unplaced'])
                for key, text in case['compressed_attacks'].items():
                    index = int(key)
                    self.assertEqual(2, len(alignment['assignments'][index]))
                    self.assertEqual(text, alignment['lyric_fields'][index])

    def test_word_only_english_does_not_gain_invented_syllable_times(self):
        words = parse_words('hello')
        observations = [dict(words[0], start=0., end=4., p=None, chars=[],
                             alignment_unit='word', status='AUTO', observed_units=[])]
        alignment = self.check(words, notes((0., 1.), (3., 4.)), observations)
        self.assertEqual({0: 'hello', 1: '+'}, alignment['lyric_fields'])
        self.assertTrue(all((item['onset'], item['end']) == (0., 4.)
                            and item['alignment_unit'] == 'word' and item['p'] is None
                            for item in alignment['syllables']))


if __name__ == '__main__':
    unittest.main()
