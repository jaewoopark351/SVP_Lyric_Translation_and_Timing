"""Actual DNA GUI transport and fresh model run in a preserved nested workspace."""

import asyncio
from contextlib import ExitStack
import csv
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import traceback
from uuid import uuid4
import wave

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
BASE = Path(__file__).resolve().parent
RUN = (BASE / ('run-' + uuid4().hex)).resolve()
assert RUN.is_relative_to(ROOT / 'work')
RUN.mkdir()
WORKSPACE = (RUN / 'test-project').resolve()
WORKSPACE.mkdir()
os.environ['GRADIO_TEMP_DIR'] = str(RUN / 'gradio-cache')
os.environ['GRADIO_ANALYTICS_ENABLED'] = 'False'

from fastapi import FastAPI
import gradio as gr
from gradio.state_holder import SessionState
from starlette.testclient import TestClient

from svp_alignment.jobs.manager import JobManager
from svp_alignment.jobs.uploads import UploadStore
from svp_alignment.project import read_project
from svp_alignment.ui.gradio_app import build_app
from svp_alignment.verification.lyrics_only import verify_lyrics_only
from svp_alignment.verification.preservation import file_hash


EXPECTED = [
    '97cd39cee31e93b2682eef65fa130bc66496fba03525e8c1ce1d79134e8785e7',
    'd0e29358979b1b731b18a11e455040fb74a83efd44fdf7e4c214f1cdc39aff19',
    'e55c1e4259be717ffcf2ebac4e2cdd34117ada7f44bb8555533cb8937f5890a3',
]
paths = [Path(value) for value in json.loads((ROOT / 'work/dna-end-to-end-20261119/whisper-original.json')
                                           .read_text(encoding='utf-8'))['paths']]
assert [file_hash(path) for path in paths] == EXPECTED
events_log = []
result = dict(workspace=str(WORKSPACE), input_paths=list(map(str, paths)), input_hashes=EXPECTED,
              no_inference_mocks=True, actual_gui_transport='IN_PROGRESS', normality='NOT_VERIFIED',
              physical_browser='NOT_RUN_USER_ESC_STOPPED', actual_studio_open='NOT_RUN',
              listening='NOT_RUN', overall='NOT_VERIFIED')


def save(name, value):
    (RUN / name).write_text(json.dumps(value, ensure_ascii=False, indent=2,
                                      default=lambda item: item.model_dump() if hasattr(item, 'model_dump') else str(item)),
                            encoding='utf-8')


def log(stage, **details):
    item = dict(stage=stage, elapsed_s=round(time.perf_counter() - started, 3), **details)
    events_log.append(item)
    save('events.json', events_log)
    print(json.dumps(item, ensure_ascii=True), flush=True)


started = time.perf_counter()
manager = JobManager(root=WORKSPACE)
store = UploadStore(WORKSPACE)
screen = None


async def construct():
    screen = build_app(manager=manager, upload_store=store)
    asgi = gr.mount_gradio_app(FastAPI(), screen, path='/', ssr_mode=False, mcp_server=False,
                              allowed_paths=[], footer_links=[])
    return screen, asgi


