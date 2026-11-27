"""Validate the observed word boundaries, apply the closing review, then export."""

import csv
import json
from pathlib import Path

from compare_coda import (
    BASE, PRIOR, ROOT, SVP, TXT, WAV, JobManager, file_hash, read_project,
    verify_lyrics_only,
)


def load_table(folder, column):
    for path in folder.glob('*.csv'):
        with path.open(encoding='utf-8-sig', newline='') as source:
            reader = csv.DictReader(source)
            if column in reader.fieldnames:
                return list(reader)
    raise AssertionError(column)


def main():
    run = BASE / 'explicit-with-pickup'
    job = (run / 'job.txt').read_text(encoding='ascii')
    draft = ROOT / 'work' / 'gradio' / job / 'draft'
    output = (ROOT / 'outputs' / job).resolve()
    assert output.parent == (ROOT / 'outputs').resolve()
    source_words = load_table(draft, 'note_numbers')
    original_draft = load_table(draft, 'note_id')
    previous = load_table(PRIOR.parent / 'draft', 'note_id')
    expected_hashes = json.loads(PRIOR.read_text(encoding='utf8'))['input_summary']['input_hashes']
    assert [file_hash(p) for p in (SVP, TXT, WAV)] == expected_hashes
    qwen = next((ROOT / 'work' / 'train-model-comparison-20261127').rglob('asr-observations.json'))
    closing = json.loads(qwen.read_text(encoding='utf8'))['items'][-3:]
    assert [item['text'] for item in closing] == ["It's", 'Christmas', 'time']
    assert abs(float(original_draft[624]['new_start_s']) - closing[-1]['start_time']) < 0.03
    assert [w['txt_word'] for w in source_words[-3:]] == ["It's", 'Christmas', 'time']
    assert original_draft[624]['txt_word'] == 'Christmas' and not source_words[-1]['note_numbers']
    manager = JobManager(root=ROOT)
    state = manager.recover(job)
    assert state['status'] == 'REVIEW_READY', state['error']
    edits = [
        (623, 'WORD_START', 426, None, 624),
        (624, 'NEXT_SYLLABLE', 426, 1, None),
        (625, 'WORD_START', 427, None, 629),
    ]
    for note, action, word, syllable, end in edits:
        state = manager.correct_lyrics(job, note, action, word_index=word, syllable_index=syllable,
                                      end_note_number=end, confirmed=False,
                                      expected_revision=state['summary']['draft_revision'])
        assert state['status'] == 'REVIEW_READY', state['error']
    notes = state['comparison_rows']
    words = state['lyric_rows']
    assert len(notes) == len(previous) == len(original_draft) == 629
    assert [r['new_lyrics'] for r in original_draft[:622]] == [r['new_lyrics'] for r in notes[:622]]
    assert len(words) == 428 and all(w['note_numbers'] for w in words)
    assert [r['new_lyrics'] for r in notes[621:]] == ["It's",'Christmas','+','time','-','-','-','-']
    assert [r['new_lyrics'] for r in notes if r['placement_action']=='UNASSIGNED_ORIGINAL'] == ['la'] * 7
    expected = {272:'Give',286:'to', 298:'And',299:'let',420:'snow',421:'where'}
    for number, value in expected.items():
        assert notes[number-1]['new_lyrics'] == value
    assert [(r['note_id'],r['new_start_s']) for r in previous if r['new_lyrics']=='Shake'] == [
        (r['note_id'],str(r['new_start_s'])) for r in notes if r['new_lyrics']=='Shake']
    ho_heads = [round(float(r['new_start_s']), 3) for r in notes if r['new_lyrics']=='Ho']
    assert ho_heads == [60.465,60.84,61.21,63.395,63.76,64.135,186.195,186.565,186.94,
                        189.27,189.49,189.87,194.975,195.34,195.715,218.375,218.72,219.1,
                        221.28,221.64,222.025,224.2,224.575,224.94]
    for r in notes:
        if r['placement_action'] in ('CONTINUE','NEXT_SYLLABLE'):
            owner = notes[int(r['owner_note_number']) - 1]
            assert (r['track_index'], r['group_id']) == (owner['track_index'], owner['group_id'])
    assert not output.exists()
    final = manager.export(job)
    assert final['status']=='COMPLETED', final['error']
    assert JobManager(root=ROOT).recover(job)['status']=='COMPLETED'
    svp = next(output.glob('*.svp'))
    assert verify_lyrics_only(read_project(SVP, uploaded=True),read_project(svp, uploaded=True).data,
                             track_indices=[0, 2])
    rows = load_table(output, 'note_id')
    assert [r['new_lyrics'] for r in rows] == [r['new_lyrics'] for r in notes]
    assert not any(r['review_status']=='USER_CONFIRMED' for r in rows[622:])
    for name, key in [('unplaced_words',0), ('unresolved_notes',7)]:
        assert final['summary'][name] == key, (name,final['summary'][name])
    corrected = next(p for p in run.glob('*.txt') if p.name != 'job.txt')
    checked_txt = Path(final['input_summary']['paths'][1])
    assert corrected.read_bytes() == checked_txt.read_bytes()
    with (output / corrected.name).open('xb') as target:
        target.write(corrected.read_bytes())
    assert [file_hash(p) for p in (SVP, TXT, WAV)] == expected_hashes
    print('SVP', svp, 'sha256',file_hash(svp))
    print('TXT',output / corrected.name,'sha256',file_hash(output / corrected.name))
    print('unassigned', [(r['note'],r['new_start_s']) for r in rows if r['placement_action']=='UNASSIGNED_ORIGINAL'])
    print('all starts',ho_heads)
    print('coda',[(r['note'],r['new_start_s'],r['new_end_s'],r['new_lyrics']) for r in rows[621:]])
    print('output', sorted(p.name for p in output.iterdir()))


if __name__ == '__main__':
    main()
