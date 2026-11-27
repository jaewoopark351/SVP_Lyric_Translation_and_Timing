"""Score priors use complete vocal inventory and leave note timing untouched."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

from svp_alignment.alignment.score_window import score_observation_window
from svp_alignment.audio.model_catalog import HEAVY_MODEL, MULTILINGUAL_MODEL, QWEN_MODEL
from svp_alignment.general_pipeline import prepare_song
from svp_alignment.jobs.song_inputs import inspect_song
from svp_alignment.project import BLICK_PER_QUARTER as Q


ROOT = Path(__file__).resolve().parents[1]


def input_paths(folder, text, extra_track=False):
    def vocal(index, start):
        return dict(name=f'Vocal {index}', groups=[], mainRef=dict(groupID=f'g{index}', isInstrumental=False),
                    mainGroup=dict(uuid=f'g{index}', notes=[
                        dict(onset=round((start + offset) * 2 * Q), duration=round(.5 * 2 * Q),
                             pitch=60, detune=0, lyrics='la', uuid=f'n{index}-{offset}')
                        for offset in (0, .75)]))
    tracks = [vocal(0, 30), dict(name='Audio', groups=[], mainGroup=dict(uuid='a', notes=[]),
              mainRef=dict(isInstrumental=True, blickOffset=10 * Q,
                           audio=dict(filename='Z:/missing/original.wav')))]
    if extra_track:
        tracks.append(vocal(2, 80))
    paths = tuple((folder / name).resolve() for name in ('source.svp', 'lyrics.txt', 'vocals.wav'))
    if any(not path.is_relative_to(folder.resolve()) for path in paths):
        raise ValueError('Test input escaped its workspace.')
    paths[0].write_text(json.dumps(dict(version=153, library=[], tracks=tracks,
        time=dict(tempo=[dict(position=0, bpm=120)], meter=[]))), encoding='utf-8')
    paths[1].write_text(text, encoding='utf-8')
    with wave.open(str(paths[2]), 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(100)
        audio.writeframes(b'\0\0' * 10000)
    return paths


class ScoreWindowTests(unittest.TestCase):
    def test_full_group_extents_convert_from_project_to_wav_seconds(self):
        groups = [dict(start_s=30.0, end_s=31.25), dict(start_s=80.0, end_s=81.25)]
        self.assertEqual(dict(start_s=24.25, end_s=77.0), score_observation_window(groups, 5.0, 100.0))

    def test_margins_clip_to_wav_bounds(self):
        self.assertEqual(dict(start_s=0.0, end_s=100.0), score_observation_window(
            [dict(start_s=4.8, end_s=105.2)], 5.0, 100.0))
        self.assertEqual(dict(start_s=0.0, end_s=1.75), score_observation_window(
            [dict(start_s=4.8, end_s=6.0)], 5.0, 100.0))

    def test_missing_or_partial_inventory_never_narrows_the_search(self):
        for groups in (None, [], {}, [dict(start_s=30)],
                       [dict(start_s=30, end_s=31), dict(end_s=80)],
                       [dict(start_s=30, end_s=30)], [dict(start_s=True, end_s=31)],
                       [dict(start_s=float('nan'), end_s=31)]):
            with self.subTest(groups=groups):
                self.assertIsNone(score_observation_window(groups, 0, 100))
        for offset, duration in ((None, 100), (False, 100), (0, float('inf')), (0, 0)):
            self.assertIsNone(score_observation_window([dict(start_s=30, end_s=31)], offset, duration))

    def test_score_without_any_wav_intersection_is_rejected(self):
        for group in (dict(start_s=200, end_s=201), dict(start_s=-20, end_s=-19)):
            with self.subTest(group=group), self.assertRaisesRegex(ValueError, 'WAV와 겹치지'):
                score_observation_window([group], 0, 100)

    def _prepare_arguments(self, text, model_choice='auto', extra_track=False):
        with tempfile.TemporaryDirectory(prefix='score-window-', dir=ROOT / 'work') as temporary:
            folder = Path(temporary).resolve()
            paths = input_paths(folder, text, extra_track)
            original = [path.read_bytes() for path in paths]
            options = dict(selection={'mode': 'sequence', 'track_indices': [0]}) if extra_track else {}
            summary = inspect_song(*paths, model_choice=model_choice, **options)
            marker = object()
            with patch('svp_alignment.audio.alignment.align_words',
                       return_value=([], dict(model_id=summary['model_id']))) as acoustic, \
                 patch('svp_alignment.general_pipeline.match_words_to_notes', return_value={}), \
                 patch('svp_alignment.general_pipeline._finish', return_value=marker), \
                 patch('svp_alignment.alignment.multitrack.match_tracks', return_value={'lanes': []}), \
                 patch('svp_alignment.multitrack_pipeline.finish_tracks', return_value=marker):
                self.assertIs(marker, prepare_song(paths, summary, folder))
            self.assertEqual(original, [path.read_bytes() for path in paths])
            return acoustic.call_args.kwargs, acoustic.call_args.args[1], summary

    def test_pipeline_passes_score_window_for_automatic_korean_mms(self):
        arguments, words, summary = self._prepare_arguments('별빛 go')
        self.assertEqual(MULTILINGUAL_MODEL, summary['model_id'])
        self.assertEqual(dict(start_s=24.25, end_s=27.0), arguments['observation_window'])
        self.assertEqual(['별빛', 'go'], [word['source'] for word in words])

    def test_selected_subset_still_observes_complete_txt_and_full_vocal_extent(self):
        arguments, words, summary = self._prepare_arguments('별빛 go', extra_track=True)
        self.assertEqual([0], summary['selection']['track_indices'])
        self.assertEqual(dict(start_s=24.25, end_s=77.0), arguments['observation_window'])
        self.assertEqual(['별빛', 'go'], [word['source'] for word in words])

    def test_english_other_scripts_and_explicit_qwen_keep_existing_call_contract(self):
        for text, model in (('hello go', 'auto'), ('hello go', MULTILINGUAL_MODEL),
                            ('こんにちは', MULTILINGUAL_MODEL), ('별빛 go', QWEN_MODEL),
                            ('별빛 go', HEAVY_MODEL)):
            with self.subTest(text=text, model=model):
                arguments, words, summary = self._prepare_arguments(text, model)
                self.assertNotIn('observation_window', arguments)


if __name__ == '__main__':
    unittest.main()
