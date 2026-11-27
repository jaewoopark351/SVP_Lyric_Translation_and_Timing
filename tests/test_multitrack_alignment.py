"""Explicit vocal relationships, source ownership and boundary regression tests."""

from copy import deepcopy
import json
import unittest

from svp_alignment.alignment.general_lyrics import parse_words, syllable_evidence
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.alignment.multitrack import match_tracks, compose_tracks
from svp_alignment.alignment.track_review import restore_tracks, apply_track_review
from svp_alignment.alignment.track_selection import normalize_selection
from svp_alignment.project import BLICK_PER_QUARTER as Q, SvpDocument
from svp_alignment.verification.multitrack import verify_tracks


def document_for(*tracks):
    library, vocal = [], []
    for track, spans in enumerate(tracks):
        group_id = f'group-{track}'
        library.append(dict(uuid=group_id, notes=[
            dict(uuid=f'n-{track}-{index}', onset=round(start * 2 * Q),
                 duration=round((end - start) * 2 * Q), pitch=60 + index,
                 detune=track, lyrics='la', attributes={'keep': True})
            for index, (start, end) in enumerate(spans)]))
        vocal.append(dict(name='same visible name', mainGroup=dict(uuid=f'main-{track}', notes=[]),
                          groups=[dict(uuid=f'ref-{track}', groupID=group_id,
                                       blickOffset=0, pitchOffset=0)]))
    return SvpDocument(dict(version=153, custom={'untouched': True},
                            time=dict(tempo=[dict(position=0, bpm=120)], startTimeSeconds=0),
                            library=library, tracks=vocal))


def observed(words, *spans):
    return [dict(word_index=index, source=word['source'], start=first, end=stop,
                 status='AUTO', p=.95, chars=[])
            for index, (word, (first, stop)) in enumerate(zip(words, spans))]


def with_lyrics(notes, bundle):
    return [dict(note, lyrics=bundle['lyric_fields'].get(index, note['lyrics']))
            for index, note in enumerate(notes)]


