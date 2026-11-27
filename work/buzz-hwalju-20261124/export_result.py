"""Publish and re-read one independently named Hwalju result bundle."""

from collections import defaultdict
from copy import deepcopy
from pathlib import Path
import csv
import json
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from svp_alignment.project import read_project
from svp_alignment.verification.lyrics_only import verify_lyrics_only
from svp_alignment.verification.preservation import file_hash

folder = Path(__file__).resolve().parent
manifest = json.loads((folder / 'input-manifest.json').read_text(encoding='utf-8'))
placement = json.loads((folder / 'final-placement-v2.json').read_text(encoding='utf-8'))
document = read_project(manifest['paths'][0])
before = document.target_notes()
changes, note_rows, lyric_rows = {}, [], []
full_text = []
for line in placement['lines']:
    full_text.append(line['text'])
    attacks = defaultdict(list)
    for syllable in line['syllables']:
        attacks[syllable['note_index']].append(syllable)
    assert min(attacks) == line['first']
    assert ''.join(s['source_text'] for s in line['syllables']) == ''.join(line['text'].split())
    owner = None
    for index in range(line['first'], line['stop']):
        note = before[index]
        assigned = attacks.get(index, [])
        if assigned:
            text = ''.join(s['source_text'] for s in assigned)
            owner = index
            if len(assigned) > 1:
                assert note['note']['attributes'].get('evenSyllableDuration') is True
        else:
            assert owner is not None
            text = '-'
        changes[note['locator']] = {'lyrics': text}
        note_rows.append({'note_index_zero_based': index, 'uuid': note['note_id'],
                          'start_s_before': note['start_s'], 'start_s_after': note['start_s'],
                          'end_s_before': note['end_s'], 'end_s_after': note['end_s'],
                          'pitch_before': note['pitch'], 'pitch_after': note['pitch'],
                          'detune': note['detune'], 'lyrics_before': note['lyrics'], 'lyrics_after': text,
                          'phrase_index': line['phrase_index'], 'line_index': line['line_index'],
                          'source_line': line['text'], 'action': 'ATTACK' if assigned else 'SUSTAIN',
                          'owner_note_index': owner, 'syllable_count': len(assigned),
                          'status': 'UNKNOWN' if len(assigned) > 1 else 'MODEL_SUPPORTED_NOT_LISTENED'})
        for syllable in assigned:
            lyric_rows.append({'phrase_index': line['phrase_index'], 'line_index': line['line_index'],
                               'word_index_in_line': syllable['word'],
                               'source_word': syllable['source'], 'source_start': syllable['source_start'],
                               'source_end': syllable['source_end'], 'syllable': syllable['source_text'],
                               'note_index_zero_based': index, 'note_uuid': note['note_id'],
                               'ctc_syllable_start_s': syllable['onset'], 'ctc_token_end_s': syllable['end'],
                               'ctc_vowel_anchor_s': syllable['ctc_vowel_anchor'],
                               'note_start_s': note['start_s'], 'note_end_s': note['end_s'],
                               'rendered_start_estimate_s': syllable['rendered_start_estimate'],
                               'onset_delta_s': syllable['onset_error_s'],
                               'vowel_delta_s': syllable['nucleus_error_s'], 'ctc_score': syllable['p'],
                               'in_note_index': syllable['in_note_index'],
                               'in_note_count': syllable['in_note_count'],
                               'actual_sung_release': 'UNKNOWN',
                               'status': 'UNKNOWN' if len(assigned) > 1 or abs(syllable['nucleus_error_s']) > .2
                                         else 'MODEL_SUPPORTED_NOT_LISTENED'})

assert len(changes) == len(before) == 477
updated = document.apply(changes)
verify_lyrics_only(document, updated)
after = document.target_notes(project=updated)
assert not any(n['lyrics'] in ('la', 'UNKNOWN', '') for n in after)
assert ''.join(n['lyrics'] for n in after if n['lyrics'] != '-') == ''.join(''.join(full_text).split())
assert manifest['sha256'] == [file_hash(p) for p in manifest['paths']]

destination = (ROOT / 'outputs' / 'buzz-hwalju-20261124').resolve()
assert destination.parent == (ROOT / 'outputs').resolve()
destination.mkdir(exist_ok=False)
title = Path(manifest['paths'][0]).stem
svp_path = document.write(destination / (title + '_FIXED.svp'), updated)
restored = read_project(svp_path)
verify_lyrics_only(document, restored.data)
assert restored.suffix == document.suffix
assert manifest['sha256'] == [file_hash(p) for p in manifest['paths']]

for name, rows in [('음표_비교.csv', note_rows), ('가사_음절_대응.csv', lyric_rows)]:
    with (destination / name).open('x', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
with (destination / '활주_음원기준_전곡가사.txt').open('x', encoding='utf-8') as stream:
    stream.write('\n'.join(full_text) + '\n')
errors = [abs(row['vowel_delta_s']) for row in lyric_rows]
checks = {'input_paths': manifest['paths'], 'input_sha256': manifest['sha256'],
          'svp_path': str(svp_path), 'svp_sha256': file_hash(svp_path),
          'json_parse': 'PASS', 'suffix_preserved': 'PASS', 'lyrics_only_deep_comparison': 'PASS',
          'note_count': len(before), 'pitch_detune_onset_duration_preserved': 'PASS',
          'all_other_project_fields_preserved': 'PASS', 'source_syllable_order_and_coverage': 'PASS',
          'source_syllable_count': len(lyric_rows), 'lyric_line_count': len(full_text),
          'lyric_changed_note_count': sum(a['lyrics'] != b['lyrics'] for a, b in zip(before, after)),
          'sustain_note_count': sum(n['lyrics'] == '-' for n in after),
          'multiple_syllable_notes': [r for r in note_rows if r['syllable_count'] > 1],
          'ctc_vowel_delta_max_s': max(errors),
          'ctc_vowel_delta_mean_s': sum(errors) / len(errors),
          'ctc_vowel_delta_over_200ms': [r for r in lyric_rows if abs(r['vowel_delta_s']) > .2],
          'unknown_syllable_rows': [r for r in lyric_rows if r['status'] == 'UNKNOWN'],
          'audio_reference_preserved_and_exists': all(a['exists'] for a in document.inspect()['linked_audio']),
          'audio_duration_s': 248.91, 'score_start_s': before[0]['start_s'],
          'score_end_s': before[-1]['end_s'], 'project_tempo': document.data['time']['tempo'],
          'studio_open': 'PENDING', 'human_listening': 'NOT_RUN', 'voice_synthesis': 'NOT_RUN',
          'overall_singing_verification': 'NOT_VERIFIED',
          'reason': 'No singer database is assigned in the original SVP; acoustic models and waveform recurrence are evidence, not a listening or synthesized-pronunciation certification.',
          'evidence_root': str(folder), 'production_code_modified_by_this_task': False}
with (destination / '검증_데이터.json').open('x', encoding='utf-8') as stream:
    json.dump(checks, stream, ensure_ascii=False, allow_nan=False, indent=2)
print(json.dumps({k:v for k,v in checks.items() if k not in ('multiple_syllable_notes','unknown_syllable_rows','ctc_vowel_delta_over_200ms')}, ensure_ascii=False,indent=2))
print('MULTISYLLABLE', [(r['note_index_zero_based'],r['lyrics_after']) for r in checks['multiple_syllable_notes']])
print('LARGE_DELTA',[(r['note_index_zero_based'],r['syllable'],r['vowel_delta_s']) for r in checks['ctc_vowel_delta_over_200ms']])
