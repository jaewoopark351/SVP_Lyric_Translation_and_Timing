"""Read-only line/count anchor prototype using exact saved MMS observations."""

import csv
import json
import math
from pathlib import Path
from statistics import median
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from svp_alignment.alignment.general_lyrics import read_words, syllable_evidence
from svp_alignment.project import read_project


summary = json.loads((ROOT / 'work/korean-validation-dna-mms-20261119/final-input-summary.json')
                     .read_text(encoding='utf-8'))
cache = json.loads((ROOT / 'work/korean-validation-dna-mms-20261119/audio/result.json')
                   .read_text(encoding='utf-8'))
words = read_words(summary['paths'][1])
notes = read_project(summary['paths'][0], uploaded=True).target_notes()
syllables = syllable_evidence(words, cache['words'], notes)
anchors, candidates = [], []
for sid, item in enumerate(syllables):
    if item['onset'] is None:
        continue
    ranked = sorted((abs(item['onset'] - note['start_s']), index)
                    for index, note in enumerate(notes))
    distance, index = ranked[0]
    row = dict(syllable_index=sid, word_index=item['word'], line=item['line'],
               source_text=item['source_text'], ctc_onset=item['onset'], ctc_p=item['p'],
               note_index=index, note_start=notes[index]['start_s'],
               delta_note_minus_syllable=index - sid, distance_ms=1000 * distance,
               second_best_margin_ms=1000 * (ranked[1][0] - distance))
    # These filters rank model-derived candidate anchors only. They do not turn
    # CTC scores into correctness probabilities or independently verify sound.
    row['screened_candidate'] = (item['p'] is not None and item['p'] >= .75
                                  and distance <= .10 and ranked[1][0] - distance >= .04)
    candidates.append(row)

screened = [row for row in candidates if row['screened_candidate']]
# Keep a monotonic, one-to-one chain instead of letting compressed neighbors
# count as multiple independent confirmations of the same physical note.
states = []
for i, row in enumerate(screened):
    weight = 1 + .5 * row['ctc_p'] - row['distance_ms'] / 250
    best, parent = weight, None
    for j, previous in enumerate(screened[:i]):
        if previous['note_index'] < row['note_index'] and states[j][0] + weight > best:
            best, parent = states[j][0] + weight, j
    states.append((best, parent))
if states:
    cursor = max(range(len(states)), key=lambda index: states[index][0])
    while cursor is not None:
        anchors.append(screened[cursor])
        cursor = states[cursor][1]
    anchors.reverse()

lines = []
for line in sorted({word['line'] for word in words}):
    ids = [index for index, item in enumerate(syllables) if item['line'] == line]
    selected = [row for row in anchors if row['line'] == line]
    offsets = [row['delta_note_minus_syllable'] for row in selected]
    lines.append(dict(line=line, source=' '.join(word['source'] for word in words if word['line'] == line),
                      syllable_count=len(ids), first_syllable_index=ids[0], last_syllable_index=ids[-1],
                      anchor_count=len(selected), anchor_offsets=offsets,
                      median_offset=median(offsets) if offsets else None,
                      offset_spread=max(offsets) - min(offsets) if offsets else None,
                      coherent_model_candidate=len(selected) >= 2 and max(offsets) - min(offsets) <= 1,
                      anchors=selected))

blocks = []
for index in range(1, len(notes)):
    gap = notes[index]['start_s'] - notes[index - 1]['end_s']
    if gap >= .35:
        blocks.append(dict(after_note_number=index, before_note_number=index + 1,
                           gap_s=gap, end_s=notes[index - 1]['end_s'], start_s=notes[index]['start_s']))

result = dict(description='Model-derived line/count candidates only, not independent acoustic anchors. No note or observed timestamp changes; no output SVP.',
              input_hashes=summary['input_hashes'], note_count=len(notes), source_syllable_count=len(syllables),
              screened_model_candidates=len(screened), monotonic_model_candidates=len(anchors),
              coherent_line_candidates=sum(row['coherent_model_candidate'] for row in lines),
              lines=lines, score_rest_boundaries=blocks)
