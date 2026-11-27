"""Read historical DNA source ledgers without changing their saved notes."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from svp_alignment.alignment import pronunciation
from svp_alignment.alignment.general_lyrics import parse_words
from svp_alignment.alignment.multitrack import match_tracks
from svp_alignment.alignment.track_review import restore_tracks
from svp_alignment.alignment.track_selection import normalize_selection
from svp_alignment.verification.multitrack import verify_tracks
from tests.test_multitrack_alignment import document_for, observed, with_lyrics


def historical_bundle(source, plus_count=None):
    count = 4 if source != 'DNA' else 3
    document = document_for(tuple((index * .2, (index + 1) * .2) for index in range(count)))
    words = parse_words(source)
    selection = normalize_selection(document, words, dict(track_indices=[0], mode='sequence'))
    notes = document.target_notes(track_indices=[0])
    if plus_count == 2:
        notes[0]['lyrics'], notes[1]['lyrics'], notes[2]['lyrics'] = 'DNA', '+', '-'
    with patch.object(pronunciation, '_LETTER_NAME_INITIALISMS', frozenset()):
        bundle = match_tracks(words, observed(words, (0., count * .2)), notes, selection)
    return words, selection, notes, bundle


class MultitrackDnaCompatibilityTests(unittest.TestCase):
    def test_saved_legacy_dna_ledgers_restore_and_verify_without_mutation(self):
        for source, plus_count, expected in [('DNA', None, ['DNA']),
                                             ('DNA', 2, ['DN', 'A']),
                                             ('DNA가', None, ['DNA', '가'])]:
            with self.subTest(source=source, plus_count=plus_count):
                words, selection, notes, bundle = historical_bundle(source, plus_count)
                restored = restore_tracks(json.loads(json.dumps(bundle)))
                before, original_notes = deepcopy(restored), deepcopy(notes)
                self.assertEqual(expected, [item['source_text']
                                           for item in restored['lanes'][0]['alignment']['syllables']])
                result = verify_tracks(words, restored, with_lyrics(notes, restored), selection)
                self.assertEqual(('PASS', 'PASS', 'PASS'),
                                 tuple(result[key] for key in ('source_order', 'source_accounting', 'symbol_chains')))
                self.assertEqual(before, restored)
                self.assertEqual(original_notes, notes)

    def test_current_initialism_basis_cannot_claim_a_legacy_collapsed_source_shape(self):
        for source, basis in [('DNA', 'LEXICAL_INITIALISM'),
                              ('DNA가', 'HANGUL_MIXED_SCRIPT_INITIALISM')]:
            words, selection, notes, bundle = historical_bundle(source)
            for item in bundle['lanes'][0]['alignment']['syllables']:
                item['basis'] = basis
            with self.subTest(source=source), self.assertRaises(ValueError):
                verify_tracks(words, bundle, with_lyrics(notes, bundle), selection)

    def test_legacy_basis_is_required_and_cannot_be_mixed_with_current_markers(self):
        for source in ('DNA', 'DNA가'):
            for replacement in (None, 'UNKNOWN', 'ORIGINAL_SVP_PLUS_COUNT', [], {}):
                words, selection, notes, bundle = historical_bundle(source)
                bundle['lanes'][0]['alignment']['syllables'][0]['basis'] = replacement
                with self.subTest(source=source, replacement=replacement), self.assertRaises(ValueError):
                    verify_tracks(words, bundle, with_lyrics(notes, bundle), selection)

    def test_legacy_fallback_keeps_every_exact_source_metadata_check(self):
        mutations = {'source': 'Other', 'line': 99, 'column': 99, 'spelling': 'wrong',
                     'source_start': 1, 'source_end': 1, 'source_text': 'changed',
                     'part': 2, 'word': -1}
        for source in ('DNA', 'DNA가'):
            for key, value in mutations.items():
                words, selection, notes, bundle = historical_bundle(source)
                bundle['lanes'][0]['alignment']['syllables'][0][key] = value
                with self.subTest(source=source, key=key), self.assertRaises(ValueError):
                    verify_tracks(words, bundle, with_lyrics(notes, bundle), selection)

    def test_new_exports_keep_current_canonical_candidates_and_distinct_mixed_basis(self):
        for source, expected_count, basis in [('DNA', 3, 'LEXICAL_INITIALISM'),
                                             ('DNA가', 4, 'HANGUL_MIXED_SCRIPT_INITIALISM')]:
            document = document_for(tuple((index * .2, (index + 1) * .2)
                                          for index in range(expected_count)))
            words = parse_words(source)
            selection = normalize_selection(document, words, dict(track_indices=[0], mode='sequence'))
            notes = document.target_notes(track_indices=[0])
            bundle = match_tracks(words, observed(words, (0., expected_count * .2)), notes, selection)
            evidence = bundle['lanes'][0]['alignment']['syllables']
            with self.subTest(source=source):
                self.assertEqual(expected_count, len(evidence))
                self.assertTrue(all(item['basis'] == basis for item in evidence))
                self.assertEqual('PASS', verify_tracks(words, bundle, with_lyrics(notes, bundle),
                                                       selection)['source_accounting'])


if __name__ == '__main__':
    unittest.main()