class TrackSelectionTests(unittest.TestCase):
    def setUp(self):
        self.document = document_for(((0, .4),), ((1, 1.4),))
        self.words = parse_words('Go\nNow')

    def normalize(self, raw, **kwargs):
        return normalize_selection(self.document, self.words, raw,
                                   input_hashes=['svp', 'txt', 'wav'], **kwargs)

    def test_click_order_has_one_canonical_signature_and_resolved_references(self):
        first = self.normalize(dict(track_indices=[0, 1], mode='sequence'))
        second = self.normalize(dict(track_indices=[1, 0], mode='sequence'))
        self.assertEqual(first, second)
        self.assertEqual(['group-0', 'group-1'], [item['group_id'] for item in first['references']])
        self.assertEqual([0, 1], first['lanes'][0]['source_word_indices'])

    def test_requires_explicit_multiple_selection_and_rejects_invalid_targets(self):
        for raw in (None, {'track_indices': []}, {'track_indices': [0, 0]},
                    {'track_indices': [True]}, {'track_indices': ['0']},
                    {'track_indices': [3]}, {'track_indices': [0], 'mode': 'guessed'}):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.normalize(raw)

    def test_single_vocal_can_still_be_automatically_selected(self):
        document = document_for(((0, .5),))
        result = normalize_selection(document, self.words)
        self.assertEqual([0], result['track_indices'])

    def test_json_roundtrip_revalidates_input_references_and_source_signature(self):
        original = self.normalize(dict(track_indices=[0, 1], mode='sequence'))
        restored = json.loads(json.dumps(original))
        self.assertEqual(original, self.normalize(restored))
        for change in ('signature', 'references', 'lanes', 'input_hashes'):
            damaged = deepcopy(restored)
            damaged[change] = 'tampered'
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.normalize(damaged)
        for version in (True, 1.0, 2):
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.normalize(dict(restored, schema=version))
        other_words = parse_words('Go\nDifferent')
        with self.assertRaises(ValueError):
            normalize_selection(self.document, other_words, restored,
                                input_hashes=['svp', 'txt', 'wav'])

    def test_signature_changes_for_mode_source_range_audio_origin_or_reference(self):
        raw = dict(track_indices=[0, 1], mode='sequence')
        initial = self.normalize(raw)
        self.assertNotEqual(initial['signature'], self.normalize(raw, audio_offset=1)['signature'])
        self.assertNotEqual(initial['signature'], self.normalize(dict(raw, mode='parallel'))['signature'])
        changed = deepcopy(self.document.data)
        changed['tracks'][0]['groups'][0]['uuid'] = 'replacement-reference'
        with self.assertRaises(ValueError):
            normalize_selection(SvpDocument(changed), self.words, initial,
                                input_hashes=['svp', 'txt', 'wav'])

    def test_saved_selection_rejects_equal_python_values_with_different_json_types(self):
        original = self.normalize(dict(track_indices=[0, 1], mode='sequence'))
        paths = [('references', 0, 'track_index'), ('references', 0, 'group_path', 1),
                 ('references', 0, 'note_count'), ('lanes', 0, 'source_word_indices', 0),
                 ('alignment_groups', 0, 'track_indices', 0)]
        for path in paths:
            damaged = deepcopy(original)
            parent = damaged
            for key in path[:-1]:
                parent = parent[key]
            parent[path[-1]] = float(parent[path[-1]])
            self.assertEqual(original, damaged)
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.normalize(damaged)

    def test_independent_ranges_keep_global_repeated_token_identity(self):
        words = parse_words('Go Go\nGo')
        result = normalize_selection(self.document, words,
                                     dict(track_indices=[1, 0], mode='independent',
                                          ranges={'0': [1, 1], '1': [2, 2]}))
        self.assertEqual([[0, 1], [2]], [lane['source_word_indices'] for lane in result['lanes']])
        self.assertEqual({'0': [1, 1], '1': [2, 2]}, result['ranges'])

    def test_independent_requires_a_valid_range_for_each_selected_track(self):
        bad_ranges = ({}, {'0': [1, 1]}, {'0': [0, 1], '1': [2, 2]},
                      {'0': [1, 1], '1': [3, 3]}, {'0': [1, 1], '1': [True, 2]},
                      {'0': [1, 1], '1': [1, 2], '2': [1, 1]})
        for ranges in bad_ranges:
            with self.subTest(ranges=ranges), self.assertRaises(ValueError):
                self.normalize(dict(track_indices=[0, 1], mode='independent', ranges=ranges))
        with self.assertRaises(ValueError):
            self.normalize(dict(track_indices=[0, 1], mode='sequence', ranges={'0': [1, 1]}))

    def test_shared_physical_group_is_rejected_before_model_work(self):
        damaged = deepcopy(self.document.data)
        damaged['tracks'][1]['groups'][0]['groupID'] = 'group-0'
        with self.assertRaisesRegex(ValueError, 'shared'):
            normalize_selection(SvpDocument(damaged), self.words,
                                dict(track_indices=[0, 1], mode='sequence'))


