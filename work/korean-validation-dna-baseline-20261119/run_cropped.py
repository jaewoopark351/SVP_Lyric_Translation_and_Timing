from pathlib import Path
import collections
import json
import math
import numpy as np
import soundfile as sf

from svp_alignment.audio.alignment import align_words
from svp_alignment.audio.model_catalog import MULTILINGUAL_MODEL
from svp_alignment.audio.models import get_model_status
from svp_alignment.audio.waveform import load_waveform, MODEL_RATE
from svp_alignment.alignment.source_lyrics import read_words
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.project import read_project
from svp_alignment.verification.preservation import file_hash

root = Path.cwd().resolve()
workspace = (root / 'work' / 'korean-validation-dna-mms-cropped-20261119').resolve()
assert workspace.is_relative_to(root / 'work') and not workspace.exists()
print(str(workspace), flush=True)
workspace.mkdir()
source = root / 'work' / 'korean-validation-dna-mms-20261119' / 'input-summary.json'
summary = json.loads(source.read_text(encoding='utf-8'))
paths = summary['paths']
document = read_project(paths[0], uploaded=True)
notes = document.target_notes()
audio, metadata = load_waveform(paths[2])
start = max(0., min(note['start_s'] for note in notes) - summary['audio_offset'] - .75)
end = min(metadata['duration'], max(note['end_s'] for note in notes) - summary['audio_offset'] + .75)
first = round(start * MODEL_RATE)
last = min(len(audio), math.ceil(end * MODEL_RATE))
offset = first / MODEL_RATE
wav = workspace / 'score-window-analysis.wav'
assert not wav.exists()
sf.write(str(wav), audio[first:last], MODEL_RATE, subtype='FLOAT')
info = {'source_paths': paths, 'source_hashes': summary['input_hashes'],
        'window_start': start, 'window_end': end, 'sample_offset': offset,
        'first_sample': first, 'last_sample': last, 'analysis_wav': str(wav),
        'analysis_wav_sha256': file_hash(wav), 'model_status': get_model_status(MULTILINGUAL_MODEL)}
(workspace / 'input-summary.json').write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding='utf-8')
assert info['model_status']['cached']
words = read_words(paths[1])
aligned, provenance = align_words(wav, words, workspace, language='kor', model_choice=MULTILINGUAL_MODEL,
    progress=lambda label, fraction: print(json.dumps({'label': label, 'fraction': fraction}, ensure_ascii=False), flush=True))
timed = [word for word in aligned if word['start'] is not None]
posterior = [word['p'] for word in timed]
shifted = [{**word, 'start': word['start'] + offset, 'end': word['end'] + offset,
            'chars': [{**char, 'start': char['start'] + offset, 'end': char['end'] + offset} for char in word['chars']],
            'observed_units': [{**unit, 'start': unit['start'] + offset, 'end': unit['end'] + offset}
                               for unit in word.get('observed_units', [])]} for word in aligned]
match = match_words_to_notes(words, shifted, notes)
result = {'timed_count': len(timed), 'unknown_count': len(words) - len(timed),
          'sample_offset': offset,
          'shifted_time_range': [min(word['start'] for word in shifted), max(word['end'] for word in shifted)],
          'p_quantiles': {str(q): float(np.quantile(posterior, q)) for q in (0., .1, .25, .5, .75, .9, 1.)},
          'p_below_055': sum(value < .55 for value in posterior),
          'p_below_020': sum(value < .2 for value in posterior),
          'first_words': [{key: word[key] for key in ('word_index', 'source', 'start', 'end', 'p')}
                          for word in shifted[:12]],
          'normalization_units_words': sum(bool(word.get('normalization_units')) for word in aligned),
          'observed_ctc_units': sum(len(word.get('observed_units', [])) for word in aligned),
          'placed_words': len(words) - len(match['unplaced']), 'unplaced_words': len(match['unplaced']),
          'action_counts': dict(collections.Counter(action['action'] for action in match['note_actions'].values())),
          'provenance': provenance,
          'source_inputs_unchanged': summary['input_hashes'] == [file_hash(path) for path in paths]}
(workspace / 'summary.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({key: value for key, value in result.items() if key != 'provenance'}, ensure_ascii=False, indent=2), flush=True)
