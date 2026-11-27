"""Saved score/evidence contradictions and conservative publication blockers."""

from copy import deepcopy
import json
from pathlib import Path
import unittest

from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.verification.observation_consistency import assessment


FIXTURES = Path(__file__).with_name('fixtures')


def note(start, end):
    return dict(start_s=start, end_s=end)


def observed(word, onset, end=None, *, part=0, word_start=None, basis='MODEL_SYLLABLE_OBSERVATION'):
    return dict(word=word, part=part, source=f'word-{word}', source_text=str(part),
                onset=onset, end=onset + .1 if end is None else end,
                word_start=onset if word_start is None else word_start,
                alignment_unit='syllable', boundary_basis=basis)


def assigned(items, *, confirmed=False):
    return dict(syllables=items, assignments={0: list(range(len(items)))}, continuations={},
                note_actions={0: dict(action='WORD_START',
                                     review_status='USER_CONFIRMED' if confirmed else 'NEEDS_REVIEW')})


class ObservationConsistencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads((FIXTURES/'buzz_observation_consistency.json').read_text(encoding='utf-8'))
        cls.cases = {case['name']: case for case in data['cases']}

    def test_saved_five_second_internal_attack_error_is_blocking(self):
        case = deepcopy(self.cases['internal_syllable_outside_owned_note'])
        original = deepcopy(case)
        result = assessment(case['alignment'], case['notes'])
        self.assertEqual('BLOCKING', result['status'])
        self.assertEqual([case['expected_code']], [issue['code'] for issue in result['blocking_issues']])
        issue = result['blocking_issues'][0]
        self.assertEqual(('끝이', '이', 92, 0),
                         (issue['source'], issue['source_text'], issue['word_index'], issue['note_index']))
        self.assertAlmostEqual(case['expected_gap_s'], issue['gap_s'])
        self.assertGreater(issue['onset_s'] - case['notes'][0]['start_s'], 5.)
        self.assertEqual(original, case)

    def test_saved_unplaced_words_still_reveal_input_inconsistency(self):
        case = self.cases['unplaced_heads_in_instrumental_rest']
        result = assessment(case['alignment'], case['notes'])
        self.assertEqual('BLOCKING', result['status'])
        self.assertEqual(0, result['diagnostics']['assessed_syllables'])
        issue = result['blocking_issues'][0]
        self.assertEqual(case['expected_code'], issue['code'])
        self.assertEqual(case['expected_word_indices'], issue['word_indices'])
        self.assertEqual(4, result['diagnostics']['word_heads_inside_rests'])
        self.assertGreater(issue['score_rest_duration_s'], 32.)

    def test_user_confirmation_clears_placement_block_without_rewriting_observation(self):
        case = deepcopy(self.cases['internal_syllable_outside_owned_note'])
        case['alignment']['note_actions']['0']['review_status'] = 'USER_CONFIRMED'
        before = deepcopy(case)
        result = assessment(case['alignment'], case['notes'])
        self.assertEqual('PASS', result['status'])
        self.assertEqual([], result['blocking_issues'])
        self.assertEqual(1, result['diagnostics']['confirmed_outside_note_count'])
        self.assertEqual(0, result['diagnostics']['unconfirmed_outside_note_count'])
        self.assertEqual(before, case)

    def test_confirming_note_ownership_does_not_clear_contradictory_input_heads(self):
        case = deepcopy(self.cases['unplaced_heads_in_instrumental_rest'])
        for action in case['alignment']['note_actions'].values():
            action['review_status'] = 'USER_CONFIRMED'
        self.assertEqual('BLOCKING', assessment(case['alignment'], case['notes'])['status'])

    def test_margin_is_strict_and_uses_note_interval_not_note_start(self):
        within = assigned([observed(0, 1.55, word_start=0.)])
        self.assertEqual('PASS', assessment(within, [note(0., 1.)])['status'])
        beyond = assigned([observed(0, 1.551, word_start=0.)])
        self.assertEqual('BLOCKING', assessment(beyond, [note(0., 1.)])['status'])
        compressed = assigned([observed(0, 0.), observed(0, 9., part=1, word_start=0.)])
        self.assertEqual('PASS', assessment(compressed, [note(0., 10.)])['status'])

    def test_long_word_endings_and_melisma_do_not_alone_block(self):
        alignment = assigned([observed(0, 0., end=23.66)])
        alignment['continuations'] = {1: 0}
        alignment['note_actions'][1] = dict(action='CONTINUE', review_status='NEEDS_REVIEW')
        before = deepcopy(alignment)
        result = assessment(alignment, [note(0., .3), note(.3, 24.)])
        self.assertEqual('PASS', result['status'])
        self.assertEqual(0., result['diagnostics']['max_outside_note_gap_s'])
        self.assertEqual(before, alignment)

    def test_word_only_windows_and_continuations_have_no_internal_attack_check(self):
        item = observed(0, 5., word_start=0., basis='MODEL_WORD_WINDOW')
        item['alignment_unit'] = 'word'
        result = assessment(assigned([item]), [note(0., .3)])
        self.assertEqual('PASS', result['status'])
        self.assertEqual(0, result['diagnostics']['assessed_syllables'])
        alignment = assigned([observed(0, 5., word_start=0.)])
        alignment['note_actions'][0]['action'] = 'CONTINUE'
        self.assertEqual('PASS', assessment(alignment, [note(0., .3)])['status'])

    def test_a_single_or_nonconsecutive_head_in_a_rest_does_not_block(self):
        score = [note(0., .4), note(10., 10.4)]
        alignment = dict(syllables=[observed(0, 4.), observed(2, 5.)], assignments={})
        self.assertEqual('PASS', assessment(alignment, score)['status'])
        alignment['syllables'] = alignment['syllables'][:1]
        self.assertEqual('PASS', assessment(alignment, score)['status'])

    def test_rest_margins_and_score_extent_exclude_nearby_or_outside_heads(self):
        score = [note(0., .4), note(3.4, 3.8)]
        for times in ((.95, 2.85), (-5., -4.), (5., 6.)):
            with self.subTest(times=times):
                alignment = dict(syllables=[observed(i, time) for i, time in enumerate(times)])
                self.assertEqual('PASS', assessment(alignment, score)['status'])
        score = [note(0., .4), note(3.399, 3.8)]
        alignment = dict(syllables=[observed(0, 1.2), observed(1, 2.)])
        self.assertEqual('PASS', assessment(alignment, score)['status'])

    def test_overlapping_notes_are_score_support_not_an_inner_rest(self):
        score = [note(0., .4), note(0., 10.4), note(10., 10.4)]
        alignment = dict(syllables=[observed(0, 4.), observed(1, 5.)])
        self.assertEqual('PASS', assessment(alignment, score)['status'])

    def test_lanes_map_note_and_source_indices_without_cross_lane_false_runs(self):
        notes = [note(0., .4), note(0., .4), note(10., 10.4)]
        lane = dict(lane_id='lead', flow_id='flow', global_note_indices=[0, 2],
                    source_word_indices=[8, 9],
                    alignment=dict(syllables=[observed(0, 4.), observed(1, 5.)], assignments={}))
        other = dict(lane_id='harmony', flow_id='flow-2', global_note_indices=[1],
                     source_word_indices=[5], alignment=assigned([observed(0, 5., word_start=0.)]))
        result = assessment(dict(lanes=[lane, other]), notes)
        self.assertEqual('BLOCKING', result['status'])
        rest, attack = result['blocking_issues']
        self.assertEqual(('lead', [8, 9], 0, 2),
                         (rest['lane_id'], rest['word_indices'], rest['note_before_index'], rest['note_after_index']))
        self.assertEqual(('harmony', 5, 1),
                         (attack['lane_id'], attack['word_index'], attack['note_index']))
        nonconsecutive = deepcopy(lane)
        nonconsecutive['source_word_indices'] = [8, 10]
        self.assertEqual('PASS', assessment(dict(lanes=[nonconsecutive]), notes)['status'])
        for item in (lane, other):
            item['alignment'] = dict(syllables=[observed(0, 4.)], assignments={})
        self.assertEqual('PASS', assessment(dict(lanes=[lane, other]), notes)['status'])

    def test_no_observations_remain_unassessed(self):
        self.assertEqual('NOT_ASSESSED', assessment({}, [note(0., .3)])['status'])

    def test_parallel_harmony_rest_uses_other_voice_support_in_the_same_flow(self):
        from tests.test_multitrack_alignment import document_for, observed as word_observations
        from svp_alignment.alignment.general_lyrics import parse_words
        from svp_alignment.alignment.multitrack import match_tracks
        from svp_alignment.alignment.track_selection import normalize_selection

        document = document_for(((0., .3), (4., 4.3), (5., 5.3), (10., 10.3)),
                                ((0., .3), (10., 10.3)))
        words = parse_words('Go Now Go End')
        selection = normalize_selection(document, words,
                                        dict(track_indices=[0, 1], mode='parallel'))
        notes = document.target_notes(track_indices=[0, 1])
        bundle = match_tracks(words, word_observations(words, (0., .3), (4., 4.3),
                                                       (5., 5.3), (10., 10.3)), notes, selection)
        before = deepcopy((bundle, notes))
        result = assessment(bundle, notes)
        self.assertEqual('PASS', result['status'], result['blocking_issues'])
        self.assertEqual(4, result['diagnostics']['assessed_word_heads'])
        self.assertEqual(0, result['diagnostics']['word_heads_inside_rests'])
        self.assertEqual(before, (bundle, notes))

    def test_parallel_common_rest_is_checked_once_with_global_boundary_notes(self):
        notes = [note(0., .3), note(0., .4), note(.4, 9.9),
                 note(9.9, 10.3), note(10., 10.4)]
        shared = [observed(0, 4.), observed(1, 5.)]
        lanes = [dict(lane_id='lead', flow_id='shared', mode='parallel',
                      global_note_indices=[0, 4], source_word_indices=[8, 9],
                      alignment=dict(syllables=deepcopy(shared), assignments={})),
                 dict(lane_id='harmony', flow_id='shared', mode='parallel',
                      global_note_indices=[1, 3], source_word_indices=[8, 9],
                      alignment=dict(syllables=deepcopy(shared), assignments={})),
                 dict(lane_id='another-flow', flow_id='different', mode='parallel',
                      global_note_indices=[2], source_word_indices=[100],
                      alignment=dict(syllables=[observed(0, 4.5)], assignments={}))]
        result = assessment(dict(lanes=lanes), notes)
        self.assertEqual('BLOCKING', result['status'])
        self.assertEqual(1, len(result['blocking_issues']))
        issue = result['blocking_issues'][0]
        self.assertEqual(('shared', ['lead', 'harmony'], [8, 9], 1, 3),
                         (issue['flow_id'], issue['lane_ids'], issue['word_indices'],
                          issue['note_before_index'], issue['note_after_index']))
        self.assertEqual(3, result['diagnostics']['assessed_word_heads'])
        self.assertEqual(2, result['diagnostics']['word_heads_inside_rests'])
        self.assertEqual(1, result['diagnostics']['interior_rest_run_count'])

    def test_parallel_owned_attacks_still_use_each_lanes_actual_note(self):
        notes = [note(0., .3), note(0., .3), note(4., 4.3)]
        lead = assigned([observed(0, 4.)])
        lead['assignments'] = {1: [0]}
        lead['note_actions'] = {1: dict(action='WORD_START', review_status='NEEDS_REVIEW')}
        lanes = [dict(lane_id='lead', flow_id='shared', mode='parallel',
                      global_note_indices=[1, 2], source_word_indices=[5], alignment=lead),
                 dict(lane_id='harmony', flow_id='shared', mode='parallel',
                      global_note_indices=[0], source_word_indices=[5],
                      alignment=assigned([observed(0, 4.)]))]
        result = assessment(dict(lanes=lanes), notes)
        self.assertEqual('BLOCKING', result['status'])
        self.assertEqual(1, len(result['blocking_issues']))
        issue = result['blocking_issues'][0]
        self.assertEqual(('SYLLABLE_OUTSIDE_NOTE', 'harmony', 0, 5),
                         (issue['code'], issue['lane_id'], issue['note_index'], issue['word_index']))
        self.assertEqual(2, result['diagnostics']['assessed_syllables'])
        self.assertEqual(1, result['diagnostics']['assessed_word_heads'])

    def test_sequence_and_independent_rest_checks_keep_lane_scope(self):
        for mode in ('sequence', 'independent'):
            with self.subTest(mode=mode):
                lane = dict(lane_id='voice', flow_id='flow', mode=mode,
                            global_note_indices=[0, 2], source_word_indices=[4, 5],
                            alignment=dict(syllables=[observed(0, 4.), observed(1, 5.)]))
                # A different flow's sustained note must not hide this gap.
                other = dict(lane_id='other', flow_id='other', mode=mode,
                             global_note_indices=[1], source_word_indices=[8],
                             alignment=dict(syllables=[observed(0, 4.)]))
                result = assessment(dict(lanes=[lane, other]),
                                    [note(0., .3), note(.3, 10.), note(10., 10.3)])
                self.assertEqual('BLOCKING', result['status'])
                self.assertEqual([4, 5], result['blocking_issues'][0]['word_indices'])
                self.assertEqual('voice', result['blocking_issues'][0]['lane_id'])

    def test_saved_dna_and_english_placement_cases_have_no_new_blockers(self):
        dna = json.loads((FIXTURES/'korean_word_boundary_dna.json').read_text(encoding='utf-8'))
        english = json.loads((FIXTURES/'lyrics_placement_run_boy_run.json').read_text(encoding='utf-8'))
        cases = [('DNA', dna), ('DNA-rest', dna['rest_case'])]
        cases.extend((case['name'], case) for case in english['cases'])
        for name, case in cases:
            with self.subTest(case=name):
                alignment = match_words_to_notes(case['words'], case['aligned_words'], case['notes'])
                result = assessment(alignment, case['notes'])
                self.assertEqual('PASS', result['status'], result['blocking_issues'])


if __name__ == '__main__':
    unittest.main()
