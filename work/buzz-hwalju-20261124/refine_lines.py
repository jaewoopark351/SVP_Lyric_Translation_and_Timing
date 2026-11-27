"""Apply reviewed score-line edges to immutable phrase CTC observations."""

from collections import Counter
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from svp_alignment.project import read_project
from syllable_placement import assign_line

folder = Path(__file__).resolve().parent
manifest = json.loads((folder / 'input-manifest.json').read_text(encoding='utf-8'))
notes = read_project(manifest['paths'][0]).target_notes()
data = json.loads((folder / 'phrase-alignment.json').read_text(encoding='utf-8'))
ranges = json.loads((folder / 'line_ranges.json').read_text(encoding='utf-8'))
for phrase, edges in zip(data['phrases'], ranges):
    lines = phrase['text'].splitlines()
    assert len(lines) == len(edges) - 1
    for line, first, stop in zip(lines, edges, edges[1:]):
        word_lines = sorted({w['line'] for w in phrase['words']})
        source_line = word_lines[lines.index(line)]
        syllables = [s for s in phrase['syllables'] if s['line'] == source_line]
        attacks = assign_line(notes[first:stop], syllables)
        counts = Counter(attacks)
        positions = Counter()
        for syllable, local in zip(syllables, attacks):
            note = notes[first + local]
            within, take = positions[local], counts[local]
            positions[local] += 1
            rendered = note['start_s'] + (note['end_s'] - note['start_s']) * within / take
            syllable.update(note_index=first + local, note_start=note['start_s'],
                            note_end=note['end_s'], in_note_index=within, in_note_count=take,
                            rendered_start_estimate=rendered,
                            onset_error_s=round(rendered - syllable['onset'], 6),
                            score_line_first=first, score_line_stop=stop)
        print(first, stop, line, 'max_error',round(max(abs(s['onset_error_s']) for s in syllables),3))
    print(' / '.join(f"{s['note_index']}:{s['source_text']}({s['onset_error_s']:+.2f})"
                     for s in phrase['syllables']))
data['method'] = 'reviewed-performance-text-and-score-line-edges; measured-MMS-syllables; monotone-grouped-note-attacks; timing-preserved'
with (folder / 'phrase-alignment-v2.json').open('x', encoding='utf-8') as stream:
    json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
