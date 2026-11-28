"""Opt in with ONESTEP_GUI_INTEGRATION=1. ONESTEP_GUI_KEEP_RESULTS=1 saves a normal GUI job."""

import asyncio
import csv
from hashlib import sha256
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import gradio as gr
from fastapi import FastAPI
from starlette.testclient import TestClient

from svp_alignment.alignment.source_lyrics import read_words
from svp_alignment.audio.model_catalog import HEAVY_MODEL, MULTILINGUAL_MODEL
from svp_alignment.audio.models import cached_model
from svp_alignment.jobs.manager import JobManager
from svp_alignment.project import read_project
from svp_alignment.ui.gradio_app import build_app
from svp_alignment.verification.lyrics_only import verify_lyrics_only
from svp_alignment.verification.preservation import file_hash
from tests.gradio_session import GradioSession


ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIR = Path('E:/동영상_편집/AI_커버/블루 아카이브 Antique Seraphim – 친구까지 OneStep (Korean Ver.) MV 힝구')
SOURCE_HASHES = {
    'Antique Seraphim – 친구까지 OneStep 여자 커버.svp':
        '4b9efb49fb81d77a03080793a75d32dbe2ba41babcc1abb5a31d23664afd6674',
    'Antique Seraphim – 친구까지 OneStep 가사.txt':
        '3e13b43033b4bf962ab273cf3b18b7a1f793600dbb2f76c94c162616a0fa557f',
    '1_Antique Seraphim – 친구까지 OneStep_(Vocals).wav':
        '144eb6d87523c490701ba62c078776d636cd61293f4aa63c382081e8875043e6',
}


@unittest.skipUnless(os.environ.get('ONESTEP_GUI_INTEGRATION') == '1',
                     'Set ONESTEP_GUI_INTEGRATION=1 to run the real OneStep GUI events')
class OneStepGuiLyricsTests(unittest.TestCase):
    def test_uploaded_longer_txt_only_places_the_performed_sections(self):
        base = Path(os.environ.get('ONESTEP_INPUT_DIR', SOURCE_DIR)).resolve()
        paths = tuple(base / name for name in SOURCE_HASHES)
        if not all(path.is_file() for path in paths):
            self.skipTest('OneStep 원본 3개가 없습니다. ONESTEP_INPUT_DIR을 확인하세요.')
        if not all(cached_model(model) for model in (HEAVY_MODEL, MULTILINGUAL_MODEL)):
            self.skipTest('다운로드 없이 실행할 Qwen 및 MMS 모델이 필요합니다.')

        def check_inputs():
            self.assertEqual(list(SOURCE_HASHES.values()), [file_hash(path) for path in paths])

        check_inputs()
        self.addCleanup(check_inputs)
        if os.environ.get('ONESTEP_GUI_KEEP_RESULTS') == '1':
            workspace = ROOT
        else:
            parent = (ROOT / 'work/gui-validation').resolve()
            parent.mkdir(parents=True, exist_ok=True)
            temporary = tempfile.TemporaryDirectory(prefix='onestep-', dir=parent)
            self.addCleanup(temporary.cleanup)
            workspace = Path(temporary.name).resolve()
        self.enter_environment(workspace)
        manager = JobManager(root=workspace)

        async def mount():
            screen = build_app(manager=manager)
            app = gr.mount_gradio_app(FastAPI(), screen, path='/', ssr_mode=False,
                                      mcp_server=False, footer_links=[],
                                      allowed_paths=[str(workspace / 'outputs')])
            return screen, app

        screen, app = asyncio.run(mount())
        self.addCleanup(screen.close, verbose=False)
        with TestClient(app) as client:
            session = GradioSession(client, screen)
            session.upload(paths)
            session.trigger('discover-tracks')
            self.assertEqual([0], session.get('track-selection')['track_indices'])
            session.trigger('inspect')
            job = session.get('job-id')
            self.assertTrue(job, session.get('status'))
            print(f'OneStep GUI job {job}', flush=True)
            snapshot = manager.snapshot(job)
            self.assertEqual('READY', snapshot['status'], snapshot['error'])
            summary = snapshot['input_summary']
            self.assertTrue(summary['compare_performance'])
            self.assertEqual((113, 199, MULTILINGUAL_MODEL),
                             (summary['word_count'], summary['note_count'], summary['model_id']))
            self.assertEqual(list(SOURCE_HASHES.values()), summary['input_hashes'])
            session.trigger('run')
            self.assertEqual('REVIEW_READY', manager.snapshot(job)['status'], session.get('status'))
            session.trigger('export')
            saved = JobManager(root=workspace).recover(job)
            self.assertEqual('COMPLETED', saved['status'], session.get('status'))
            self.assertEqual(69, saved['summary']['word_count'])
            folder = workspace / 'outputs' / job
            output, = folder.glob('*.svp')
            download, = (f for f in session.get('downloads') if Path(f['path']).name == output.name)
            response = client.get('/gradio_api/file=' + download['path'])
            response.raise_for_status()
            self.assertEqual(file_hash(output), sha256(response.content).hexdigest())
            self.check_export(paths, output)
            print(f'OneStep verified export {output}', flush=True)

    def enter_environment(self, workspace):
        environment = patch.dict(os.environ, {
            'GRADIO_TEMP_DIR': str(workspace / 'work/gradio_cache'),
            'GRADIO_ANALYTICS_ENABLED': 'False', 'HF_HUB_OFFLINE': '1',
        })
        environment.start()
        self.addCleanup(environment.stop)

    def check_export(self, paths, output):
        source, exported = read_project(paths[0]), read_project(output)
        self.assertTrue(verify_lyrics_only(source, exported.data, track_indices=[0]))
        self.assertEqual(source.suffix, exported.suffix)
        syllables = [note['lyrics'] for note in exported.target_notes()]
        self.assertEqual(199, len(syllables))
        expected = [word['source'] for word in read_words(paths[1]) if word['line'] <= 22]
        self.assertEqual(69, len(expected))
        csv_path, = output.parent.glob('*Lyric verification.csv')
        with csv_path.open(encoding='utf-8-sig', newline='') as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(expected, [row['txt_word'] for row in rows if row['note_numbers']])
        self.assertEqual(''.join(expected), ''.join(s for s in syllables if s != '-'))
        self.assertEqual(181, len(''.join(expected)))
        self.assertNotEqual('어디까지든', syllables[119])
        self.assertEqual(list('어디까지든'), syllables[188:193])
        self.assertEqual(list('있도록'), syllables[196:199])


if __name__ == '__main__':
    unittest.main()
