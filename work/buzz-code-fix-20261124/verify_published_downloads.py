"""Exercise completed recovery, normal File output processing and live downloads."""

import hashlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
from urllib.parse import quote
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
cache = (ROOT/'work/gradio_cache').resolve()
assert cache.is_relative_to(ROOT)
os.environ['GRADIO_TEMP_DIR'] = str(cache)
os.environ['GRADIO_ANALYTICS_ENABLED'] = 'False'

import gradio as gr
from gradio.processing_utils import move_files_to_cache
from svp_alignment.jobs.manager import JobManager
from svp_alignment.ui.callbacks import make_callbacks
from svp_alignment.project.document import SvpDocument
from svp_alignment.verification.lyrics_only import verify_lyrics_only


def main():
    report_path = Path(__file__).with_name('download-verification.json')
    if report_path.exists():
        raise FileExistsError(report_path)
    publication = json.loads(Path(__file__).with_name('download-publication.json').read_text(encoding='utf-8'))
    manager = JobManager(ROOT)
    request = SimpleNamespace(session_hash='published-download-verification-20261124')
    view = make_callbacks(manager)['recover'](publication['job_id'], False, False, 100, request)
    assert len(view) == 19 and view[9] == [item['path'] for item in publication['files']]
    snapshot = manager.snapshot(publication['job_id'])
    assert snapshot['status'] == 'COMPLETED'
    original = SvpDocument.read(snapshot['input_summary']['paths'][0], uploaded=True)
    output = SvpDocument.read(view[9][0])
    assert verify_lyrics_only(original, output.data)
    assert len(original.target_notes()) == len(output.target_notes()) == 477
    component = gr.File(file_count='multiple', render=False)
    processed = move_files_to_cache(component.postprocess(view[9]), component, postprocess=True)
    downloads = []
    for expected, item in zip(publication['files'], processed):
        path = Path(item['path']).resolve(strict=True)
        assert path.is_relative_to(cache)
        url = 'http://127.0.0.1:28670' + quote(item['url'], safe='/:=')
        with urlopen(url, timeout=20) as response:
            content = response.read()
            status = response.status
            disposition = response.headers.get('Content-Disposition', '')
        assert status == 200 and len(content) == expected['bytes']
        assert hashlib.sha256(content).hexdigest() == expected['sha256']
        downloads.append(dict(filename=path.name, url=url, cache_path=str(path), status=status,
                              bytes=len(content), sha256=expected['sha256'], content_disposition=disposition))
    assert len(downloads) == 4
    evidence = dict(job_id=publication['job_id'], status='PASS', completed_recovery_callback='PASS',
                    normal_gradio_file_output='PASS', live_http_downloads=downloads,
                    project_preservation='PASS: only original selected note lyrics changed', note_count=477,
                    browser_ui='NOT_VERIFIED: concurrent user input prevented switching the current Chrome tab',
                    synthesizer_v_open='NOT_RUN', synthesis_and_listening='NOT_RUN', overall='NOT_VERIFIED')
    report_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(evidence, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
