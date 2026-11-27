"""Local recovery plans preserve source identity, anchors and unrelated owners."""

from copy import deepcopy
import unittest

from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.alignment.score_recovery_plan import evaluate_recovery, plan_recoveries


def measured(word, start, end=None, p=.8):
    end = start + .2 if end is None else end
    text = word['source']
    normalized = {'가': 'ga', '나': 'na', '다': 'da'}[text]
    chars = [dict(char=normalized[0], start=start, end=start + .05, p=p),
             dict(char=normalized[1], start=start + .1, end=end, p=p)]
    unit = dict(text=text, start=start, end=end, p=p, char_start=0, char_end=2,
                normalized=normalized, observation_method='CTC')
    return dict(word, normalized=normalized, start=start, end=end, p=p, status='AUTO', reason='',
                chars=chars, observation_method='CTC', observed_units=[unit],
                normalization_units=[dict(source_start=0, source_end=1, normalized_start=0,
                                          normalized_end=2, normalized=normalized)])


def make_case(offset=0.):
    words, observed, notes = [], [], []
    for i in range(50):
        start = float(i + (10 if i >= 23 else 0))
        word = dict(word_index=i, source={21: '나', 22: '다'}.get(i, '가'),
                    line=21 if 20 <= i <= 22 else i + 1,
                    column=1 + 2 * (i - 20) if 20 <= i <= 22 else 1)
        words.append(word)
        observed.append(measured(word, start))
        notes.append(dict(note_index=i, track_index=0, reference_path=('tracks', 0, 'groups', 0),
                          locator=('library', 0, 'notes', i), lyrics='la', pitch=60,
                          start_s=start + offset, end_s=start + .4 + offset))
    observed[20] = measured(words[20], 20., 27., p=.15)
    observed[21] = measured(words[21], 28., p=.05)
    observed[22] = measured(words[22], 29., p=.05)
    alignment = match_words_to_notes(words, observed, notes, audio_offset=offset)
    return words, observed, notes, alignment


def candidate_for(plan, words, observed, notes, offset=0.):
    candidate = deepcopy(observed)
    for i in plan['suspect_indices']:
        candidate[i] = measured(words[i], notes[i]['start_s'] - offset, p=.9)
    return candidate


