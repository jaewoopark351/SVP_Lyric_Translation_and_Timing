"""Opt-in Train integration through Gradio's actual upload and component events.

Set TRAIN_GUI_INTEGRATION=1 and run python -m unittest tests.test_train_gui_lyrics.
TRAIN_INPUT_DIR locates the original three files. The test writes its three lyric
corrections into a temporary TXT. TRAIN_CORRECTED_TXT selects the documented
428-word performance TXT instead.
TRAIN_GUI_KEEP_RESULTS=1 preserves this run under work/gui-validation.
With that full performance TXT, TRAIN_GUI_QWEN=1 also exercises creating and
editing a fresh Qwen candidate, whose accepted text supplies all repetitions.
"""

import asyncio
from contextlib import ExitStack
from hashlib import sha256
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import gradio as gr
from fastapi import FastAPI
from fastapi.encoders import jsonable_encoder
from gradio.state_holder import SessionState
from starlette.testclient import TestClient

from svp_alignment.audio.model_catalog import HEAVY_MODEL, LARGE_ENGLISH_MODEL
from svp_alignment.audio.models import cached_model
from svp_alignment.jobs.manager import JobManager
from svp_alignment.project import read_project
from svp_alignment.ui.gradio_app import build_app
from svp_alignment.verification.lyrics_only import verify_lyrics_only
from svp_alignment.verification.preservation import file_hash


ROOT = Path(__file__).resolve().parents[1]
ORIGINAL_DIR = Path('E:/동영상_편집/AI_커버/Train - Shake Up Christmas ver 힝구')
SOURCE_HASHES = (
    '5007d1198894f4b032661c2402d64d1d755571165ed0693edcc12cdcc5ceafd0',
    '8142193cd6b55ade4f121cbc6a190323d642b3f3f2856707b6ad030f03aa7805',
    'eb8d1dfa2aec5665a6e5bc30ec484832422ecb088c46f0c16b24dd96b107ff2d',
)
FOCUS_TXT_HASH = '79255c2d6fb22525a48b57f198dc778439d0056371f0496a4150210d7c700f9b'
PERFORMANCE_TXT_HASH = 'a45b9ddca7fb9e254fa72de604d393e20ec12b70551a4ff1162fa4e31a561ca3'
FOCUS_NOTES = {
    272: (96.715, 'Give'), 282: (99.735, 'Tis'), 286: (100.960, 'to'),
    287: (101.295, 'smile'), 296: (104.735, 'style'), 297: (105.095, '-'),
    298: (105.435, 'And'), 299: (105.610, 'let'), 300: (105.920, 'me'),
}
TRACKS = [0, 2]
CHORUS_HEADS = (106, 138, 336, 372, 460, 488, 538, 571)


class GradioSession:
    """Send multipart files and dispatch events selected by the live component wiring."""

    def __init__(self, client, screen):
        self.client = client
        self.screen = screen
        self.hash = uuid4().hex
        self.state = SessionState(screen)
        config = screen.config
        self.ids = {c['props'].get('elem_id'): c['id'] for c in config['components']}
        self.values = {c['id']: c['props'].get('value') for c in config['components']}
        self.events = {(component, kind): event for event in config['dependencies']
                       for component, kind in event['targets']}

    def get(self, component):
        return self.values[self.ids[component]]

    def set(self, component, value):
        self.values[self.ids[component]] = value

    def trigger(self, component, kind='click'):
        event = self.events[self.ids[component], kind]

        async def dispatch():
            values = [self.values[i] for i in event['inputs']]
            return await self.screen.process_api(event['id'], values, state=self.state,
                                                 request=gr.Request(session_hash=self.hash),
                                                 session_hash=self.hash)

        result = self.client.portal.call(dispatch)
        for key, value in zip(event['outputs'], jsonable_encoder(result['data']), strict=True):
            if isinstance(value, dict) and value.get('__type__') == 'update':
                if 'value' in value:
                    self.values[key] = value['value']
            else:
                self.values[key] = value

    def upload(self, paths):
        with ExitStack() as streams:
            files = [('files', (p.name, streams.enter_context(p.open('rb')),
                                'application/octet-stream')) for p in paths]
            response = self.client.post('/gradio_api/upload', files=files)
        response.raise_for_status()
        for source, uploaded in zip(paths, response.json(), strict=True):
            component = source.suffix[1:] + '-upload'
            self.set(component, {'path': uploaded, 'orig_name': source.name,
                                 'meta': {'_type': 'gradio.FileData'}})
            self.trigger(component, 'upload')


