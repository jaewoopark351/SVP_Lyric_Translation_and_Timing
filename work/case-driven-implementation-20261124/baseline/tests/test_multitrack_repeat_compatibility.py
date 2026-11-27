"""Known historical repeated-token source cuts remain readable and immutable."""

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


def historical_repeat_bundle(source, plus_count=False):
    count = 5 if source.startswith('La') else 2
    document = document_for(tuple((index * .2, (index + 1) * .2) for index in range(count)))
    words = parse_words(source)
    selection = normalize_selection(document, words, dict(track_indices=[0], mode='sequence'))
    notes = document.target_notes(track_indices=[0])
    if plus_count:
        for index, note in enumerate(notes):
            note['lyrics'] = source if index == 0 else '+'
    current_parts = pronunciation._parts

    def historical_parts(text, original_count=None):
        return current_parts(text.replace('-', ''), original_count)

    with patch.object(pronunciation, '_parts', historical_parts):
        bundle = match_tracks(words, observed(words, (0., count * .2)), notes, selection)
    return words, selection, notes, bundle


class MultitrackRepeatCompatibilityTests(unittest.TestCase):
    def test_exact_historical_repeat_contracts_restore_without_reassigning_notes(self):
        for source, plus_count, fragments in [('I-I', False, ['I-I']),
                                               ('La-la-la-la-la', False, ['La-l', 'a-l', 'a-l', 'a-l', 'a']),
                                               ('La-la-la-la-la', True, ['La-l', 'a-l', 'a-l', 'a-l', 'a'])]:
            words, selection, notes, bundle = historical_repeat_bundle(source, plus_count)
            restored = restore_tracks(json.loads(json.dumps(bundle)))
            before = deepcopy(restored)
            with self.subTest(source=source, plus_count=plus_count):
                self.assertEqual(fragments, [item['source_text'] for item in restored['lanes'][0]['alignment']['syllables']])
                self.assertEqual('PASS', verify_tracks(words, restored, with_lyrics(notes, restored), selection)['source_accounting'])
                self.assertEqual(before, restored)

    def test_current_basis_cannot_claim_historical_cut_positions(self):
        for source in ('I-I', 'La-la-la-la-la'):
            words, selection, notes, bundle = historical_repeat_bundle(source)
            for item in bundle['lanes'][0]['alignment']['syllables']:
                item['basis'] = 'LEXICAL_REPEAT_ORTHOGRAPHY'
            with self.subTest(source=source), self.assertRaises(ValueError):
                verify_tracks(words, bundle, with_lyrics(notes, bundle), selection)

    def test_historical_fallback_keeps_exact_source_checks_and_requires_uniform_legacy_basis(self):
        mutations = {'source': 'Other', 'line': 99, 'column': 99, 'spelling': 'wrong',
                     'source_start': 1, 'source_end': 1, 'source_text': 'changed',
                     'part': 2, 'word': -1, 'basis': 'UNKNOWN'}
        for source in ('I-I', 'La-la-la-la-la'):
            for key, value in mutations.items():
                words, selection, notes, bundle = historical_repeat_bundle(source)
                bundle['lanes'][0]['alignment']['syllables'][0][key] = value
                with self.subTest(source=source, key=key), self.assertRaises(ValueError):
                    verify_tracks(words, bundle, with_lyrics(notes, bundle), selection)

    def test_new_repeat_exports_use_segment_cuts_and_current_lexical_basis(self):
        for source, count in [('I-I', 2), ('La-la-la-la-la', 5)]:
            document = document_for(tuple((index * .2, (index + 1) * .2) for index in range(count)))
            words = parse_words(source)
            selection = normalize_selection(document, words, dict(track_indices=[0], mode='sequence'))
            notes = document.target_notes(track_indices=[0])
            bundle = match_tracks(words, observed(words, (0., count * .2)), notes, selection)
            evidence = bundle['lanes'][0]['alignment']['syllables']
            with self.subTest(source=source):
                self.assertEqual(count, len(evidence))
                self.assertTrue(all(item['basis'] == 'LEXICAL_REPEAT_ORTHOGRAPHY' for item in evidence))
                self.assertEqual('PASS', verify_tracks(words, bundle, with_lyrics(notes, bundle), selection)['symbol_chains'])


if __name__ == '__main__':
    unittest.main()