Path(__file__).with_suffix('.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
with Path(__file__).with_suffix('.csv').open('w', encoding='utf-8-sig', newline='') as stream:
    writer = csv.DictWriter(stream, fieldnames=list(candidates[0]))
    writer.writeheader()
    writer.writerows(candidates)
print(json.dumps({key: value for key, value in result.items() if key not in ('lines', 'score_rest_boundaries', 'input_hashes')}, ensure_ascii=True))
print('line offset candidates', [(row['line'], row['anchor_count'], row['median_offset'], row['offset_spread']) for row in lines])


def line_block_hypothesis(count_weight):
    """Count/timing-prior sensitivity only; blocks do not establish ownership."""
    previous = [math.inf] * (len(notes) + 1)
    previous[0] = 0.
    trace = []
    for row in lines:
        ids = [index for index, item in enumerate(syllables) if item['line'] == row['line']]
        first = syllables[ids[0]]
        current = [math.inf] * (len(notes) + 1)
        parents = [-1] * len(current)
        minimum = max(1, int(len(ids) * .35))
        maximum = max(2 * len(ids), len(ids) + 8)
        for start, prior in enumerate(previous[:-1]):
            if not math.isfinite(prior):
                continue
            distance = abs(notes[start]['start_s'] - first['onset'])
            if distance > 6.:
                continue
            strength = .15 + .85 * (first['p'] or 0.)
            head = min(12., distance / .25) * strength
            for stop in range(start + minimum, min(len(notes), start + maximum) + 1):
                outside = sum(max(0, start - anchor['note_index'], anchor['note_index'] - stop + 1)
                              for anchor in row['anchors']) * .5
                cost = prior + head + abs((stop - start) - len(ids)) * count_weight + outside
                if cost < current[stop]:
                    current[stop], parents[stop] = cost, start
        previous = current
        trace.append(parents)
    if not math.isfinite(previous[-1]):
        return dict(count_weight=count_weight, status='NO_FULL_BLOCK_PATH')
    stop, segments = len(notes), []
    for position in range(len(lines) - 1, -1, -1):
        start = trace[position][stop]
        segments.append(dict(line=lines[position]['line'], first_note_number=start + 1,
                              last_note_number=stop, note_count=stop - start,
                              source_syllables=lines[position]['syllable_count'],
                              first_note_existing_start=notes[start]['start_s']))
        stop = start
    segments.reverse()
    return dict(count_weight=count_weight, status='UNVERIFIED_STRUCTURAL_HYPOTHESIS',
                objective=previous[-1], segments=segments)


hypotheses = [line_block_hypothesis(weight) for weight in (.15, .30, .60)]
stable = []
if all('segments' in hypothesis for hypothesis in hypotheses):
    for position, row in enumerate(lines):
        starts = [hypothesis['segments'][position]['first_note_number'] for hypothesis in hypotheses]
        stops = [hypothesis['segments'][position]['last_note_number'] for hypothesis in hypotheses]
        stable.append(dict(line=row['line'], candidate_first_notes=starts,
                           candidate_last_notes=stops,
                           stable_block=len(set(starts)) == 1 and len(set(stops)) == 1,
                           independently_acoustically_verified=False))
result['line_block_sensitivity'] = dict(
    caveat='Consumes all notes into line-sized blocks as a diagnostic assumption, not accepted lyric placement. Stability under count weights does not verify sound or unit boundaries.',
    hypotheses=hypotheses, stability=stable)
Path(__file__).with_suffix('.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print('stable structural blocks', sum(row['stable_block'] for row in stable), '/', len(lines))
print('outro line66 hypotheses', [hypothesis.get('segments', [])[-1:] for hypothesis in hypotheses])