@unittest.skipUnless(os.environ.get('TRAIN_GUI_INTEGRATION') == '1',
                     'Set TRAIN_GUI_INTEGRATION=1 to run against the real Train files and cached model')
class TrainGuiLyricsTests(unittest.TestCase):
    def test_reviewed_original_and_direct_txt_save_the_expected_notes(self):
        directory = Path(os.environ.get('TRAIN_INPUT_DIR', ORIGINAL_DIR))
        svp = directory / 'Train - Shake Up Christmas 여자 커버.svp'
        txt = directory / 'Train - Shake Up Christmas 가사.txt'
        wav = directory / '1_Train - Shake Up Christmas_(Vocals).wav'
        performance_txt = os.environ.get('TRAIN_CORRECTED_TXT')
        fixtures = (svp, txt, wav) + ((Path(performance_txt),) if performance_txt else ())
        hashes = SOURCE_HASHES + ((PERFORMANCE_TXT_HASH,) if performance_txt else ())
        missing = [str(p) for p in fixtures if not p.is_file()]
        if missing:
            self.skipTest('Unavailable Train inputs: ' + ', '.join(missing))
        if not cached_model(LARGE_ENGLISH_MODEL):
            self.skipTest('No cached English Large model')
        modes = ['direct_txt', 'edit_original']
        if os.environ.get('TRAIN_GUI_QWEN') == '1':
            if not performance_txt:
                self.skipTest('Set TRAIN_CORRECTED_TXT to the full performance TXT for the Qwen case')
            if not cached_model(HEAVY_MODEL):
                self.skipTest('No cached Qwen ASR and forced aligner for TRAIN_GUI_QWEN')
            modes.append('edit_asr')

        def verify_sources():
            self.assertEqual(hashes, tuple(file_hash(p) for p in fixtures))

        verify_sources()
        self.addCleanup(verify_sources)
        original = read_project(svp, uploaded=True)
        base = (ROOT / 'work' / 'gui-validation').resolve()
        base.mkdir(parents=True, exist_ok=True)
        if os.environ.get('TRAIN_GUI_KEEP_RESULTS') == '1':
            workspace = Path(tempfile.mkdtemp(prefix='train-', dir=base))
        else:
            temp = tempfile.TemporaryDirectory(prefix='train-', dir=base)
            self.addCleanup(temp.cleanup)
            workspace = Path(temp.name)
        if performance_txt:
            corrected = Path(performance_txt)
        else:
            corrected = workspace / 'Train - Shake Up Christmas 가사 교정.txt'
            data = txt.read_bytes()
            for old, new in ((b'Get my grandma', b'Give my grandma'),
                             (b'Tis the season of smile', b'Tis the season to smile'),
                             (b'Let me meet', b'And let me meet')):
                self.assertEqual(1, data.count(old))
                data = data.replace(old, new)
            self.assertEqual(FOCUS_TXT_HASH, sha256(data).hexdigest())
            corrected.write_bytes(data)
        corrected_text = corrected.read_text(encoding='utf-8-sig')
        source_word_count = 428 if performance_txt else 326
        manager = JobManager(root=workspace)
        environment = patch.dict(os.environ, {
            'GRADIO_TEMP_DIR': str(workspace / 'gradio-cache'),
            'GRADIO_ANALYTICS_ENABLED': 'False',
            'HF_HUB_OFFLINE': '1',
        })
        environment.start()
        self.addCleanup(environment.stop)

        async def construct():
            screen = build_app(manager=manager)
            app = gr.mount_gradio_app(FastAPI(), screen, path='/', ssr_mode=False,
                                      mcp_server=False, footer_links=[],
                                      allowed_paths=[str(workspace / 'outputs')])
            return screen, app

        screen, app = asyncio.run(construct())
        self.addCleanup(screen.close, verbose=False)
        output_hashes = []
        jobs = []
        with TestClient(app) as client:
            for mode in modes:
                with self.subTest(mode=mode):
                    session = GradioSession(client, screen)
                    source_txt = corrected if mode == 'direct_txt' else txt
                    session.upload((svp, source_txt, wav))
                    session.trigger('discover-tracks')
                    session.set('vocal-tracks', TRACKS)
                    session.trigger('vocal-tracks', 'input')
                    self.assertEqual({'track_indices': TRACKS, 'mode': 'sequence', 'ranges': {}},
                                     session.get('track-selection'))
                    if mode != 'direct_txt':
                        self.review_source(session, mode, txt, corrected_text)
                    session.trigger('inspect')
                    job = session.get('job-id')
                    self.assertTrue(job, session.get('status'))
                    self.assertNotIn(job, jobs)
                    jobs.append(job)
                    inspected = manager.snapshot(job)
                    self.assertEqual('READY', inspected['status'], inspected['error'])
                    inputs = inspected['input_summary']
                    self.assertEqual(629, inputs['note_count'])
                    self.assertEqual(source_word_count, inputs['word_count'])
                    self.assertEqual(LARGE_ENGLISH_MODEL, inputs['model_id'])
                    self.assertEqual('auto', inputs['model_choice'])
                    effective_txt = Path(inputs['paths'][1])
                    self.assertEqual(corrected_text, effective_txt.read_text(encoding='utf-8-sig'))
                    self.assertEqual([SOURCE_HASHES[0], file_hash(effective_txt), SOURCE_HASHES[2]],
                                     inputs['input_hashes'])
                    if mode != 'direct_txt':
                        lineage = inputs['lyrics_review']
                        expected_source = ('ASR candidate + explicit text review' if mode == 'edit_asr'
                                           else 'uploaded TXT + explicit text review')
                        self.assertEqual(expected_source, lineage['source'])
                        self.assertEqual((325, source_word_count),
                                         (lineage['original_word_count'], lineage['accepted_word_count']))
                        self.assertTrue(lineage['candidate_edited'])
                        self.assertEqual(list(SOURCE_HASHES),
                                         [p['sha256'] for p in lineage['original_inputs']])
                        self.assertEqual(file_hash(effective_txt), lineage['accepted_sha256'])
                    else:
                        self.assertNotIn('lyrics_review', inputs)
                        self.assertEqual(file_hash(corrected), file_hash(effective_txt))
                    session.trigger('run')
                    self.assertEqual('REVIEW_READY', manager.snapshot(job)['status'], session.get('status'))
                    session.trigger('export')
                    saved = JobManager(root=workspace).recover(job)
                    self.assertEqual('COMPLETED', saved['status'], session.get('status'))
                    self.assertEqual(428 if performance_txt else 406, saved['summary']['word_count'])
                    folder = workspace / 'outputs' / job
                    output = next(folder.glob('*.svp'))
                    files = session.get('downloads')
                    self.assertEqual({p.name for p in folder.iterdir()},
                                     {Path(f['path']).name for f in files})
                    download = next(f for f in files if Path(f['path']).name == output.name)
                    response = client.get('/gradio_api/file=' + download['path'])
                    response.raise_for_status()
                    self.assertEqual(file_hash(output), sha256(response.content).hexdigest())
                    self.check_export(original, output)
                    output_hashes.append(file_hash(output))
                    print(f'{mode}: {job}  {output}', flush=True)
        self.assertEqual(len(modes), len(output_hashes))
        self.assertEqual(1, len(set(output_hashes)))

    def review_source(self, session, mode, txt, corrected_text):
        if mode == 'edit_original':
            session.trigger('edit-uploaded-lyrics')
            self.assertEqual(txt.read_text(encoding='utf-8-sig'),
                             session.get('candidate-lyrics').replace('\r\n', '\n'))
        else:
            session.trigger('prepare-lyrics')
            self.assertTrue(session.get('candidate-lyrics'), session.get('candidate-info'))
        session.set('candidate-lyrics', corrected_text)
        session.trigger('candidate-lyrics', 'input')
        self.assertIs(session.get('candidate-confirmed'), False)
        session.set('candidate-confirmed', True)
        session.trigger('accept-lyrics')
        self.assertIn('검토·확정한 전곡 가사', session.get('preparation-status'))

    def check_export(self, original, path):
        exported = read_project(path, uploaded=True)
        self.assertTrue(verify_lyrics_only(original, exported.data, track_indices=TRACKS))
        before, after = (doc.target_notes(track_indices=TRACKS) for doc in (original, exported))
        self.assertEqual(629, len(before))
        self.assertEqual([r['locator'] for r in before], [r['locator'] for r in after])
        self.assertEqual(['Shake'] * 8, [after[number - 1]['lyrics'] for number in CHORUS_HEADS])
        for number, (seconds, lyric) in FOCUS_NOTES.items():
            row = after[number - 1]
            self.assertEqual(0, row['track_index'], number)
            self.assertAlmostEqual(seconds, row['start_s'], places=4, msg=f'note {number}')
            self.assertEqual(lyric, row['lyrics'], f'note {number} at {seconds}s')


if __name__ == '__main__':
    unittest.main()
