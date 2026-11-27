"""Explicit multi-track note identity and original-preservation contracts."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from svp_alignment.project import BLICK_PER_QUARTER as Q, SvpDocument
from svp_alignment.verification.lyrics_only import verify_lyrics_only


ROOT = Path(__file__).resolve().parents[1]


def note(identity, onset=0, duration=Q):
    return dict(uuid=identity, onset=onset, duration=duration, pitch=60,
                detune=7, lyrics='la', phonemes='l aa', attributes={'muted': False})


def reference(identity, offset=0):
    return dict(uuid=f'ref-{identity}', groupID=identity, blickOffset=offset,
                pitchOffset=0, blickAbsoluteBegin=-1, blickAbsoluteEnd=-1)


def project():
    return dict(version=153, arbitrary={'keep': [1, True]},
                time=dict(tempo=[{'position': 0, 'bpm': 120}], meter=[], startTimeSeconds=0),
                library=[dict(uuid='lead', notes=[note('lead-0'), note('lead-1', 2 * Q)])],
                tracks=[
                    dict(name='Lead', mainRef=reference('main'),
                         mainGroup=dict(uuid='main', notes=[]), groups=[reference('lead')]),
                    dict(name='Audio', mainRef=dict(isInstrumental=True, blickOffset=0,
                         audio={'filename': 'Z:/missing/original.wav'}), groups=[]),
                    dict(name='Tail', mainRef=reference('tail', Q // 2),
                         mainGroup=dict(uuid='tail', notes=[note('tail-0')]), groups=[]),
                    dict(name='Unselected', mainRef=reference('extra'),
                         mainGroup=dict(uuid='extra', notes=[note('extra-0', 4 * Q)]), groups=[]),
                ])


class MultiTrackProjectTests(unittest.TestCase):
    def test_selection_keeps_source_tracks_and_locators_in_deterministic_time_order(self):
        document = SvpDocument(project())
        records = document.target_notes(track_indices=[2, 0])
        self.assertEqual([row['track_index'] for row in records], [0, 2, 0])
        self.assertEqual([row['noteID'] for row in records], ['lead-0', 'tail-0', 'lead-1'])
        self.assertEqual([row['locator'] for row in records], [
            ('library', 0, 'notes', 0), ('tracks', 2, 'mainGroup', 'notes', 0),
            ('library', 0, 'notes', 1)])
        self.assertEqual([row['start_s'] for row in records], [0, .25, 1])
        self.assertEqual([row['globalindex'] for row in records], [0, 1, 2])
        self.assertEqual(records, document.target_notes(track_indices=[0, 2]))
        self.assertEqual(document.target_notes(track_indices=[2]), document.target_notes(2))

    def test_explicit_selection_is_required_and_invalid_indices_are_rejected(self):
        document = SvpDocument(project())
        with self.assertRaisesRegex(ValueError, 'Multiple vocal tracks'):
            document.target_notes()
        for indices in ([], [0, 0], [False], [2, True], [0.0], ['0'],
                        [1], [-1], [4], '0,2', 2, {0, 2}):
            with self.subTest(indices=indices), self.assertRaises(ValueError):
                document.target_notes(track_indices=indices)
        with self.assertRaisesRegex(ValueError, 'not both'):
            document.target_notes(0, track_indices=[0, 2])

    def test_apply_aggregates_both_tracks_and_preserves_unselected_notes(self):
        data = project()
        document = SvpDocument(data)
        records = document.target_notes(track_indices=[0, 2])
        updated = document.apply({row['locator']: {'lyrics': row['noteID']} for row in records},
                                 track_indices=[0, 2])
        self.assertTrue(document.verify(updated, track_indices=[0, 2]))
        self.assertTrue(verify_lyrics_only(document, updated, track_indices=[0, 2]))
        self.assertEqual(document.data, data)
        self.assertEqual(updated['tracks'][3], data['tracks'][3])
        self.assertEqual(updated['tracks'][1], data['tracks'][1])
        self.assertEqual(updated['library'][0]['notes'][0]['lyrics'], 'lead-0')
        self.assertEqual(updated['tracks'][2]['mainGroup']['notes'][0]['lyrics'], 'tail-0')
        outside = document.target_notes(3)[0]['locator']
        with self.assertRaisesRegex(ValueError, 'outside'):
            document.apply({outside: {'lyrics': 'outside'}}, track_indices=[0, 2])
        bad = deepcopy(updated)
        bad['tracks'][3]['mainGroup']['notes'][0]['lyrics'] = 'outside'
        with self.assertRaises(ValueError):
            verify_lyrics_only(document, bad, track_indices=[0, 2])

    def test_edited_records_retain_original_correspondence_when_tracks_tie(self):
        document = SvpDocument(project())
        original = document.target_notes(track_indices=[0, 2])
        tail = original[1]
        updated = document.apply({tail['locator']: {'onset': -Q // 2}}, track_indices=[0, 2])
        records = document.target_notes(project=updated, track_indices=[0, 2])
        self.assertEqual([row['noteID'] for row in records], [row['noteID'] for row in original])
        self.assertEqual([row['globalindex'] for row in records], [0, 1, 2])
        self.assertEqual(records[1]['start_s'], 0)

    def test_independent_tracks_can_overlap_and_change_their_relative_time_order(self):
        document = SvpDocument(project())
        self.assertTrue(document.verify(document.data, track_indices=[0, 2]))
        tail = document.target_notes(2)[0]
        updated = document.apply({tail['locator']: {'onset': -Q}}, track_indices=[0, 2])
        self.assertTrue(document.verify(updated, track_indices=[0, 2]))
        with self.assertRaisesRegex(ValueError, 'lyrics'):
            verify_lyrics_only(document, updated, track_indices=[0, 2])

    def test_per_track_onset_order_and_existing_overlap_guards_remain(self):
        data = project()
        data['tracks'][0]['mainGroup']['notes'] = [note('main-0', Q, Q // 2)]
        document = SvpDocument(data)
        first = document.target_notes(track_indices=[0, 2])[0]
        with self.assertRaisesRegex(ValueError, 'across'):
            document.apply({first['locator']: {'onset': 3 * Q // 2}}, track_indices=[0, 2])
        with self.assertRaisesRegex(ValueError, 'overlap'):
            document.apply({first['locator']: {'duration': 3 * Q}}, track_indices=[0, 2])
        with self.assertRaisesRegex(ValueError, 'positive'):
            document.apply({first['locator']: {'duration': 0}}, track_indices=[0, 2])

    def test_lyrics_only_rejects_timing_metadata_and_json_type_changes(self):
        document = SvpDocument(project())
        for mutation in ('onset', 'duration', 'pitch', 'detune', 'metadata_type', 'count'):
            updated = deepcopy(document.data)
            target = updated['tracks'][2]['mainGroup']['notes'][0]
            if mutation == 'metadata_type':
                updated['arbitrary']['keep'][0] = 1.0
            elif mutation == 'count':
                updated['tracks'][2]['mainGroup']['notes'].append(note('extra', 8 * Q))
            else:
                target[mutation] += 1
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                verify_lyrics_only(document, updated, track_indices=[0, 2])

    def test_multi_selection_preserves_shared_clipped_and_unsorted_guards(self):
        for mutation, message in (('shared', 'shared'), ('clipped', 'clipped'), ('unsorted', 'unsorted')):
            data = project()
            if mutation == 'shared':
                data['tracks'][2]['groups'].append(reference('lead', 8 * Q))
            elif mutation == 'clipped':
                data['tracks'][2]['mainRef']['blickAbsoluteEnd'] = Q
            else:
                data['library'][0]['notes'].reverse()
            document = SvpDocument(data)
            with self.subTest(mutation=mutation), self.assertRaisesRegex(ValueError, message):
                document.target_notes(track_indices=[0, 2])

    def test_write_round_trip_preserves_source_suffix_and_complete_selection(self):
        with tempfile.TemporaryDirectory(prefix='multitrack-svp-', dir=ROOT / 'work') as temporary:
            folder = Path(temporary).resolve()
            self.assertTrue(folder.is_relative_to(ROOT.resolve()))
            source = folder / '원본 여러 트랙.svp'
            raw = json.dumps(project(), ensure_ascii=False).encode('utf-8') + b'\0\0'
            source.write_bytes(raw)
            document = SvpDocument.read(source, uploaded=True)
            updated = document.apply({row['locator']: {'lyrics': '새 가사'}
                                      for row in document.target_notes(track_indices=[0, 2])},
                                     track_indices=[0, 2])
            output = folder / '여러 트랙 결과.svp'
            document.write(output, updated, track_indices=[0, 2])
            restored = SvpDocument.read(output, uploaded=True)
            self.assertEqual(restored.suffix, b'\0\0')
            self.assertTrue(verify_lyrics_only(document, restored.data, track_indices=[0, 2]))
            self.assertEqual(source.read_bytes(), raw)
            with self.assertRaises(FileExistsError):
                document.write(output, updated, track_indices=[0, 2])
            with self.assertRaisesRegex(ValueError, 'read-only'):
                document.write(source, updated, track_indices=[0, 2])

    def test_actual_hall_of_fame_selection_preserves_all_550_notes_when_available(self):
        sources = list((ROOT / 'work/uploads').rglob('The Script - Hall of Fame 여자 커버.svp'))
        if not sources:
            self.skipTest('Optional user-uploaded Hall of Fame sample is unavailable.')
        source = sources[0]
        raw = source.read_bytes()
        document = SvpDocument.read(source, uploaded=True)
        records = document.target_notes(track_indices=[0, 2])
        self.assertEqual(len(records), 550)
        self.assertEqual(sum(row['track_index'] == 0 for row in records), 543)
        self.assertEqual(sum(row['track_index'] == 2 for row in records), 7)
        updated = document.apply({row['locator']: {'lyrics': 'check'} for row in records},
                                 track_indices=[0, 2])
        self.assertTrue(verify_lyrics_only(document, updated, track_indices=[0, 2]))
        self.assertEqual(source.read_bytes(), raw)


if __name__ == '__main__':
    unittest.main()
