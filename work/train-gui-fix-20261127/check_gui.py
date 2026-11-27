"""Exercise the running local Gradio app with the actual Train uploads."""

import argparse
from contextlib import ExitStack
import csv
import hashlib
import json
from pathlib import Path
import sys
from urllib.parse import urljoin
from uuid import uuid4

import requests


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from svp_alignment.jobs.manager import JobManager
from svp_alignment.project import read_project
from svp_alignment.verification.lyrics_only import verify_lyrics_only
from svp_alignment.verification.preservation import file_hash

BASE = Path(__file__).resolve().parent
ORIGINALS = Path('E:/동영상_편집/AI_커버/Train - Shake Up Christmas ver 힝구')
SOURCES = [ORIGINALS / name for name in (
    'Train - Shake Up Christmas 여자 커버.svp', 'Train - Shake Up Christmas 가사.txt',
    '1_Train - Shake Up Christmas_(Vocals).wav')]
BASELINE = ROOT / 'outputs/325b7bb9-dd90-4bcd-9a15-54fa0a23ce6a'
TRACKS = [0, 2]


class BrowserSession:
    def __init__(self, url):
        self.url = url
        self.connection = requests.Session()
        self.session = uuid4().hex
        cfg = self.connection.get(url + '/config', timeout=10).json()
        self.ids = {c['props'].get('elem_id'): c['id'] for c in cfg['components']}
        self.values = {c['id']: c['props'].get('value') for c in cfg['components']}
        self.events = {(target, kind): fn for fn in cfg['dependencies']
                       for target, kind in fn['targets']}
        self.app_id = cfg['app_id']

    def upload(self, sources):
        with ExitStack() as stack:
            files = [('files', (path.name, stack.enter_context(path.open('rb')),
                                'application/octet-stream')) for path in sources]
            response = self.connection.post(self.url + '/gradio_api/upload', files=files, timeout=120)
            response.raise_for_status()
        for source, path in zip(sources, response.json(), strict=True):
            assert file_hash(source) == file_hash(path)
            name = source.suffix[1:] + '-upload'
            self.values[self.ids[name]] = {'path': path, 'orig_name': source.name,
                                          'meta': {'_type': 'gradio.FileData'}}
            self.trigger(name, 'upload')

    def trigger(self, elem_id, kind='click'):
        target = self.ids[elem_id]
        event = self.events[target, kind]
        body = dict(data=[self.values[i] for i in event['inputs']], fn_index=event['id'],
                    trigger_id=target, session_hash=self.session)
        if event['queue'] is False:
            response = self.connection.post(self.url + '/gradio_api/run/predict', json=body, timeout=900)
            response.raise_for_status()
            values = response.json()['data']
        else:
            response = self.connection.post(self.url + '/gradio_api/queue/join', json=body, timeout=30)
            response.raise_for_status()
            event_id = response.json()['event_id']
            with self.connection.get(self.url + '/gradio_api/queue/data',
                                     params={'session_hash': self.session}, stream=True, timeout=900) as stream:
                stream.raise_for_status()
                values = None
                for line in stream.iter_lines(chunk_size=65536):
                    if not line.startswith(b'data:'):
                        continue
                    message = json.loads(line[5:])
                    if message.get('event_id') == event_id and message['msg'] == 'process_completed':
                        assert message['success'], message['output']
                        values = message['output']['data']
                if values is None:
                    raise RuntimeError(f'Queue closed before {elem_id} completed')
        for key, value in zip(event['outputs'], values, strict=True):
            if isinstance(value, dict) and value.get('__type__') == 'update':
                if 'value' in value:
                    self.values[key] = value['value']
            else:
                self.values[key] = value
        print(elem_id, str(self.values[self.ids['status']])[:180], flush=True)

    def get(self, elem_id):
        return self.values[self.ids[elem_id]]


