"""Run existing acoustic backends on immutable Hwalju inputs for review."""

from pathlib import Path
import json
import sys

import numpy as np
from filelock import FileLock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from svp_alignment.alignment.general_lyrics import read_words
from svp_alignment.audio.alignment import align_words
from svp_alignment.audio.inference import infer_emissions
from svp_alignment.audio.model_catalog import HEAVY_MODEL, MULTILINGUAL_MODEL
from svp_alignment.audio.models import cached_model, digest_file, MODEL_CACHE
from svp_alignment.audio.waveform import load_waveform
from svp_alignment.project import read_project


def progress(label, fraction):
    print(f"{fraction:.3f} {label}", flush=True)


base = Path(sys.argv[1]).resolve(strict=True)
folder = Path(__file__).resolve().parent
paths = [next(base.glob('*.svp')), next(base.glob('*.txt')),
         next(base.glob('*_(Vocals).wav'))]
manifest = {'paths': [str(p) for p in paths],
            'sha256': [digest_file(p) for p in paths],
            'inventory': read_project(paths[0]).inspect()}
with (folder / 'input-manifest.json').open('x', encoding='utf-8') as stream:
    json.dump(manifest, stream, ensure_ascii=False, indent=2)

words = read_words(paths[1])
aligned, provenance = align_words(paths[2], words, folder / 'asr',
                                  language='kor', model_choice=HEAVY_MODEL,
                                  progress=progress)
print('RAW_ASR', provenance.get('raw_observations_path'), flush=True)

with FileLock(str(MODEL_CACHE.parent / '.alignment.lock')):
    audio, metadata = load_waveform(paths[2])
    model_path = cached_model(MULTILINGUAL_MODEL)
    emissions, labels, device = infer_emissions(audio, MULTILINGUAL_MODEL,
                                               model_path, progress)
    np.save(folder / 'mms-emissions.npy', emissions)
    with (folder / 'mms-emissions.json').open('x', encoding='utf-8') as stream:
        json.dump({'labels': labels, 'device': device, 'audio': metadata,
                   'model_path': str(model_path),
                   'model_sha256': digest_file(model_path),
                   'wav_sha256': manifest['sha256'][2]}, stream,
                  ensure_ascii=False, indent=2)

assert manifest['sha256'] == [digest_file(p) for p in paths]
print('OBSERVATIONS_DONE', flush=True)
