"""A short repeated vocal entry can overlap the end of an earlier lyric."""

import json
import unittest

from svp_alignment.alignment.general_lyrics import parse_words
from svp_alignment.alignment.multitrack import match_tracks, note_context
from svp_alignment.alignment.sequence_repetition import repeated_inserts
from svp_alignment.alignment.track_review import apply_track_review, restore_tracks
from svp_alignment.alignment.track_selection import normalize_selection
from svp_alignment.verification.multitrack import verify_tracks
from tests.test_multitrack_alignment import document_for, observed, with_lyrics


class SequenceOverlapTests(unittest.TestCase):
    def match(self, *, repeated=True, ambiguous=False):
        motif = [(0, .20), (.25, .43), (.50, .70), (.72, .96)]
        insert = [(start + 3., end + 3.) for start, end in motif]
        other = insert if ambiguous else [(3.05, 3.25), (3.30, 3.53), (3.56, 3.80)]
        document = document_for(motif + [(2.75, 3.)] + other + [(4., 4.22)], insert)
        words = parse_words('Go be happy\nStay\n' + ('Go be happy' if repeated else 'Try it now') + '\nEnd')
        spans = observed(words, (0, .16), (.25, .39), (.50, .95), (2.75, 3.79),
                         (3., 3.18), (3.25, 3.42), (3.5, 3.95), (4., 4.2))
        selection = normalize_selection(document, words, dict(track_indices=[0, 1], mode='sequence'))
        notes = document.target_notes(track_indices=[0, 1])
        bundle = match_tracks(words, spans, notes, selection)
        return words, selection, notes, bundle

    def test_repeat_and_overlapping_sustain_stay_on_their_own_physical_tracks(self):
        words, selection, notes, bundle = self.match()
        updated = with_lyrics(notes, bundle)
        self.assertEqual(['Go', 'be', 'happy', '+'],
                         [note['lyrics'] for note in updated if note['track_index'] == 1])
        sustained = [i for i, note in enumerate(notes) if note['track_index'] == 0
                     and 3. <= note['start_s'] < 3.8]
        self.assertTrue(all(bundle['note_actions'][i]['word_index'] == 3 and
                            updated[i]['lyrics'] == '-' for i in sustained))
        self.assertEqual('PASS', verify_tracks(words, bundle, updated, selection)['source_order'])
        restored = restore_tracks(json.loads(json.dumps(bundle)))
        self.assertEqual(bundle, restored)
        edited = apply_track_review(restored, notes, note_number=sustained[-1] + 1,
                                    word_index=3, action='SUSTAIN', confirmed=True)
        self.assertEqual('USER_CONFIRMED', edited['note_actions'][sustained[-1]]['review_status'])
        self.assertEqual('PASS', verify_tracks(words, edited, with_lyrics(notes, edited),
                                               selection)['symbol_chains'])

    def test_score_alone_and_two_matching_simultaneous_voices_do_not_select_a_repeat(self):
        for options in ({'repeated': False}, {'ambiguous': True}):
            with self.subTest(options=options):
                words, selection, notes, bundle = self.match(**options)
                alignment = bundle['lanes'][0]['alignment']
                self.assertFalse(repeated_inserts(words, notes, [note_context(n) for n in notes],
                                                  alignment))
                self.assertEqual('PASS', verify_tracks(words, bundle, with_lyrics(notes, bundle),
                                                       selection)['symbol_chains'])