def csv_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def compare(before, after):
    assert before.suffix == after.suffix
    assert verify_lyrics_only(before, after.data, track_indices=TRACKS)
    old, new = [document.target_notes(track_indices=TRACKS) for document in (before, after)]
    invariants = ('note_id', 'locator', 'reference_path', 'track_index', 'pitch', 'detune', 'onset', 'duration')
    assert len(old) == len(new) == 629
    assert all(tuple(a[k] for k in invariants) == tuple(b[k] for k in invariants)
               for a, b in zip(old, new))
    return len({(n['group_id'], n['note_id']) for n in new})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', default=28670, type=int)
    args = parser.parse_args()
    url = f'http://127.0.0.1:{args.port}'
    hashes = [file_hash(p) for p in SOURCES]
    gui = BrowserSession(url)
    gui.upload(SOURCES)
    gui.trigger('discover-tracks')
    gui.values[gui.ids['vocal-tracks']] = TRACKS
    gui.trigger('vocal-tracks', 'input')
    assert gui.get('track-selection') == {'track_indices': TRACKS, 'mode': 'sequence', 'ranges': {}}
    gui.trigger('inspect')
    job = gui.get('job-id')
    folder = ROOT / 'work/gradio' / job
    manifest_path = folder / 'manifest.json'

    def manifest():
        return json.loads(manifest_path.read_text(encoding='utf8'))

    ready = manifest()
    assert ready['status'] == 'READY', ready['error']
    assert ready['input_summary']['input_hashes'] == hashes
    assert ready['input_summary']['word_count'] == 325
    assert ready['input_summary']['note_count'] == 629
    print('job', job, 'input verified', flush=True)
    gui.trigger('run')
    review = manifest()
    assert review['status'] == 'REVIEW_READY', review['error']
    gui.trigger('export')
    exported = manifest()
    assert exported['status'] == 'COMPLETED', exported['error']
    saved = ROOT / 'outputs' / job
    downloads = gui.get('downloads')
    assert len(downloads) == 4
    for entry in downloads:
        response = gui.connection.get(urljoin(url, entry['url']), timeout=90)
        response.raise_for_status()
        assert hashlib.sha256(response.content).hexdigest() == file_hash(saved / Path(entry['path']).name)

    # Recovery must work across a new browser session and a new manager instance.
    other = BrowserSession(url)
    other.values[other.ids['recover-id']] = job
    other.trigger('recover')
    assert other.get('job-id') == job and len(other.get('downloads')) == 4
    disk = JobManager(root=ROOT).recover(job)
    assert disk['status'] == 'COMPLETED'
    assert disk['artifact_hashes'] == exported['artifact_hashes']
    assert disk['summary'] == exported['summary']
    svp = next(saved.glob('*.svp'))
    identities = compare(read_project(SOURCES[0], uploaded=True), read_project(svp, uploaded=True))
    assert hashes == [file_hash(p) for p in SOURCES]
    rows = csv_rows(next(saved.glob('*Note comparison.csv')))
    old = csv_rows(next(BASELINE.glob('*Note comparison.csv')))
    lyrics = csv_rows(next(saved.glob('*Lyric verification.csv')))
    by_number = {row['note']: row for row in rows}
    cross = []
    for row in rows:
        if row['new_lyrics'] not in ('+', '-') or not row['owner_note_number']:
            continue
        owner = by_number[row['owner_note_number']]
        if owner['track_index'] != row['track_index'] or owner['group_id'] != row['group_id']:
            cross.append(row['note'])
    assert not cross

    def cut(records, start, stop, track=None):
        return [r['new_lyrics'] for r in records if start <= float(r['new_start_s']) < stop
                and (track is None or int(r['track_number']) == track)]

    ranges = [(114.34, 118.94, 1), (117.33, 120.251, 3), (120.254, 123.16, 1),
              (123.16, 128, 1), (128.26, 131.17, 1), (226.8, 230, 1)]
    missing = [r['txt_word'] for r in lyrics if not r['note_numbers']]
    shake_starts = [float(r['new_start_s']) for r in rows if r['new_lyrics'].casefold() == 'shake']
    reference_starts = (38.33, 49.28, 117.27, 128.23, 164.06, 175.01, 196.22, 207.18)
    first_half = ['shake', 'it', 'up', 'shake', 'up', 'the', 'happiness', '+', '+']
    second_half = ['wake', 'it', 'up', 'wake', 'up', 'the', 'happiness', '+', '+']
    phrase_checks = {
        'all_eight_chorus_starts_within_0.35_s':
            all(min((abs(x - target) for x in shake_starts), default=999) < .35
                for target in reference_starts),
        'secondary_nine_text_and_symbols':
            [s.casefold() for s in cut(rows, 117.33, 120.251, 3)] == first_half,
        'main_next_nine_text_and_symbols':
            [s.casefold() for s in cut(rows, 120.254, 123.16, 1)] == second_half,
        'verse_tail_completed_before_chorus_handoff':
            {'happiness', 'with', 'me'}.issubset(s.casefold() for s in cut(rows, 115.0, 118.951, 1)),
    }
    result = dict(url=url, app_id=gui.app_id, job=job, svp=str(svp), immutable_ids=identities,
                  source_sha256=hashes, downloads_verified=4, fresh_session_and_disk_recovery=True,
                  summary={k: disk['summary'].get(k) for k in (
                      'word_count', 'source_word_count', 'unplaced_words', 'unresolved_notes',
                      'unknown_words', 'symbol_risks', 'preservation', 'parse', 'overall')},
                  words_in_csv=len(lyrics), cross_track_continuations=cross, unplaced_words=missing,
                  audible_reference_checks=phrase_checks,
                  spans=[dict(start=a, end=b, track=track, old=cut(old,a,b,track),
                              new=cut(rows,a,b,track)) for a,b,track in ranges],
                  original_placeholders=[r['note'] for r in rows
                                         if r['placement_action']=='UNASSIGNED_ORIGINAL'],
                  chorus_word_starts=[(r['new_start_s'],r['new_lyrics'],r['track_number'])
                                      for r in rows if r['new_lyrics'].lower() in ('shake','wake')])
    destination = (BASE / (job + '.json')).resolve()
    assert destination.parent == BASE
    with destination.open('x', encoding='utf8') as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=True))
    print(destination, flush=True)
    if not all(phrase_checks.values()):
        raise SystemExit(2)


if __name__ == '__main__':
    main()
