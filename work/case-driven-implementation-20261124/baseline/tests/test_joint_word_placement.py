"""Joint token boundaries from saved evidence, without claiming heard timings."""

from copy import deepcopy
import json
from pathlib import Path
import unittest

from svp_alignment.alignment.general_lyrics import parse_words
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.verification.general_lyrics import verify_placement


FIXTURE = Path(__file__).with_name('fixtures') / 'korean_word_boundary_dna.json'


def notes(*spans):
    return [dict(locator=('library', 0, 'notes', index), note_index=index,
                 lyrics='la', pitch=60 + index, detune=0, start_s=start, end_s=end)
            for index, (start, end) in enumerate(spans)]


def observed(words, *spans):
    return [dict(word_index=index, source=word['source'], start=start, end=end,
                 p=.9, chars=[], status='AUTO' if start is not None else 'UNKNOWN')
            for index, (word, (start, end)) in enumerate(zip(words, spans))]


class JointWordPlacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(FIXTURE.read_text(encoding='utf-8'))

    def verify(self, words, before, alignment):
        after = [dict(note, lyrics=alignment['lyric_fields'].get(index, note['lyrics']))
                 for index, note in enumerate(before)]
        result = verify_placement(words, alignment, after)
        self.assertEqual('PASS', result['source_accounting'])
        self.assertEqual('PASS', result['symbol_chains'])

    def test_saved_first_phrase_uses_three_available_attacks_before_next_token(self):
        case = deepcopy(self.fixture)
        before = deepcopy(case['notes'])
        alignment = match_words_to_notes(case['words'], case['aligned_words'], case['notes'])
        self.assertEqual(before, case['notes'])
        self.assertEqual(dict(enumerate(case['expected_lyric_fields'])), alignment['lyric_fields'])
        self.assertEqual({0: [0, 1, 2], 1: [3]}, alignment['word_spans'])
        self.assertEqual({}, alignment['continuations'])
        self.assertTrue(all(len(ids) == 1 for ids in alignment['assignments'].values()))
        self.assertIn('모델의 다음 단어 시작', alignment['note_actions'][2]['reason'])
        self.assertEqual('NEEDS_REVIEW', alignment['note_actions'][2]['review_status'])
        # Saved model timestamps and low scores remain observations, not shifted
        # or promoted to listening-verified phonetic boundaries.
        self.assertEqual(case['aligned_words'][1]['start'], alignment['syllables'][3]['onset'])
        self.assertLess(alignment['syllables'][3]['p'], .55)
        self.verify(case['words'], before, alignment)

    def test_boundary_choice_is_relative_and_never_changes_note_times(self):
        for offset in (0., 17.35):
            with self.subTest(offset=offset):
                words = parse_words('가나다 라')
                score = notes(*[(offset + start, offset + stop)
                                for start, stop in ((0., .2), (.2, .4), (.4, .6), (.6, .8))])
                before = deepcopy(score)
                alignment = match_words_to_notes(words, observed(words, (0., .38), (.39, .8)),
                                                 score, audio_offset=offset)
                self.assertEqual({0: '가', 1: '나', 2: '다', 3: '라'}, alignment['lyric_fields'])
                self.assertEqual(before, score)
                self.assertEqual(offset + .39, alignment['syllables'][3]['onset'])
                self.verify(words, score, alignment)

    def test_actual_note_shortage_keeps_multi_syllable_one_note_candidate(self):
        words = parse_words('가나다 라')
        score = notes((0., .4), (.4, .8))
        alignment = match_words_to_notes(words, observed(words, (0., .35), (.4, .8)), score)
        self.assertEqual({0: '가나다', 1: '라'}, alignment['lyric_fields'])
        self.assertEqual({}, alignment['unplaced'])
        self.assertEqual('NEEDS_REVIEW', alignment['note_actions'][0]['review_status'])
        self.verify(words, score, alignment)

    def test_sustain_layout_fee_does_not_drop_an_admissible_observed_word(self):
        words = parse_words('go now')
        score = notes((.4375, .6325), (.6325, .7575), (.9, 1.1))
        before = deepcopy(score)
        spans = observed(words, (0., .34), (.9, 1.1))
        # The first head costs 2.9722, below skipping a token (3). One local
        # continuation fee of .12 must not turn its observation into a skip.
        alignment = match_words_to_notes(words, spans, score)
        self.assertEqual({0: [0, 1], 1: [2]}, alignment['word_spans'])
        self.assertEqual({0: 'go', 1: '-', 2: 'now'}, alignment['lyric_fields'])
        self.assertEqual({}, alignment['unplaced'])
        self.assertEqual('NEEDS_REVIEW', alignment['note_actions'][0]['review_status'])
        self.assertEqual('NEEDS_REVIEW', alignment['note_actions'][1]['review_status'])
        self.assertEqual(0., alignment['syllables'][0]['onset'])
        self.assertEqual(before, score)
        self.verify(words, score, alignment)

    def test_unknown_token_prevents_boundary_extension_to_later_selected_head(self):
        words = parse_words('가나다 미확인 라')
        score = notes((0., .2), (.2, .4), (.4, .6), (.6, .8))
        alignment = match_words_to_notes(words,
                                         observed(words, (0., .35), (None, None), (.6, .8)), score)
        self.assertIn(1, alignment['unplaced'])
        self.assertEqual([0, 1], alignment['word_spans'][0])
        self.assertEqual('UNASSIGNED_ORIGINAL', alignment['note_actions'][2]['action'])
        self.verify(words, score, alignment)

    def test_boundary_extension_does_not_claim_another_group_reference(self):
        words = parse_words('가나다 라')
        score = notes((0., .2), (.2, .4), (.4, .6), (.6, .8))
        for note in score[2:]:
            note['locator'] = ('library', 1, 'notes', note['note_index'] - 2)
        alignment = match_words_to_notes(words, observed(words, (0., .38), (.39, .8)), score)
        self.assertEqual([0, 1], alignment['word_spans'][0])
        self.assertTrue(all(score[index]['locator'][1] == 0 for index in alignment['word_spans'][0]))
        self.verify(words, score, alignment)

    def test_saved_broad_ctc_word_window_cannot_sustain_across_score_rest(self):
        case = deepcopy(self.fixture['rest_case'])
        before = deepcopy(case['notes'])
        self.assertGreater(before[1]['start_s'] - before[0]['end_s'], 2.6)
        alignment = match_words_to_notes(case['words'], case['aligned_words'], case['notes'])
        self.assertEqual(before, case['notes'])
        self.assertNotEqual('CONTINUE', alignment['note_actions'][1]['action'])
        self.assertEqual('TEXT_FRAGMENT', alignment['note_actions'][1]['action'])
        self.assertIn('공백 다음에는 지속음 대신 새 음절', alignment['note_actions'][1]['reason'])
        self.assertEqual('NEEDS_REVIEW', alignment['note_actions'][1]['review_status'])
        self.verify(case['words'], before, alignment)

    def test_single_syllable_broad_window_stops_instead_of_painting_rest_tail(self):
        words = parse_words('가')
        score = notes((0., .4), (2., 2.2), (2.2, 2.4))
        alignment = match_words_to_notes(words, observed(words, (0., 2.4)), score)
        self.assertEqual({0: '가'}, alignment['lyric_fields'])
        self.assertEqual({}, alignment['continuations'])
        self.verify(words, score, alignment)

    def test_observed_syllables_before_rest_do_not_force_an_attack_after_it(self):
        words = parse_words('가나')
        score = notes((0., .2), (.2, .4), (2., 2.2))
        spans = observed(words, (0., 2.2))
        spans[0]['observed_units'] = [dict(text='가', start=0., end=.1),
                                      dict(text='나', start=.2, end=.3)]
        alignment = match_words_to_notes(words, spans, score)
        self.assertEqual({0: '가', 1: '나'}, alignment['lyric_fields'])
        self.assertEqual('UNASSIGNED_ORIGINAL', alignment['note_actions'][2]['action'])
        self.verify(words, score, alignment)

    def test_more_score_rests_than_syllables_trims_group_before_infeasible_layout(self):
        words = parse_words('가나')
        score = notes((0., .2), (1., 1.2), (2., 2.2))
        alignment = match_words_to_notes(words, observed(words, (0., 2.2)), score)
        self.assertEqual({0: '가', 1: '나'}, alignment['lyric_fields'])
        self.assertEqual('UNASSIGNED_ORIGINAL', alignment['note_actions'][2]['action'])
        self.verify(words, score, alignment)


if __name__ == '__main__':
    unittest.main()
