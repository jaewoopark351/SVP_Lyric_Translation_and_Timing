"""Expose the reviewed full TXT and completed SVP through normal File processing."""

import hashlib
import json
import os
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
os.environ['GRADIO_TEMP_DIR'] = str((ROOT/'work/gradio_cache').resolve())
os.environ['GRADIO_ANALYTICS_ENABLED'] = 'False'

import gradio as gr
from gradio.processing_utils import move_files_to_cache


def main():
    good = json.loads((ROOT/'work/gradio/23bfc8fc-e79a-4de8-b3ac-772494cedf72/manifest.json').read_text(encoding='utf-8'))
    blocked = json.loads((ROOT/'work/gradio/73ce7998-de46-4bac-8467-5f09480d035f/manifest.json').read_text(encoding='utf-8'))
    published = json.loads(Path(__file__).with_name('download-publication.json').read_text(encoding='utf-8'))
    paths = [Path(good['input_summary']['paths'][1]).resolve(strict=True),
             Path(published['files'][0]['path']).resolve(strict=True)]
    assert good['status'] == 'COMPLETED' and good['input_summary']['word_count'] == 188
    assert blocked['input_summary']['word_count'] == 109
    assert all(path.is_relative_to((ROOT/'outputs').resolve()) for path in paths)
    component = gr.File(file_count='multiple', render=False)
    payload = move_files_to_cache(component.postprocess([str(path) for path in paths]), component, postprocess=True)
    records = []
    for original, item in zip(paths, payload):
        url = 'http://127.0.0.1:28670' + quote(item['url'], safe='/:=')
        expected = hashlib.sha256(original.read_bytes()).hexdigest()
        with urlopen(url, timeout=10) as response:
            actual = response.read()
            status = response.status
        assert status == 200 and hashlib.sha256(actual).hexdigest() == expected
        records.append(dict(name=original.name, url=url, status=status, sha256=expected, bytes=len(actual)))
    report = dict(blocked_job=blocked['job_id'], blocked_words=109,
                  completed_job=good['job_id'], completed_words=188, downloads=records,
                  original_inputs_changed=False, production_code_changed=False)
    with Path(__file__).with_name('current-user-download-check.json').open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
