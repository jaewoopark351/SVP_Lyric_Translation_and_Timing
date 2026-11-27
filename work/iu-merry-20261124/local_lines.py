"""Measure the supplied text in score- and vocal-anchored windows for this performance."""
from pathlib import Path
import json
import sys

import numpy as np

folder = Path(__file__).resolve().parent
root = folder.parents[1]
sys.path.insert(0, str(root))
from svp_alignment.project import read_project
from svp_alignment.audio.ctc_decoding import decode_words
from svp_alignment.audio.model_catalog import MULTILINGUAL_MODEL
from svp_alignment.alignment.general_lyrics import syllable_evidence


def read(name):
    return json.loads((folder / name).read_text(encoding='utf-8'))


def save(name, payload):
    (folder / name).write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')


def measure():
    notes = read_project(read('input.json')[0][0]).target_notes()
    full_words = read('global-words.json')
    post = np.load(folder / 'mms.npy')
    labels = read('labels.json')
    # Zero-based score note of each new text line. The four aspirates in the
    # first rap are audible during a rest and retain their own observation window.
    heads = [0,11,22,34,42,48,None,53,59,63,70,78,91,98,104,116,123,131,
             140,153,162,170,179,192,204,215,227,237,248,257,269,282,289,
             298,306,318,327,337,347,357,369,380,392,402,413,424,436,451,
             467,476,487,493,501,515,523,532,539,549,560,567,581,592,603,
             615,631,633,642]
    assert len(heads) == 67
    regions = []
    units = []
    for line, first in enumerate(heads, 1):
        stop = next((v for v in heads[line:] if v is not None), len(notes))
        words = [w for w in full_words if w['line'] == line]
        groups = [(first, stop, words)]
        if line == 48:
            groups = [(451,463,words[:-1]), (463,467,words[-1:])]
        for first, stop, words in groups:
            if first is not None:
                start = max(0, notes[first]['start_s'] - .17)
                end = notes[stop-1]['end_s'] + .09
                if first in [123,162,289,327]:
                    start = notes[first]['start_s'] - .42
            else:
                start, end = 31.05, 33.95
            first_frame, stop_frame = int(start*50), int(end*50)+1
            aligned = decode_words(post[first_frame:stop_frame],labels,words,
                                   MULTILINGUAL_MODEL,(stop_frame-first_frame)/50)
            section = syllable_evidence(words,[dict(w,word_index=i) for i,w in enumerate(aligned)],audio_offset=first_frame/50)
            for s in section:
                word = aligned[s['word']]
                s['word'] = word['word_index']
                characters = [c for c in word['chars'] if
                              c['start'] + first_frame/50 >= s['onset']-1e-6 and
                              c['end'] + first_frame/50 <= s['end']+1e-6]
                vowels = [c for c in characters if c['char'] in 'aeiou' and c['p'] >= .05]
                s['vowel'] = vowels[0]['start']+first_frame/50 if vowels else s['onset']
            regions.append(dict(line=line,first=first,stop=stop,start=start,end=end,words=[w['word_index'] for w in words]))
            units.extend(section)
    save('line-anchors.json',regions)
    save('local-units.json',units)


if __name__=='__main__':
    measure()
