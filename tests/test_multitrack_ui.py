"""Track selection and actual Gradio upload/restore transport without inference."""

import asyncio
from contextlib import ExitStack
from copy import deepcopy
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave

ROOT = Path(__file__).resolve().parents[1]
os.environ['GRADIO_TEMP_DIR'] = str(ROOT / 'work' / 'gradio_cache')
os.environ['GRADIO_ANALYTICS_ENABLED'] = 'False'

from fastapi import FastAPI
import gradio as gr
from gradio.state_holder import SessionState
from starlette.testclient import TestClient

from svp_alignment.jobs.input_selection import InputSelectionRegistry
from svp_alignment.jobs.manager import JobManager
from svp_alignment.alignment.track_selection import _ranges
from svp_alignment.ui.callbacks import input_signature, make_callbacks
from svp_alignment.ui.gradio_app import build_app
from svp_alignment.ui.presentation import review_text
from svp_alignment.ui.track_callbacks import make_track_callbacks
from svp_alignment.ui.track_selection import canonical_selection, control_selection, saved_controls
from svp_alignment.ui.upload_callbacks import resolve_uploaded_svp
from tests.test_general_jobs import deterministic_alignment, recognize_cat_dog, synthetic_project


def multitrack_project():
    project = synthetic_project()
    group = deepcopy(project['library'][0])
    group['uuid'] = 'harmony-song'
    for note in group['notes']:
        note['uuid'] += '-harmony'
        note['pitch'] += 4
    project['library'].append(group)
    track = deepcopy(project['tracks'][0])
    track['name'] = '같은 이름의 보컬'
    project['tracks'][0]['name'] = track['name']
    track['mainGroup']['uuid'] = 'harmony-empty'
    track['mainRef'].update(uuid='harmony-main-ref', groupID='harmony-empty')
    track['groups'][0].update(uuid='harmony-ref', groupID='harmony-song')
    project['tracks'].append(track)
    return project


