"""Opt-in Starlight recovery through a loopback Gradio server and its real models.

Set STARLIGHT_GUI_INTEGRATION=1 and STARLIGHT_INPUT_DIR to the original song folder.
STARLIGHT_GUI_KEEP_RESULTS=1 preserves the diagnostic job in the project. With it,
STARLIGHT_PREVIOUS_JOB may name an existing failed job to check read-only recovery.
The test confirms the supplied text as an input. It never confirms a note by ear.
"""

import asyncio
import json
import os
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

import httpx
import gradio as gr
from fastapi import FastAPI
from starlette.testclient import TestClient

from svp_alignment.alignment.source_lyrics import read_text, read_words
from svp_alignment.audio.model_catalog import HEAVY_MODEL, MULTILINGUAL_MODEL
from svp_alignment.audio.models import cached_model
from svp_alignment.jobs.manager import JobManager
from svp_alignment.jobs.state import LEGACY_LYRICS_MISMATCH
from svp_alignment.project import read_project
from svp_alignment.ui.gradio_app import build_app
from svp_alignment.verification.lyrics_only import verify_lyrics_only
from svp_alignment.verification.preservation import file_hash
from tests.gradio_session import GradioSession
from tests import test_general_jobs, test_multitrack_jobs


ROOT = Path(__file__).resolve().parents[1]
INPUTS = {
    '트리니티 자경단 - Starlight Connect MV 여자 커버.svp':
        '412cc3ce111c67281afced859c8b1938d7aba80823ef73d80a1f389cedd93821',
    '트리니티 자경단 - Starlight Connect 가사.txt':
        '1d92e8a457318528d870e56582c3babf551e0e1dba5b0b418c798d15909adc94',
    '1_트리니티 자경단 - Starlight Connect MV_(Vocals).wav':
        '3b6c3a466f7004adbf60886b913a8f71fe4a0c14d62e91c75945fab7fe259748',
}


