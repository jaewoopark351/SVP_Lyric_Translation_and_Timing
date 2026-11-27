"""Coordinate reviewed phrase text with existing CTC and placement components."""

from pathlib import Path
import json
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from svp_alignment.alignment.general_lyrics import parse_words, syllable_evidence
from svp_alignment.audio.ctc_decoding import decode_words
from svp_alignment.audio.model_catalog import MULTILINGUAL_MODEL
from svp_alignment.audio.transcript import normalize_words
from svp_alignment.project import read_project
from syllable_placement import assign_syllables

folder = Path(__file__).resolve().parent
manifest = json.loads((folder / 'input-manifest.json').read_text(encoding='utf-8'))
document = read_project(manifest['paths'][0])
notes = document.target_notes()
metadata = json.loads((folder / 'mms-emissions.json').read_text(encoding='utf-8'))
posterior = np.load(folder / 'mms-emissions.npy')
phrases = json.loads((folder / 'phrases.json').read_text(encoding='utf-8'))
results = []
for number, phrase in enumerate(phrases['phrases']):
    selected = notes[phrase['first']:phrase['stop']]
    start_frame = max(0, int((selected[0]['start_s'] - .35) * 50))
    stop_frame = min(len(posterior), int((selected[-1]['end_s'] + .35) * 50) + 1)
    offset = start_frame / 50
    words = parse_words(phrase['text'])
    normalized = normalize_words(words, MULTILINGUAL_MODEL, 'kor')
    aligned = decode_words(posterior[start_frame:stop_frame], metadata['labels'],
                           normalized, MULTILINGUAL_MODEL, (stop_frame - start_frame) / 50)
    syllables = syllable_evidence(words, aligned, audio_offset=offset)
    attacks = assign_syllables(selected, syllables)
    records = []
    for syllable, attack in zip(syllables, attacks):
        note = selected[attack]
        records.append({**syllable, 'note_index': phrase['first'] + attack,
                        'note_start': note['start_s'], 'note_end': note['end_s'],
                        'onset_error_s': round(note['start_s'] - syllable['onset'], 6)})
    result = {**phrase, 'phrase_index': number, 'window_start': offset,
              'window_stop': stop_frame / 50, 'words': words,
              'aligned_words': aligned, 'syllables': records}
    results.append(result)
    print(number, selected[0]['start_s'], selected[-1]['end_s'],
          'syllables', len(syllables), 'max_error',
          round(max(abs(r['onset_error_s']) for r in records), 3), flush=True)
    print(' / '.join(f"{r['note_index']}:{r['source_text']}({r['onset_error_s']:+.2f})"
                     for r in records), flush=True)

with (folder / 'phrase-alignment.json').open('x', encoding='utf-8') as stream:
    json.dump({'phrases': results, 'provenance': metadata,
               'method': 'manually-reviewed-performance-phrase-text; measured-MMS-syllable-CTC; monotone-distinct-existing-note-attacks; timing-preserved'},
              stream, ensure_ascii=False, allow_nan=False, indent=2)