class MultiTrackUiContractTests(unittest.TestCase):
    def test_review_counts_txt_source_words_separately_from_lane_placements(self):
        snapshot = {'status': 'REVIEW_READY', 'comparison_rows': [],
                    'input_summary': {'operation': 'lyrics_only', 'word_count': 2,
                                      'selection': {'mode': 'parallel', 'track_indices': [0, 2]}},
                    'summary': {'quality_known': True, 'source_word_count': 2},
                    'lyric_rows': [{'note_numbers': '1', 'status': 'AUTO'},
                                   {'note_numbers': '2', 'status': 'AUTO'},
                                   {'note_numbers': '3', 'status': 'AUTO'},
                                   {'note_numbers': '', 'status': 'UNKNOWN'}]}
        for mode in ('parallel', 'independent'):
            with self.subTest(mode=mode):
                snapshot['input_summary']['selection']['mode'] = mode
                text = review_text(snapshot)
                self.assertIn('TXT 원문 2단어 · 성부별 대응 4건', text)
                self.assertIn('성부별 UNKNOWN 1건 · 성부별 미배치 1건', text)
                self.assertIn('성부별 미배치 단어 1개', text)
                self.assertNotIn('TXT 4단어', text)
        snapshot['summary'].pop('source_word_count')
        self.assertIn('TXT 원문 2단어', review_text(snapshot))
        snapshot['input_summary'].pop('selection')
        self.assertIn('TXT 4단어 · UNKNOWN 단어 1개 · 미배치 1단어', review_text(snapshot))
        self.assertNotIn('성부별', review_text(snapshot))

    def test_integral_table_line_numbers_normalize_but_invalid_numbers_stay_invalid(self):
        integral = control_selection([0, 2], 'independent', [[1, 1.0, 1.0], [3, 2.0, 2.0]])
        integer = control_selection([0, 2], 'independent', [[1, 1, 1], [3, 2, 2]])
        self.assertEqual(integer, integral)
        self.assertTrue(all(type(bound) is int for bounds in integral['ranges'].values() for bound in bounds))
        self.assertEqual(input_signature('s', 't', 'w', selection=integer),
                         input_signature('s', 't', 'w', selection=integral))
        words = [{'line': 1}, {'line': 2}]
        self.assertEqual(integer['ranges'], _ranges(integral['ranges'], [0, 2], words, 'independent')[0])
        for invalid in (True, None, float('nan'), float('inf'), float('-inf'), 1.5):
            with self.subTest(invalid=invalid):
                selection = control_selection([0], 'independent', [[1, invalid, 2]])
                self.assertIs(invalid, selection['ranges']['0'][0])
                with self.assertRaises(ValueError):
                    _ranges(selection['ranges'], [0], words, 'independent')

    def test_selection_signature_is_order_independent_and_binds_mode_and_ranges(self):
        first = {'track_indices': [2, 0], 'mode': 'parallel', 'ranges': {}}
        reordered = {**first, 'track_indices': [0, 2]}
        self.assertEqual(input_signature('s', 't', 'w', selection=first),
                         input_signature('s', 't', 'w', selection=reordered))
        self.assertNotEqual(input_signature('s', 't', 'w', selection=first),
                            input_signature('s', 't', 'w', selection={**first, 'mode': 'sequence'}))
        selected = control_selection([2, 0], 'independent', [[3, 2, 3], [1, 1, 1]])
        self.assertEqual({'track_indices': [0, 2], 'mode': 'independent',
                          'ranges': {'0': [1, 1], '2': [2, 3]}}, selected)
        self.assertNotEqual(input_signature('s', 't', 'w', selection=selected),
                            input_signature('s', 't', 'w', selection={**selected, 'ranges': {'0': [1, 2], '2': [2, 3]}}))
        rich = {**selected, 'schema': 1, 'signature': 'backend-binding', 'lanes': []}
        self.assertEqual(selected, canonical_selection(rich))
        self.assertEqual(selected, saved_controls({'selection': rich})[0])

    def test_discovery_resolves_only_current_session_stored_svp(self):
        registry = InputSelectionRegistry()
        token = registry.begin('session', 'svp', 'browser.svp')
        store = Mock()
        store.managed.return_value = True
        request = SimpleNamespace(session_hash='session')
        with self.assertRaisesRegex(ValueError, '저장하고'):
            resolve_uploaded_svp(store, registry, 'browser.svp', request)
        registry.bind('session', 'svp', token, 'retained.svp')
        self.assertEqual('retained.svp', resolve_uploaded_svp(store, registry, 'browser.svp', request))
        for source, identity in [('other.svp', 'session'), ('browser.svp', 'another-session')]:
            with self.assertRaises(ValueError):
                resolve_uploaded_svp(store, registry, source, SimpleNamespace(session_hash=identity))
        store.managed.return_value = False
        with self.assertRaisesRegex(ValueError, '변경'):
            resolve_uploaded_svp(store, registry, 'browser.svp', request)

    def test_discovery_never_chooses_arbitrary_multiple_tracks_and_changes_invalidate(self):
        manager = Mock()
        manager.session_revision.return_value = 3
        manager.discover_tracks.return_value = {'vocal_tracks': [
            {'track_index': 0, 'name': 'Vocal', 'note_count': 5, 'start_s': 1, 'end_s': 4},
            {'track_index': 2, 'name': 'Vocal', 'note_count': 1, 'start_s': 4, 'end_s': 5, 'muted': True}]}
        callbacks = make_callbacks(manager)
        tracks = make_track_callbacks(manager, lambda value, request: 'retained.svp',
                                      callbacks['reset_view'], callbacks['skip_view'])
        request = SimpleNamespace(session_hash='browser')
        result = tracks['discover']('browser.svp', request)
        self.assertEqual([], result[-5]['value'])
        self.assertEqual([0, 2], [value for _, value in result[-5]['choices']])
        self.assertIn('음소거됨', result[-2])
        selected = tracks['change']([0, 2], 'independent', [[1, 1, 1], [3, 2, 2]], request)
        self.assertEqual([0, 2], selected[-1]['track_indices'])
        self.assertTrue(selected[-3]['visible'])
        manager.invalidate_session.assert_called_with('browser')
        self.assertIsNone(selected[0])

    def test_changed_track_contract_blocks_bound_actions_before_manager_work(self):
        manager = Mock()
        manager.session_revision.return_value = 1
        manager.current_session_job.return_value = 'job'
        callbacks = make_callbacks(manager)
        selection = {'track_indices': [0, 2], 'mode': 'parallel', 'ranges': {}}
        signature = input_signature('s', 't', 'w', selection=selection)
        changed = {**selection, 'track_indices': [0]}
        request = SimpleNamespace(session_hash='browser')
        bound = ('job', signature, 's', 't', 'w', False, False, 100, request)
        for action in ('run', 'cancel', 'export'):
            output = callbacks[action](*bound, selection=changed)
            getattr(manager, action).assert_not_called()
            self.assertIsNone(output[0])
            self.assertIn('입력 검사', output[3])
        clip, reason = callbacks['preview']('job', signature, 's', 't', 'w', 0, 1, request,
                                             selection=changed)
        manager.preview.assert_not_called()
        self.assertIsNone(clip)
        self.assertIn('입력 검사', reason)