class ScoreRecoveryPlanTests(unittest.TestCase):
    def test_near_complete_line_uses_only_same_source_and_neighboring_score_heads(self):
        words, observed, notes, alignment = make_case()
        before = deepcopy((words, observed, notes, alignment))
        plans = plan_recoveries(words, observed, alignment, notes, duration=60.)
        self.assertEqual(1, len(plans))
        plan = plans[0]
        self.assertEqual([20, 21, 22], plan['source_indices'])
        self.assertEqual([20, 21, 22], plan['suspect_indices'])
        self.assertEqual((20, 23), (plan['first_note'], plan['stop_note']))
        self.assertAlmostEqual(19.8, plan['window']['start_s'])
        self.assertAlmostEqual(22.6, plan['window']['end_s'])
        self.assertEqual(before, (words, observed, notes, alignment))

    def test_nonzero_audio_offset_is_applied_once(self):
        for offset in (7.5, -2.):
            with self.subTest(offset=offset):
                words, observed, notes, alignment = make_case(offset)
                plan = plan_recoveries(words, observed, alignment, notes,
                                       audio_offset=offset, duration=60.)[0]
                self.assertAlmostEqual(19.8, plan['window']['start_s'])
                self.assertAlmostEqual(22.6, plan['window']['end_s'])
                candidate = candidate_for(plan, words, observed, notes, offset)
                matched = match_words_to_notes(words, candidate, notes, audio_offset=offset)
                self.assertTrue(evaluate_recovery(plan, observed, candidate, alignment, matched, notes)['accepted'])
                self.assertEqual(21., candidate[21]['start'])

    def test_incomplete_source_or_score_below_integer_95_percent_has_no_plan(self):
        words, observed, notes, alignment = make_case()
        alignment['unplaced'][19] = 'missing'
        self.assertEqual([], plan_recoveries(words, observed, alignment, notes))
        words, observed, notes, alignment = make_case()
        alignment['note_actions'][19]['action'] = 'UNASSIGNED_ORIGINAL'
        self.assertEqual([], plan_recoveries(words, observed, alignment, notes))

    def test_missing_anchor_or_cross_reference_is_not_recovered(self):
        words, observed, notes, alignment = make_case()
        alignment['word_spans'].pop(19)
        self.assertEqual([], plan_recoveries(words, observed, alignment, notes))
        words, observed, notes, alignment = make_case()
        notes[21]['locator'] = ('library', 1, 'notes', 0)
        self.assertEqual([], plan_recoveries(words, observed, alignment, notes))

    def test_clean_candidate_improves_score_and_preserves_outside_ownership(self):
        words, observed, notes, alignment = make_case()
        plan = plan_recoveries(words, observed, alignment, notes, duration=60.)[0]
        candidate = candidate_for(plan, words, observed, notes)
        matched = match_words_to_notes(words, candidate, notes)
        decision = evaluate_recovery(plan, observed, candidate, alignment, matched, notes)
        self.assertTrue(decision['accepted'], decision)
        self.assertGreater(decision['new_character_mean'], decision['old_character_mean'])
        self.assertEqual({}, matched['unplaced'])

    def test_score_improvement_cannot_change_unrelated_note_owner_or_anchor(self):
        words, observed, notes, alignment = make_case()
        plan = plan_recoveries(words, observed, alignment, notes)[0]
        candidate = candidate_for(plan, words, observed, notes)
        matched = match_words_to_notes(words, candidate, notes)
        matched['note_actions'][0]['word_index'] = 1
        matched['word_spans'][19] = [18, 19]
        decision = evaluate_recovery(plan, observed, candidate, alignment, matched, notes)
        self.assertFalse(decision['accepted'])
        self.assertIn('outside_note_ownership_changed', decision['reasons'])
        self.assertIn('anchor_span_changed', decision['reasons'])

    def test_unrelated_observation_and_source_changes_are_rejected(self):
        words, observed, notes, alignment = make_case()
        plan = plan_recoveries(words, observed, alignment, notes)[0]
        candidate = candidate_for(plan, words, observed, notes)
        matched = match_words_to_notes(words, candidate, notes)
        candidate[0]['p'] = .99
        candidate[21]['normalized'] = 'other'
        decision = evaluate_recovery(plan, observed, candidate, alignment, matched, notes)
        self.assertFalse(decision['accepted'])
        self.assertIn('outside_observation_changed', decision['reasons'])
        self.assertIn('source_identity_changed', decision['reasons'])

    def test_equal_score_or_outside_character_time_is_rejected(self):
        words, observed, notes, alignment = make_case()
        plan = plan_recoveries(words, observed, alignment, notes)[0]
        candidate = candidate_for(plan, words, observed, notes)
        matched = match_words_to_notes(words, candidate, notes)
        for i in plan['suspect_indices']:
            for old, new in zip(observed[i]['chars'], candidate[i]['chars']):
                new['p'] = old['p']
        decision = evaluate_recovery(plan, observed, candidate, alignment, matched, notes)
        self.assertIn('character_score_not_improved', decision['reasons'])
        candidate[21]['chars'][0]['start'] = 18.
        decision = evaluate_recovery(plan, observed, candidate, alignment, matched, notes)
        self.assertIn('character_order_or_range_changed', decision['reasons'])
        self.assertIn('local_observation_outside_window', decision['reasons'])

    def test_valid_same_line_word_owner_cannot_be_taken_by_a_suspect(self):
        words, observed, notes, alignment = make_case()
        plan = plan_recoveries(words, observed, alignment, notes)[0]
        candidate = candidate_for(plan, words, observed, notes)
        matched = match_words_to_notes(words, candidate, notes)
        # Retain one normal word's evidence while testing changed ownership
        # inside the candidate row, rather than merely outside its boundaries.
        before = deepcopy(candidate)
        before[21] = observed[21]
        before[22] = observed[22]
        before_alignment = match_words_to_notes(words, before, notes)
        plan['suspect_indices'] = [21, 22]
        matched['note_actions'][20]['word_index'] = 21
        decision = evaluate_recovery(plan, before, candidate, before_alignment, matched, notes)
        self.assertIn('outside_note_ownership_changed', decision['reasons'])

    def test_score_only_noop_and_changed_original_character_path_are_rejected(self):
        words, observed, notes, alignment = make_case()
        plan = plan_recoveries(words, observed, alignment, notes)[0]
        candidate = candidate_for(plan, words, observed, notes)
        matched = match_words_to_notes(words, candidate, notes)
        clean = deepcopy(candidate)
        for i in plan['suspect_indices']:
            for char in clean[i]['chars']:
                char['p'] = .5
        decision = evaluate_recovery(plan, clean, candidate, matched, matched, notes)
        self.assertIn('structural_placement_not_improved', decision['reasons'])
        observed[21]['chars'][0]['char'] = 'x'
        decision = evaluate_recovery(plan, observed, candidate, alignment, matched, notes)
        self.assertIn('normalized_character_path_changed', decision['reasons'])


if __name__ == '__main__':
    unittest.main()
