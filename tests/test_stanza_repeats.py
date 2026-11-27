"""Source-preserving chorus recovery is driven by timed, independent observations."""

import unittest

from svp_alignment.alignment.source_lyrics import parse_words
from svp_alignment.alignment.stanza_repeats import (
    apply_stanza_insertions, expand_recognized_repeats, has_repeatable_stanza,
)

STANZA = 'Fold the red paper cranes,\nSend them across the water!'


def observations(texts):
    words, elapsed = [], 2.0
    for text in texts:
        for item in parse_words(text):
            words.append(dict(text=item['source'], start_time=elapsed, end_time=elapsed + .18))
            elapsed += .24
        elapsed += .15
    return words


class StanzaRepeatTests(unittest.TestCase):
    def test_case_punctuation_crlf_and_end_of_file(self):
        for ending in ('', '\r\n'):
            source = STANZA.replace('\n', '\r\n') + ending
            result = expand_recognized_repeats(source, observations([STANZA] * 2))
            self.assertEqual(source.rstrip('\r\n') + '\r\n\r\n' + source, result['candidate_text'])
            self.assertEqual([(1, 2, 2)], [(i['first_line'], i['last_line'], i['after_line'])
                                           for i in result['insertions']])
            self.assertEqual(result['candidate_text'], apply_stanza_insertions(source, result['insertions']))

    def test_written_repetitions_keep_distinct_physical_line_owners(self):
        source = STANZA + '\n\n' + STANZA
        unchanged = expand_recognized_repeats(source, observations([STANZA] * 2))
        self.assertEqual([], unchanged['insertions'])
        self.assertEqual([(1, 2), (4, 5)], [(i['first_line'], i['last_line'])
                                          for i in unchanged['occurrences']])
        result = expand_recognized_repeats(source, observations([STANZA] * 3))
        self.assertEqual([1, 4, 4], [i['first_line'] for i in result['occurrences']])
        self.assertEqual([5], [i['after_line'] for i in result['insertions']])
        self.assertEqual(3, result['candidate_text'].count(STANZA))

    def test_crossed_timing_or_missing_section_is_ambiguous(self):
        units = observations([STANZA] * 2)
        units[-1]['start_time'] = 1.
        self.assertFalse(expand_recognized_repeats(STANZA, units)['insertions'])
        units = observations([STANZA] * 2)
        # A distant occurrence cannot justify insertion beside the only printed stanza.
        for unit in units[len(units) // 2:]:
            unit['start_time'] += 25
            unit['end_time'] += 25
        self.assertFalse(expand_recognized_repeats(STANZA, units)['insertions'])

    def test_partial_stanza_and_similar_printed_variant_do_not_expand(self):
        original = STANZA + '\nquietly home'
        missing_line = observations([original, STANZA])
        self.assertFalse(expand_recognized_repeats(original, missing_line)['insertions'])
        variant = STANZA.replace('red paper', 'blue paper')
        source = STANZA + '\n\n' + variant
        self.assertFalse(expand_recognized_repeats(source, observations([STANZA, variant]))['insertions'])

    def test_two_stanzas_whose_sung_order_conflicts_with_source_are_not_copied(self):
        other = 'Carry silver bells up the hill\nBring them back at dawn'
        source = STANZA + '\n\n' + other
        result = expand_recognized_repeats(source, observations([other, other, STANZA, STANZA]))
        self.assertEqual([], result['insertions'])
        self.assertEqual([], result['occurrences'])

    def test_unprinted_speech_and_single_hooks_stay_out_of_candidate(self):
        text = STANZA + '\n\nA lullaby'
        units = observations([STANZA, STANZA, 'Some unrelated phrases'])
        result = expand_recognized_repeats(text, units)
        self.assertEqual(STANZA + '\n\n' + STANZA + '\n\nA lullaby', result['candidate_text'])
        for other in ('나의 작은 노래\n저 멀리', 'Repeat me\nRepeat me', 'A single longer English line'):
            self.assertFalse(has_repeatable_stanza(other))
            self.assertEqual(other, expand_recognized_repeats(other, units)['candidate_text'])
