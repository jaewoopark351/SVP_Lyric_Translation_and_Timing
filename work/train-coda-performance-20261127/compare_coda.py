"""Run normal local GUI job APIs with an explicit, source-derived performance TXT."""

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from svp_alignment.jobs.manager import JobManager
from svp_alignment.project import read_project
from svp_alignment.verification.lyrics_only import verify_lyrics_only
from svp_alignment.verification.preservation import file_hash

BASE = Path(__file__).resolve().parent
ORIGINAL = Path('E:/동영상_편집/AI_커버/Train - Shake Up Christmas ver 힝구')
SVP = ORIGINAL / 'Train - Shake Up Christmas 여자 커버.svp'
TXT = ORIGINAL / 'Train - Shake Up Christmas 가사.txt'
WAV = ORIGINAL / '1_Train - Shake Up Christmas_(Vocals).wav'
PRIOR = ROOT / 'work/gradio/5a171508-de5f-4c12-8984-1e79f865d7a8/manifest.json'
TRACK_SELECTION = {'track_indices': [0, 2], 'mode': 'sequence', 'ranges': {}}


def performance_text(include_all_hooks, include_pickup):
    original = TXT.read_bytes().decode('utf-8-sig')
    ending = '\r\n' if '\r\n' in original else '\n'
    lines = original.splitlines()
    assert len(lines) == 78
    assert lines[24] == lines[25] == 'Ho, Ho, Ho'
    assert lines[70] == lines[26] == "It's Christmas time"
    hook_endings = {23, 53, 69, 78}
    hooks = [lines[end-6:end] for end in sorted(hook_endings)]
    assert all(block == hooks[0] for block in hooks)
    revised = []
    for number, line in enumerate(lines, 1):
        if number == 71:
            revised.extend(lines[24:26])
        if number == 73 and include_pickup:
            revised.extend([lines[24], ''])
        if number == 40:
            assert line.startswith('Get my grandma')
            line = 'Give' + line[3:]
        if number == 41:
            assert line == 'Tis the season of smile'
            line = 'Tis the season to smile'
        if number == 43:
            assert line.startswith('Let me meet')
            line = 'And let' + line[3:]
        if number == 57:
            assert line == 'I see the snowing'
            line = 'I see the snow where'
        revised.append(line)
        if include_all_hooks and number in hook_endings:
            revised.extend(['', *lines[number-6:number]])
    revised.extend(['', lines[24], lines[24], lines[24], lines[26]])
    return (ending.join(revised) + (ending if original.endswith(('\r', '\n')) else '')).encode('utf-8')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--auto-hooks', action='store_true')
    parser.add_argument('--documented-pickup', action='store_true')
    args = parser.parse_args()
    run = BASE / ('explicit-with-pickup' if args.documented_pickup else
                  'auto-hooks' if args.auto_hooks else 'explicit-hooks')
    assert run.resolve().parent == BASE
    run.mkdir(exist_ok=False)
    kept = run / 'Train - Shake Up Christmas 가창 반복 반영.txt'
    kept.write_bytes(performance_text(not args.auto_hooks, args.documented_pickup))
    prior = json.loads(PRIOR.read_text(encoding='utf8'))['input_summary']
    assert [file_hash(path) for path in (SVP, TXT, WAV)] == prior['input_hashes']
    manager = JobManager(root=ROOT)
    ready = manager.inspect(SVP, kept, WAV, language='auto', model_choice='auto', selection=TRACK_SELECTION)
    assert ready['status'] == 'READY', ready['error']
    job = ready['job_id']
    assert ready['input_summary']['note_count'] == 629
    print('Job', job, 'input', ready['input_summary']['word_count'], flush=True)
    (run / 'job.txt').write_text(job, encoding='ascii')
    review = manager.run(job, progress=lambda label, percent: print(label, round(percent, 3), flush=True))
    assert review['status'] == 'REVIEW_READY', review['error']
    rows, words = review['comparison_rows'], review['lyric_rows']
    notes = {int(row['note']): row for row in rows}
    for row in rows:
        if row['placement_action'] in ('NEXT_SYLLABLE', 'CONTINUE'):
            owner = notes[int(row['owner_note_number'])]
            assert (owner['track_index'], owner['group_id']) == (row['track_index'], row['group_id'])
    checked = []
    for word in words:
        nums = [int(x.strip()) for x in str(word['note_numbers']).split('/') if x.strip()]
        checked.append(dict(line=word['txt_line'], word=word['txt_word'], notes=nums,
                            starts=[float(notes[n]['new_start_s']) for n in nums],
                            start_word=word['observed_word_start_s'], end_word=word['observed_word_end_s']))
    (run / 'timings.json').write_text(json.dumps(checked, ensure_ascii=False, indent=2), encoding='utf8')
    print('metrics', [(k, review['summary'].get(k)) for k in ('word_count','unplaced_words','unresolved_notes')])
    print('unplaced', [w for w in checked if not w['notes']])
    print('ho groups', [(w['line'],w['starts']) for w in checked if w['word']=='Ho'])
    print('chorus', [(w['line'],w['starts'][:1]) for w in checked if w['word']=='Shake'])
    print('time', [(w['line'],w['starts'][:1],w['start_word'],w['end_word']) for w in checked if w['word']=='time'])
    before = read_project(SVP, uploaded=True)
    draft = next((ROOT/'work/gradio'/job/'draft').glob('*.svp'))
    assert verify_lyrics_only(before, read_project(draft,uploaded=True).data, track_indices=[0,2])


if __name__ == '__main__':
    main()