class MultitrackAlignmentTests(unittest.TestCase):
    def make(self, document, text, spans, mode='sequence', ranges=None, offset=0):
        words = parse_words(text)
        raw = dict(track_indices=[item['track_index'] for item in document.inspect()['vocal_tracks']],
                   mode=mode)
        if ranges is not None:
            raw['ranges'] = ranges
        selection = normalize_selection(document, words, raw, audio_offset=offset)
        notes = document.target_notes(track_indices=selection['track_indices'])
        bundle = match_tracks(words, observed(words, *spans), notes, selection)
        return words, selection, notes, bundle

    def test_sequential_tracks_consume_transcript_once_preserve_every_physical_field(self):
        document = document_for(((0, .4),), ((1, 1.4),))
        original = deepcopy(document.data)
        words, selection, notes, bundle = self.make(document, 'Go Now', ((0, .4), (1, 1.4)))
        self.assertEqual({0: 'Go', 1: 'Now'}, bundle['lyric_fields'])
        updated = document.apply({notes[index]['locator']: {'lyrics': text}
                                  for index, text in bundle['lyric_fields'].items()},
                                 track_indices=selection['track_indices'])
        after = document.target_notes(project=updated, track_indices=selection['track_indices'])
        checked = verify_tracks(words, bundle, after, selection)
        self.assertEqual((2, 2, 0), (checked['placed_words'], checked['lane_source_tokens'],
                                    checked['intentional_reuses']))
        for group in updated['library']:
            for note in group['notes']:
                note['lyrics'] = 'la'
        self.assertEqual(original, updated)
        self.assertEqual(original, document.data)

    def test_same_word_crossing_tracks_stays_wholly_unknown_and_original(self):
        document = document_for(((0, .2),), ((.2, .4), (.7, .9)))
        words, selection, notes, bundle = self.make(document, 'run now', ((0, .15), (.7, .9)))
        self.assertEqual({2: 'now'}, bundle['lyric_fields'])
        lane = bundle['lanes'][0]['alignment']
        self.assertIn(0, lane['unplaced'])
        self.assertIn('경계', lane['unplaced'][0])
        self.assertEqual(['UNASSIGNED_ORIGINAL', 'UNASSIGNED_ORIGINAL'],
                         [bundle['note_actions'][index]['action'] for index in (0, 1)])
        self.assertEqual(1, verify_tracks(words, bundle, with_lyrics(notes, bundle), selection)['unplaced_words'])

    def test_symbols_do_not_cross_group_occurrences_even_on_same_track(self):
        document = document_for(((0, .2),), ((.2, .4), (.7, .9)))
        raw = deepcopy(document.data)
        raw['tracks'][0]['groups'].extend(raw['tracks'].pop()['groups'])
        document = SvpDocument(raw)
        words, selection, notes, bundle = self.make(document, 'run now', ((0, .15), (.7, .9)))
        self.assertEqual({2: 'now'}, bundle['lyric_fields'])
        self.assertEqual(1, verify_tracks(words, bundle, with_lyrics(notes, bundle), selection)['unplaced_words'])

    def test_original_plus_count_never_borrows_another_track_or_reference(self):
        document = document_for(((0, .2),), ((.2, .4),))
        notes = document.target_notes(track_indices=[0, 1])
        notes[0]['lyrics'], notes[1]['lyrics'] = 'team', '+'
        words = parse_words('team')
        spans = observed(words, (0, .4))
        self.assertEqual(1, len(syllable_evidence(words, spans, notes)))
        notes[1]['track_index'] = 0
        self.assertEqual(1, len(syllable_evidence(words, spans, notes)))
        notes[1]['reference_path'] = notes[0]['reference_path']
        notes[1]['locator'] = (*notes[0]['locator'][:-1], 1)
        self.assertEqual(2, len(syllable_evidence(words, spans, notes)))

    def test_parallel_tracks_each_receive_complete_source_without_stealing_syllables(self):
        document = document_for(((0, .4), (1, 1.4)), ((0, .4), (1, 1.4)))
        words, selection, notes, bundle = self.make(document, 'Go Now', ((0, .4), (1, 1.4)), 'parallel')
        self.assertEqual({0: 'Go', 1: 'Go', 2: 'Now', 3: 'Now'}, bundle['lyric_fields'])
        self.assertEqual([[0, 2], [1, 3]], [lane['global_note_indices'] for lane in bundle['lanes']])
        checked = verify_tracks(words, bundle, with_lyrics(notes, bundle), selection)
        self.assertEqual((4, 4, 2), (checked['placed_words'], checked['lane_source_tokens'],
                                    checked['intentional_reuses']))
        self.assertEqual({0, 1, 2, 3}, set(bundle['unknown']))

    def test_parallel_symbols_belong_to_their_own_track(self):
        document = document_for(((0, .3), (.3, .6)), ((0, .3), (.3, .6)))
        words, selection, notes, bundle = self.make(document, 'run', ((0, .6),), 'parallel')
        self.assertEqual({0: 'run', 1: 'run', 2: '-', 3: '-'}, bundle['lyric_fields'])
        self.assertEqual((0, 1), (bundle['note_actions'][2]['owner_note'],
                                 bundle['note_actions'][3]['owner_note']))
        self.assertEqual('PASS', verify_tracks(words, bundle, with_lyrics(notes, bundle), selection)['symbol_chains'])

    def test_independent_tracks_use_only_their_declared_global_source_tokens(self):
        document = document_for(((0, .4),), ((1, 1.4),))
        words, selection, notes, bundle = self.make(document, 'Go\nNow', ((0, .4), (1, 1.4)),
                                                    'independent', {'0': [1, 1], '1': [2, 2]})
        self.assertEqual([[0], [1]], [lane['source_word_indices'] for lane in bundle['lanes']])
        self.assertEqual({0: 'Go', 1: 'Now'}, bundle['lyric_fields'])
        self.assertEqual(1, bundle['note_actions'][1]['word_index'])
        checked = verify_tracks(words, bundle, with_lyrics(notes, bundle), selection)
        self.assertEqual((2, 0), (checked['placed_words'], checked['intentional_reuses']))
        self.assertTrue(all('UNKNOWN' in reason for reason in bundle['unknown'].values()))

    def test_audio_offset_is_applied_once_to_each_lane(self):
        document = document_for(((2, 2.4),), ((3, 3.4),))
        words, selection, notes, bundle = self.make(document, 'Go Now', ((0, .4), (1, 1.4)), offset=2)
        self.assertEqual({0: 'Go', 1: 'Now'}, bundle['lyric_fields'])
        self.assertEqual([2, 3], [item['word_start'] for item in bundle['lanes'][0]['alignment']['syllables']])
        self.assertEqual('PASS', verify_tracks(words, bundle, with_lyrics(notes, bundle), selection)['source_order'])

    def test_observation_source_reordering_is_rejected_before_slicing(self):
        document = document_for(((0, .4),), ((1, 1.4),))
        words, selection, notes, _ = self.make(document, 'Go\nNow', ((0, .4), (1, 1.4)),
                                              'independent', {'0': [1, 1], '1': [2, 2]})
        spans = observed(words, (0, .4), (1, 1.4))
        spans[1]['word_index'] = 0
        with self.assertRaises(ValueError):
            match_tracks(words, spans, notes, selection)

    def test_verifier_rejects_cross_track_chain_even_if_legacy_ledger_is_valid(self):
        document = document_for(((0, .2),), ((.2, .4), (.7, .9)))
        words, selection, notes, bundle = self.make(document, 'run now', ((0, .15), (.7, .9)))
        lanes = deepcopy(bundle['lanes'])
        lanes[0]['alignment'] = match_words_to_notes(words, observed(words, (0, .15), (.7, .9)), notes)
        damaged = compose_tracks(lanes, selection['signature'])
        with self.assertRaisesRegex(ValueError, '트랙|참조'):
            verify_tracks(words, damaged, with_lyrics(notes, damaged), selection)

    def test_verifier_rejects_stale_flattened_data_and_source_identity(self):
        document = document_for(((0, .4),), ((1, 1.4),))
        words, selection, notes, bundle = self.make(document, 'Go Now', ((0, .4), (1, 1.4)))
        damaged = deepcopy(bundle)
        damaged['note_actions'][1]['word_index'] = 0
        with self.assertRaises(ValueError):
            verify_tracks(words, damaged, with_lyrics(notes, bundle), selection)
        damaged = deepcopy(bundle)
        damaged['lanes'][0]['alignment']['words'][0]['column'] = 99
        with self.assertRaises(ValueError):
            verify_tracks(words, damaged, with_lyrics(notes, bundle), selection)

    def test_unassigned_original_lyrics_cannot_be_changed_in_saved_context(self):
        document = document_for(((0, .2),), ((.2, .4), (.7, .9)))
        words, selection, notes, bundle = self.make(document, 'run now', ((0, .15), (.7, .9)))
        lanes = deepcopy(bundle['lanes'])
        lanes[0]['alignment']['note_actions'][0]['text'] = 'tampered'
        damaged = compose_tracks(lanes, selection['signature'])
        with self.assertRaises(ValueError):
            verify_tracks(words, damaged, with_lyrics(notes, damaged), selection)

    def test_syllable_metadata_is_checked_against_actual_source_positions(self):
        document = document_for(((0, .4),), ((1, 1.4),))
        words, selection, notes, bundle = self.make(document, 'Hello Now', ((0, .4), (1, 1.4)))
        mutations = {'source': 'Other', 'line': 99, 'column': 99, 'spelling': 'wrong',
                     'source_start': 1, 'source_end': 1, 'source_text': 'changed',
                     'part': 2, 'word': -1}
        for key, value in mutations.items():
            damaged = deepcopy(bundle)
            damaged['lanes'][0]['alignment']['syllables'][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify_tracks(words, damaged, with_lyrics(notes, bundle), selection)

    def test_unplaced_syllable_metadata_is_also_checked(self):
        document = document_for(((0, .4),), ((1, 1.4),))
        words, selection, notes, bundle = self.make(document, 'Go Now', ((90, 90.4), (91, 91.4)))
        self.assertFalse(bundle['lyric_fields'])
        bundle['lanes'][0]['alignment']['syllables'][0]['source'] = 'Other'
        with self.assertRaises(ValueError):
            verify_tracks(words, bundle, notes, selection)

    def test_source_metadata_preserves_accented_nonlatin_and_exact_fragments(self):
        document = document_for(((0, .4),), ((1, 1.4),))
        for source in ("Tomo'rr-ow", 'De\u0301ja\u0300-vu', 'déjà-vu', '별빛', '123'):
            with self.subTest(source=source):
                words, selection, notes, bundle = self.make(document, source + ' Now',
                                                            ((0, .4), (1, 1.4)))
                self.assertEqual('PASS', verify_tracks(words, bundle, with_lyrics(notes, bundle),
                                                       selection)['source_accounting'])

    def test_json_restore_and_global_review_use_local_independent_word_index(self):
        document = document_for(((0, .4),), ((1, 1.4),))
        words, selection, notes, bundle = self.make(document, 'Go\nNow', ((0, .4), (1, 1.4)),
                                                    'independent', {'0': [1, 1], '1': [2, 2]})
        restored = restore_tracks(json.loads(json.dumps(bundle)))
        self.assertEqual(bundle, restored)
        edited = apply_track_review(restored, notes, note_number=2, action='WORD_START',
                                    word_index=1, confirmed=True)
        self.assertEqual('USER_CONFIRMED', edited['note_actions'][1]['review_status'])
        self.assertEqual(1, edited['note_actions'][1]['word_index'])
        self.assertEqual('PASS', verify_tracks(words, edited, with_lyrics(notes, edited), selection)['source_accounting'])
        self.assertEqual(bundle, restored)

    def test_global_review_rejects_another_lane_source_or_end_note(self):
        document = document_for(((0, .4), (1, 1.4)), ((0, .4), (1, 1.4)))
        _, _, notes, bundle = self.make(document, 'Go Now', ((0, .4), (1, 1.4)), 'parallel')
        with self.assertRaises(ValueError):
            apply_track_review(bundle, notes, note_number=1, end_note_number=2,
                               action='WORD_START', word_index=0)
        with self.assertRaises(ValueError):
            apply_track_review(bundle, notes, note_number=1, action='CONFIRM',
                               confirmed=True, lane_id=bundle['lanes'][1]['lane_id'])
        _, _, notes, bundle = self.make(document_for(((0, .4),), ((1, 1.4),)),
                                        'Go\nNow', ((0, .4), (1, 1.4)), 'independent',
                                        {'0': [1, 1], '1': [2, 2]})
        with self.assertRaises(ValueError):
            apply_track_review(bundle, notes, note_number=2, action='WORD_START', word_index=0)

    def test_review_rejects_word_range_across_track_contexts(self):
        document = document_for(((0, .2),), ((.2, .4), (.7, .9)))
        _, _, notes, bundle = self.make(document, 'run now', ((0, .15), (.7, .9)))
        with self.assertRaisesRegex(ValueError, '트랙|참조'):
            apply_track_review(bundle, notes, note_number=1, end_note_number=2,
                               action='WORD_START', word_index=0)

    def test_restore_rejects_tampered_global_ledger(self):
        document = document_for(((0, .4),), ((1, 1.4),))
        _, _, _, bundle = self.make(document, 'Go Now', ((0, .4), (1, 1.4)))
        raw = json.loads(json.dumps(bundle))
        raw['lyric_fields']['0'] = 'altered'
        with self.assertRaises(ValueError):
            restore_tracks(raw)


if __name__ == '__main__':
    unittest.main()