try:
    log('begin', run_path=str(RUN), source_hashes='PASS')
    screen, asgi_app = asyncio.run(construct())
    with TestClient(asgi_app) as client:
        with ExitStack() as streams:
            files = [('files', (path.name, streams.enter_context(path.open('rb')), 'application/octet-stream'))
                     for path in paths]
            uploaded = client.post('/gradio_api/upload', files=files)
        assert uploaded.status_code == 200, uploaded.text
        cache_paths = uploaded.json()
        assert len(cache_paths) == 3
        payloads = []
        for source, filename, expected in zip(paths, cache_paths, EXPECTED):
            assert Path(filename).resolve().is_relative_to(RUN / 'gradio-cache')
            assert Path(filename).name == source.name
            assert file_hash(filename) == expected
            payloads.append(dict(path=filename, orig_name=source.name, meta={'_type': 'gradio.FileData'}))
        log('multipart_upload', http_status=uploaded.status_code, files=cache_paths, hash_check='PASS')
        state = SessionState(screen)
        session_id = 'actual-dna-transport-' + uuid4().hex
        request = gr.Request(session_hash=session_id)
        functions = {fn.fn.__name__: index for index, fn in screen.fns.items()}

        async def event(name, values, selection=None):
            return await screen.process_api(functions[name], values, state=state, request=request,
                                             session_hash=session_id,
                                             event_data=gr.SelectData(None, selection) if selection is not None else None)

        for kind, payload in zip(('svp', 'txt', 'wav'), payloads):
            response = client.portal.call(event, 'upload_' + kind, [payload])
            save('upload-' + kind + '.json', response)
            assert '파일 보관 완료' in response['data'][3], response['data'][3]
        assert len(list((WORKSPACE / 'work/uploads').glob('*/manifest.json'))) == 3
        log('upload_store_callbacks', managed_immutable_copies='PASS')

        discovery = client.portal.call(event, 'discover_tracks', [payloads[0]])
        save('discover.json', discovery)
        selection = discovery['data'][-1]
        if hasattr(selection, 'root'):
            selection = selection.root
        assert isinstance(selection, dict), discovery['data'][3]
        assert selection['track_indices'] == [0] and selection['mode'] == 'sequence', selection
        log('discover_single_vocal_auto_selected', selection=selection)

        inspected = client.portal.call(event, 'inspect_inputs',
                                       [*payloads, False, False, 100, 'auto', 'auto', 'all', selection])
        save('inspect-response.json', inspected)
        job_id = state[screen.fns[functions['inspect_inputs']].outputs[0]._id]
        assert job_id, inspected['data'][3]
        ready = manager.snapshot(job_id)
        save('ready-snapshot.json', ready)
        assert ready['status'] == 'READY', ready.get('error')
        assert ready['input_summary']['operation'] == 'lyrics_only'
        assert ready['input_summary']['model_choice'] == 'auto'
        assert ready['input_summary']['model_id'] == 'MMS_FA'
        assert ready['input_summary']['placement_policy'] == 'multi_track_flows_v1'
        assert ready['input_summary']['selection']['track_indices'] == [0]
        assert ready['input_summary']['note_count'] == 625
        assert ready['input_summary']['word_count'] == 261
        for kind, filename, expected in zip(('svp', 'txt', 'wav'), ready['input_summary']['paths'], EXPECTED):
            assert store.managed(filename, kind) and file_hash(filename) == expected
        assert not (manager.store.job_folder(job_id) / 'audio/result.json').exists()
        log('inspect', job_id=job_id, state='READY', model='MMS_FA', branch='single-selected-multitrack',
             selected_note_count=625, source_word_count=261)

        bound = [None, None, *payloads, False, False, 100, 'auto', 'auto', 'all', selection]
        log('run_begin', inference='FRESH_REAL_MODEL_REQUEST')
        executed = client.portal.call(event, 'run', bound)
        save('run-response.json', executed)
        review = manager.snapshot(job_id)
        save('review-snapshot.json', review)
        assert review['status'] == 'REVIEW_READY', review.get('error') or executed['data'][3]
        assert review['summary']['provenance']['cache_reused'] is False
        assert review['summary']['provenance']['model_id'] == 'MMS_FA'
        assert len(review['comparison_rows']) == 625 and len(review['lyric_rows']) == 261
        assert all(row['old_start_s'] == row['new_start_s'] and row['old_end_s'] == row['new_end_s']
                   for row in review['comparison_rows'])
        log('run_end', state=review['status'], summary=review['summary'])

        selected = client.portal.call(event, 'select_note', bound, {'index': [0, 0], 'value': 1})
        first, last = selected['data']
        assert isinstance(first, (int, float)) and last > first
        preview = client.portal.call(event, 'preview',
                                     [None, None, *payloads, first, last, 'auto', 'auto', 'all', selection])
        save('preview-response.json', preview)
        assert preview['data'][0], preview['data'][1]
        clip = Path(preview['data'][0]['path'])
        assert clip.is_file()
        with wave.open(str(clip), 'rb') as cropped, wave.open(str(paths[2]), 'rb') as original:
            original.setpos(round(first * original.getframerate()))
            expected_frames = original.readframes(round(last * original.getframerate()) - round(first * original.getframerate()))
            assert cropped.readframes(cropped.getnframes()) == expected_frames
        log('preview', start_s=first, end_s=last, source_pcm_samples='PASS', clip=str(clip))

        exported = client.portal.call(event, 'export', bound)
        save('export-response.json', exported)
        published = manager.snapshot(job_id)
        save('published-snapshot.json', published)
        assert published['status'] == 'COMPLETED', published.get('error') or exported['data'][3]
        assert len(published['files']) == 4
        for filename in published['files']:
            assert Path(filename).resolve().is_relative_to(WORKSPACE / 'outputs')
            assert Path(filename).stat().st_size > 0
        output_project = read_project(published['files'][0], uploaded=True)
        source_project = read_project(paths[0], uploaded=True)
        assert output_project.suffix == source_project.suffix
        assert verify_lyrics_only(source_project, output_project.data, track_indices=[0])
        old, new = source_project.target_notes(), output_project.target_notes()
        assert len(old) == len(new) == 625
        assert [(n['note_id'], n['onset'], n['duration'], n['pitch'], n['detune'], n['locator']) for n in old] == [
            (n['note_id'], n['onset'], n['duration'], n['pitch'], n['detune'], n['locator']) for n in new]
        csv_lengths = []
        for filename in published['files'][1:3]:
            with Path(filename).open(encoding='utf-8-sig', newline='') as stream:
                csv_lengths.append(len(list(csv.DictReader(stream))))
        assert csv_lengths == [625, 261], csv_lengths
        assert 'NOT_VERIFIED' in Path(published['files'][3]).read_text(encoding='utf-8')
        downloads = exported['data'][9]
        assert len(downloads) == 4
        http_roundtrip = []
        for entry, filename in zip(downloads, published['files']):
            url = entry.get('url') or '/gradio_api/file=' + entry['path']
            response = client.get(url)
            assert response.status_code == 200, (url, response.status_code)
            digest = hashlib.sha256(response.content).hexdigest()
            assert digest == file_hash(filename)
            http_roundtrip.append(dict(filename=filename, status=response.status_code, sha256=digest))
        log('export_and_http_download', state='COMPLETED', forbidden_fields='PASS', order_and_melody='PASS',
             csv_rows=csv_lengths, artifacts=http_roundtrip, ui_status=exported['data'][3])

        recovered = client.portal.call(event, 'recover', [job_id, False, False, 100, 'all'])
        save('recover-response.json', recovered)
        assert recovered['data'][14:17] == [None, None, None]
        fresh_manager = JobManager(root=WORKSPACE)
        restored = fresh_manager.recover(job_id)
        save('recovered-fresh-manager.json', restored)
        assert restored['status'] == 'COMPLETED'
        assert restored['summary'] == published['summary']
        assert restored['artifact_hashes'] == published['artifact_hashes']
        # CSV is the persisted review transport and intentionally restores
        # scalar cells as strings; compare its exact serialized cell contract.
        def csv_cells(rows):
            return [{key: '' if value is None else str(value) for key, value in row.items()} for row in rows]
        assert restored['comparison_rows'] == csv_cells(published['comparison_rows'])
        assert restored['lyric_rows'] == csv_cells(published['lyric_rows'])
        log('recover', gui_state='COMPLETED', fresh_manager_disk_reload='PASS', input_file_outputs_cleared=True)

        missing = [row for row in review['lyric_rows'] if not str(row.get('note_numbers', '')).strip()]
        placeholders = [row for row in review['comparison_rows']
                        if row.get('placement_action') == 'UNASSIGNED_ORIGINAL'
                        and str(row.get('new_lyrics', '')).strip().casefold() in ('la', '-')]
        compressed = [row for row in review['comparison_rows'] if len(str(row.get('syllable_ids', '')).split()) > 1
                      and row.get('placement_action') != 'CONTINUE']
        result.update(actual_gui_transport='PASS', publication='PASS', source_preservation='PASS',
                      forbidden_svp_fields='PASS', notes_count_order_melody='PASS', artifacts_roundtrip='PASS',
                      recovery='PASS', job_id=job_id, intermediate_files=published['files'],
                      placement=dict(source_words=261, placed_words=261 - len(missing), missing_words=len(missing),
                                     unassigned_placeholders=len(placeholders), compressed_attack_notes=len(compressed),
                                     missing_details=missing, placeholder_note_numbers=[row['note'] for row in placeholders]),
                      normality='FAIL' if missing or placeholders else 'NOT_VERIFIED',
                      normality_reason='Missing source words or retained original placeholder notes remain.' if missing or placeholders
                      else 'Publication and exact preservation do not establish heard pronunciation/timing quality.')
except BaseException as error:
    result.update(actual_gui_transport='FAIL', error=repr(error), traceback=traceback.format_exc())
    log('failure', error=repr(error))
finally:
    if screen is not None:
        screen.close(verbose=False)
    final_hashes = [file_hash(path) for path in paths]
    result.update(source_hashes_after=final_hashes, elapsed_s=round(time.perf_counter() - started, 3))
    assert final_hashes == EXPECTED, 'External source inputs changed.'
    save('result.json', result)
    (BASE / 'latest-run.txt').write_text(str(RUN), encoding='utf-8')
    print(json.dumps({key: value for key, value in result.items() if key not in ('traceback', 'placement')}, ensure_ascii=True), flush=True)
    print(RUN / 'result.json', flush=True)