class MultiTrackUiTransportTests(unittest.TestCase):
    def test_upload_discover_select_execute_recover_and_selection_invalidation(self):
        base = (ROOT / 'work' / 'gui-validation').resolve()
        base.mkdir(parents=True, exist_ok=True)
        temporary = tempfile.TemporaryDirectory(prefix='multitrack-ui-', dir=base)
        workspace = Path(temporary.name).resolve()
        self.assertTrue(workspace.is_relative_to(base))
        sources = tuple(workspace / name for name in ('다중 보컬.svp', '가사.txt', '원본.wav'))
        sources[0].write_bytes(json.dumps(multitrack_project(), ensure_ascii=False).encode('utf-8') + b'\0')
        sources[1].write_text('cat\ndog\n', encoding='utf-8')
        with wave.open(str(sources[2]), 'wb') as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(b'\0\0' * 16000 * 4)
        before = [source.read_bytes() for source in sources]
        manager = JobManager(root=workspace)

        async def construct():
            screen = build_app(manager=manager)
            asgi = gr.mount_gradio_app(FastAPI(), screen, path='/', ssr_mode=False,
                                      mcp_server=False, allowed_paths=[], footer_links=[])
            return screen, asgi

        screen = None
        try:
            screen, asgi = asyncio.run(construct())
            with TestClient(asgi) as client:
                with ExitStack() as streams:
                    response = client.post('/gradio_api/upload', files=[
                        ('files', (source.name, streams.enter_context(source.open('rb')), 'application/octet-stream'))
                        for source in sources])
                self.assertEqual(200, response.status_code, response.text)
                payloads = [{'path': path, 'orig_name': source.name, 'meta': {'_type': 'gradio.FileData'}}
                            for path, source in zip(response.json(), sources)]
                state = SessionState(screen)
                session = 'multitrack-transport'
                request = gr.Request(session_hash=session)
                events = {event.fn.__name__: index for index, event in screen.fns.items()}

                async def event(name, values, selected=None):
                    return await screen.process_api(events[name], values, state=state, request=request,
                                                    session_hash=session,
                                                    event_data=gr.SelectData(None, selected) if selected is not None else None)

                # Discovery requires only the stored SVP, before TXT/WAV uploads.
                client.portal.call(event, 'upload_svp', [payloads[0]])
                discovered = client.portal.call(event, 'discover_tracks', [payloads[0]])
                self.assertEqual([], discovered['data'][-5]['value'])
                self.assertEqual([0, 2], [value for _, value in discovered['data'][-5]['choices']])
                for kind, payload in zip(('txt', 'wav'), payloads[1:]):
                    client.portal.call(event, 'upload_' + kind, [payload])
                rows = {'headers': ['트랙 번호', 'TXT 시작 행', 'TXT 마지막 행'], 'data': [[1, 1, 1], [3, 2, 2]]}
                selected = client.portal.call(event, 'change_selection', [[0, 2], 'independent', rows])
                selection = selected['data'][-1].root
                self.assertEqual({'0': [1, 1], '2': [2, 2]}, selection['ranges'])
                checked = client.portal.call(event, 'inspect_inputs',
                                             [*payloads, False, False, 100, 'eng', 'auto', 'all', selection])
                job_id = state[screen.fns[events['inspect_inputs']].outputs[0]._id]
                self.assertEqual('READY', manager.snapshot(job_id)['status'], checked['data'][3])
                self.assertEqual([0, 2], manager.snapshot(job_id)['input_summary']['selection']['track_indices'])
                bound = [None, None, *payloads, False, False, 100, 'eng', 'auto', 'all', selection]
                with patch('svp_alignment.audio.lyrics_recognition.recognize_lyrics', side_effect=recognize_cat_dog), \
                     patch('svp_alignment.audio.alignment.align_words', side_effect=deterministic_alignment):
                    executed = client.portal.call(event, 'run', bound)
                self.assertEqual('REVIEW_READY', manager.snapshot(job_id)['status'], executed['data'][3])
                self.assertEqual(4, len(manager.snapshot(job_id)['comparison_rows']))
                review = manager.snapshot(job_id)
                note_index, note = next((index, note) for index, note in enumerate(review['comparison_rows'])
                                        if note['placement_action'] == 'WORD_START' and not note['symbol_risk'])
                chosen = client.portal.call(event, 'select_correction', bound,
                                            {'index': [note_index, 0], 'value': note['note']})
                token = state[screen.fns[events['select_correction']].outputs[0]._id]
                self.assertTrue(token, chosen['data'][-1])
                revision = review['summary']['draft_revision']
                corrected = client.portal.call(event, 'apply_correction',
                                               [None, None, *payloads, False, False, 100, None, 'CONFIRM',
                                                int(note['word_index']), 1, int(note['note']), True,
                                                'eng', 'auto', 'all', selection])
                self.assertEqual(revision + 1, manager.snapshot(job_id)['summary']['draft_revision'],
                                 corrected['data'][-1])
                recovered = client.portal.call(event, 'recover', [job_id, False, False, 100, 'all'])
                self.assertEqual([None, None, None], recovered['data'][14:17])
                restored = client.portal.call(event, 'restore_selection', [None])
                self.assertEqual(selection, restored['data'][-1].root)
                self.assertEqual('independent', restored['data'][1]['value'])
                self.assertEqual([[1, 1, 1], [3, 2, 2]], restored['data'][2]['value']['data'])
                changed = client.portal.call(event, 'change_selection', [[0, 2], 'parallel', rows])
                self.assertIsNone(manager.current_session_job(session))
                with patch.object(manager, 'export') as export:
                    blocked = client.portal.call(event, 'export',
                                                 [None, None, None, None, None, False, False, 100,
                                                  'eng', 'auto', 'all', changed['data'][-1].root])
                    export.assert_not_called()
                self.assertIn('입력 검사', blocked['data'][3])
        finally:
            if screen is not None:
                screen.close(verbose=False)
            self.assertEqual(before, [source.read_bytes() for source in sources])
            self.assertTrue(workspace.resolve().is_relative_to(base))
            self.assertNotEqual(workspace.resolve(), base)
            temporary.cleanup()


if __name__ == '__main__':
    unittest.main()
