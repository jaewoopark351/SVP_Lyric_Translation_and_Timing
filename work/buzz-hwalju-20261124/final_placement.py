"""Place reviewed, measured syllables inside fixed original score lines."""

from collections import Counter
from copy import deepcopy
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
source = json.loads((folder / 'placement-audit/line-observations.json').read_text(encoding='utf-8'))
lines = deepcopy(source['lines'])
for index, line in enumerate(lines):
    if (line['phrase_index'], line['line_index']) == (6, 0):
        lines[index] = deepcopy(source['alternatives'][0])
for line in lines:
    syllables = line['syllables']
    for syllable in syllables:
        word = line['aligned_words'][syllable['word']]
        unit = next(u for u in word['observed_units']
                    if u['text'] == syllable['source_text']
                    and abs(u['start'] - syllable['onset']) < 1e-5)
        chars = word['chars'][unit['char_start']:unit['char_end']]
        vowels = [c for c in chars if c['char'] in 'aeiou' and c['p'] >= .05]
        # Romanized CTC labels are acoustic candidates. This separates a long
        # unvoiced consonant from the vowel targeted by an existing pitched note.
        syllable['ctc_vowel_anchor'] = vowels[0]['start'] if vowels else syllable['onset']
        syllable['placement_anchor'] = syllable['onset']
        syllable['placement_anchor_basis'] = 'CTC_SYLLABLE_START_WITH_INDEPENDENT_SCORE_REVIEW'
    first, stop = line['first'], line['stop']
    attacks = assign_line(notes[first:stop], syllables)
    reviewed_attacks = {
        # Local Qwen and CTC agree on these syllables. Line boundaries and
        # pitched-vowel evidence distinguish consonants from extra note splits.
        (5, 0): [195, 196, 197, 200, 201, 202, 203, 204, 205, 206, 207, 208],
        (5, 1): [209, 211, 212, 213, 214, 215, 216],
        (6, 0): [239, 239, 240, 241, 242, 243, 245, 246, 248, 249],
        (9, 2): list(range(380, 391)),
        (9, 3): list(range(391, 397)),
        (10, 1): [408, 408, 409, 410, 411, 412, 413],
    }
    key = line['phrase_index'], line['line_index']
    if key in reviewed_attacks:
        assert len(reviewed_attacks[key]) == len(syllables)
        assert all(first <= value < stop for value in reviewed_attacks[key])
        attacks = [value - first for value in reviewed_attacks[key]]
        line['placement_review'] = 'INDEPENDENT_QWEN_AND_CTC_CONSONANT_VOWEL_SCORE_REVIEW; listening NOT_RUN'
    counts, positions = Counter(attacks), Counter()
    for syllable, local in zip(syllables, attacks):
        note = notes[first + local]
        within, take = positions[local], counts[local]
        positions[local] += 1
        rendered = note['start_s'] + (note['end_s'] - note['start_s']) * within / take
        syllable.update(note_index=first + local, note_start=note['start_s'], note_end=note['end_s'],
                        in_note_index=within, in_note_count=take,
                        rendered_start_estimate=rendered,
                        onset_error_s=round(rendered - syllable['onset'], 6),
                        nucleus_error_s=round(rendered - syllable['ctc_vowel_anchor'], 6))
    print(first, stop, line['text'])
    print(' / '.join(f"{s['note_index']}:{s['source_text']}({s['nucleus_error_s']:+.2f})"
                     for s in syllables))

with (folder / 'final-placement-v2.json').open('x', encoding='utf-8') as stream:
    json.dump({'lines': lines, 'method': 'reviewed-source-performance-lines; measured-MMS-syllable-and-vowel-anchors; original-note-timing-preserved',
               'note_count': len(notes), 'overall': 'NOT_VERIFIED',
               'independent_evidence': ['qwen-local-audit/local-qwen-comparison.json',
                                        'repeat-audit/acoustic-recurrence.json']}, stream,
              ensure_ascii=False, allow_nan=False, indent=2)