class StarlightGuiRecoveryTests(unittest.TestCase):
    def test_legacy_failed_upload_recovers_selected_track_and_reinspects_without_new_upload(self):
        test_general_jobs.GeneralJobTests.setUp(self)
        self.addCleanup(test_general_jobs.GeneralJobTests.tearDown, self)
        test_multitrack_jobs.MultitrackJobTests.make_tracks(self)
        self.paths[1].write_text('햇살 아래서\n', encoding='utf-8')
        self.expected_input_bytes[1] = self.paths[1].read_bytes()
        manager = JobManager(root=self.workspace)
        environment = patch.dict(os.environ, {
            'GRADIO_TEMP_DIR': str(self.workspace / 'work/gradio_cache'),
            'GRADIO_ANALYTICS_ENABLED': 'False',
        })
        environment.start()
        self.addCleanup(environment.stop)

        async def mount():
            screen = build_app(manager=manager)
            app = gr.mount_gradio_app(FastAPI(), screen, path='/', ssr_mode=False,
                                      mcp_server=False, footer_links=[])
            return screen, app

        screen, app = asyncio.run(mount())
        self.addCleanup(screen.close, verbose=False)
        with TestClient(app) as client:
            GradioSession(client, screen).upload(self.paths)
            retained = tuple(next((self.workspace / 'work/uploads').glob('*/' + p.name)) for p in self.paths)
            previous = self.manager.inspect(*retained, compare_performance=True,
                                            selection={'track_indices': [2], 'mode': 'sequence'})
            self.assertEqual('READY', previous['status'], previous['error'])
            old_id = previous['job_id']
            manifest = self.manager.store.job_folder(old_id) / 'manifest.json'
            persisted = self.manager.store.load_manifest(old_id)
            persisted.update(status='FAILED', stage='작업 실패', error=LEGACY_LYRICS_MISMATCH)
            manifest.write_text(json.dumps(persisted), encoding='utf-8')
            self.recover_and_reinspect(GradioSession(client, screen), manager, old_id, self.paths, [2])

    @unittest.skipUnless(os.environ.get('STARLIGHT_GUI_INTEGRATION') == '1',
                         'Set STARLIGHT_GUI_INTEGRATION=1 to run local Starlight audio inference')
    def test_uncertain_performance_opens_original_for_review_and_resume(self):
        folder = Path(os.environ['STARLIGHT_INPUT_DIR']).resolve(strict=True)
        paths = tuple(folder / name for name in INPUTS)
        hashes = list(INPUTS.values())
        self.assertEqual(hashes, [file_hash(p) for p in paths])
        self.addCleanup(lambda: self.assertEqual(hashes, [file_hash(p) for p in paths]))
        self.assertTrue(all(cached_model(m) for m in (HEAVY_MODEL, MULTILINGUAL_MODEL)),
                        'Starlight integration requires the local Qwen and MMS model caches')
        workspace = ROOT
        if os.environ.get('STARLIGHT_GUI_KEEP_RESULTS') != '1':
            parent = (ROOT / 'work/gui-validation').resolve()
            parent.mkdir(parents=True, exist_ok=True)
            temporary = tempfile.TemporaryDirectory(prefix='starlight-', dir=parent)
            self.addCleanup(temporary.cleanup)
            workspace = Path(temporary.name)
        environment = patch.dict(os.environ, {
            'GRADIO_TEMP_DIR': str(workspace / 'work/gradio_cache'),
            'GRADIO_ANALYTICS_ENABLED': 'False', 'HF_HUB_OFFLINE': '1',
        })
        environment.start()
        self.addCleanup(environment.stop)
        manager = JobManager(root=workspace)
        screen = build_app(manager=manager)
        self.addCleanup(screen.close, verbose=False)
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        _, url, _ = screen.launch(server_name='127.0.0.1', server_port=port, share=False,
                                  prevent_thread_lock=True, inbrowser=False, quiet=True)
        expected = read_text(paths[1]).splitlines()
        with httpx.Client(base_url=url, timeout=1800.0, trust_env=False) as client:
            historical = os.environ.get('STARLIGHT_PREVIOUS_JOB')
            if workspace == ROOT and historical:
                historical_new = self.recover_and_reinspect(GradioSession(client, screen), manager,
                                                            historical, paths, [0])
                print(f'Starlight historical recovery {historical} -> {historical_new}', flush=True)
            session = GradioSession(client, screen)
            session.upload(paths)
            session.trigger('discover-tracks')
            self.assertEqual([0], session.get('track-selection')['track_indices'])
            session.trigger('inspect')
            first = session.get('job-id')
            self.assertTrue(first, session.get('status'))
            print(f'Starlight fresh comparison {first}', flush=True)
            before = manager.snapshot(first)
            self.assertEqual('READY', before['status'], before['error'])
            self.assertEqual(hashes, before['input_summary']['input_hashes'])
            updates = session.trigger('run')
            self.assertEqual('LYRICS_REVIEW_REQUIRED', manager.snapshot(first)['status'], session.get('status'))
            self.check_review(session, expected, updates)
            self.assertFalse(manager.store.result_folder(first).exists())
            session.set('candidate-confirmed', True)
            session.trigger('accept-lyrics')
            self.assertIn('확정', session.get('preparation-status'))
            session.trigger('inspect')
            resumed = session.get('job-id')
            self.assertTrue(resumed, session.get('status'))
            self.assertNotEqual(first, resumed)
            summary = manager.snapshot(resumed)['input_summary']
            self.assertEqual(MULTILINGUAL_MODEL, summary['model_id'])
            self.assertEqual((156, 484), (summary['word_count'], summary['note_count']))
            self.assertEqual(expected, read_text(Path(summary['paths'][1])).splitlines())
            lineage = summary['lyrics_review']
            self.assertEqual('uploaded TXT + explicit text review', lineage['source'])
            self.assertEqual(hashes, [record['sha256'] for record in lineage['original_inputs']])
            print(f'Starlight confirmed text / MMS {resumed}', flush=True)
            session.trigger('run')
            review = manager.snapshot(resumed)
            self.assertEqual('REVIEW_READY', review['status'], session.get('status'))
            self.assertFalse((manager.store.job_folder(resumed) / 'performance-comparison').exists())
            self.assertEqual([word['source'] for word in read_words(paths[1])],
                             [row['txt_word'] for row in review['lyric_rows']])
            self.assertEqual(0, review['summary']['confirmed_notes'])
            session.trigger('export')
            self.assertEqual('COMPLETED', manager.snapshot(resumed)['status'], session.get('status'))
            reload = GradioSession(client, screen)
            reload.set('recover-id', resumed)
            reload.trigger('recover')
            self.assertEqual(resumed, reload.get('job-id'), reload.get('status'))
            download, = (f for f in reload.get('downloads') if Path(f['path']).suffix == '.svp')
            response = client.get('/gradio_api/file=' + download['path'])
            response.raise_for_status()
            result, = manager.store.result_folder(resumed).glob('*.svp')
            self.assertEqual(result.read_bytes(), response.content)
            original, output = (read_project(p, uploaded=True) for p in (paths[0], result))
            self.assertEqual(484, len(output.target_notes()))
            self.assertTrue(verify_lyrics_only(original, output.data, track_indices=[0]))
            self.assertEqual(original.suffix, output.suffix)
            saved = JobManager(root=workspace).recover(resumed)
            self.assertEqual('NOT_VERIFIED', saved['summary']['overall'])
            print(f'Starlight diagnostic export {result}', flush=True)

    def check_review(self, session, expected, updates):
        for accordion in ('source-inputs', 'lyrics-review'):
            self.assertIs(updates[session.ids[accordion]]['open'], True)
        self.assertEqual(expected, session.get('candidate-lyrics').splitlines(), session.get('status'))
        self.assertIs(session.get('candidate-confirmed'), False)
        self.assertTrue(session.get('preparation-token'))

    def recover_and_reinspect(self, session, manager, previous, paths, tracks):
        manifest = manager.store.job_folder(previous) / 'manifest.json'
        original_hash = file_hash(manifest)
        self.addCleanup(lambda: self.assertEqual(original_hash, file_hash(manifest)))
        session.set('recover-id', previous)
        updates = session.trigger('recover')
        self.assertEqual('LYRICS_REVIEW_REQUIRED', manager.snapshot(previous)['status'])
        expected = read_text(paths[1]).splitlines()
        self.check_review(session, expected, updates)
        self.assertEqual(tracks, session.get('vocal-tracks'))
        self.assertEqual(tracks, session.get('track-selection')['track_indices'])
        for field in ('svp', 'txt', 'wav'):
            self.assertIsNone(session.get(field + '-upload'))
        session.set('candidate-confirmed', True)
        session.trigger('accept-lyrics')
        self.assertIn('확정', session.get('preparation-status'))
        session.trigger('inspect')
        new = session.get('job-id')
        self.assertTrue(new, session.get('status'))
        self.assertNotEqual(new, previous)
        snapshot = manager.snapshot(new)
        self.assertEqual('READY', snapshot['status'], snapshot['error'])
        inspected = snapshot['input_summary']
        self.assertEqual(MULTILINGUAL_MODEL, inspected['model_id'])
        self.assertEqual(tracks, inspected['selection']['track_indices'])
        self.assertEqual(expected, read_text(inspected['paths'][1]).splitlines())
        lineage = inspected['lyrics_review']
        self.assertEqual('uploaded TXT + explicit text review', lineage['source'])
        self.assertEqual([file_hash(path) for path in paths],
                         [record['sha256'] for record in lineage['original_inputs']])
        return new
