"""Read-only acoustic recurrence candidates, with controls and real DTW paths."""

import os
os.environ['OMP_NUM_THREADS'] = '2'
os.environ['MKL_NUM_THREADS'] = '2'
os.environ['OPENBLAS_NUM_THREADS'] = '2'

from copy import deepcopy
import csv
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import numpy as np
from scipy.fft import dct
from scipy.signal import stft
from scipy.spatial.distance import cdist
import librosa

from svp_alignment.alignment.general_lyrics import read_words
from svp_alignment.audio.waveform import load_waveform
from svp_alignment.project import read_project
from svp_alignment.verification.preservation import file_hash

OUT = Path(__file__).resolve().parent
BENCH = ROOT / 'work/echora-dna-benchmark-20261119-42af'
MODEL_OBSERVATIONS = BENCH / 'echora_dna_letter_names_score_window.json'
started = time.perf_counter()


def save(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


manifest = json.loads((BENCH / 'input.json').read_text(encoding='utf-8'))
hashes = [file_hash(path) for path in manifest['paths']]
assert hashes == manifest['source_hashes']
assert hashes[-1] == 'e55c1e4259be717ffcf2ebac4e2cdd34117ada7f44bb8555533cb8937f5890a3'
words = read_words(manifest['paths'][1])
notes = read_project(manifest['paths'][0], uploaded=True).target_notes()
before_notes = deepcopy(notes)
aliases = json.loads(MODEL_OBSERVATIONS.read_text(encoding='utf-8'))['words']
assert [row['source'] for row in aliases] == [word['source'] for word in words]
audio, metadata = load_waveform(manifest['paths'][2])
assert metadata == manifest['audio']

# Full-WAV windows keep one common sample/frame grid. No crop-dependent padding.
frequencies, centers, spectrum = stft(audio, fs=16000, window='hann', nperseg=400,
                                      noverlap=240, nfft=512, boundary=None, padded=False)
mel_filter = librosa.filters.mel(sr=16000, n_fft=512, n_mels=64, fmin=80., fmax=7600.)
logmel = 10 * np.log10(np.maximum(mel_filter @ (np.abs(spectrum) ** 2), 1e-12))
cepstrum = dct(logmel, type=2, axis=0, norm='ortho')
assert np.allclose(centers, .0125 + np.arange(len(centers)) * .01)
features = {}
for name, feature in [('mfcc_1_13', cepstrum[1:14]), ('mfcc_1_20', cepstrum[1:21]),
                      ('logmel64_energy_removed', logmel - logmel.mean(axis=0, keepdims=True))]:
    feature = (feature - feature.mean(axis=1, keepdims=True)) / np.maximum(feature.std(axis=1, keepdims=True), 1e-5)
    features[name] = np.ascontiguousarray(feature.T, dtype=np.float64)


def frames(start, end):
    return np.flatnonzero((centers >= start) & (centers < end))


def score_context(start, end):
    return [dict(number=i + 1, start_s=n['start_s'], end_s=n['end_s'], pitch=n['pitch'])
            for i, n in enumerate(notes) if n['end_s'] > start and n['start_s'] < end]


templates = []
for index, stop_part, strength in [(250, 3, 'compact_hook_model_candidate'),
                                   (10, 3, 'mixed_DNA_prefix_model_candidate'),
                                   (220, 3, 'weak_short_D_A_model_candidate')]:
    row = aliases[index]
    units = row['observed_units'][:stop_part]
    assert ''.join(u['source_text'] for u in units) == 'DNA'
    start, end = units[0]['start'], units[-1]['end']
    templates.append(dict(name=f'dna_source_{index}', category='DNA_MODEL_CANDIDATE',
                          source_word_index=index, source_word=words[index]['source'], line=words[index]['line'],
                          window=[start, end], selection_basis=strength,
                          units=units, original_score=score_context(start, end)))

reference = templates[0]
template_duration = reference['window'][1] - reference['window'][0]
for name, start, source_ids, reason in [
    ('neighbor_before_250', reference['window'][0] - 1.1, [249], 'Same-length preceding nonDNA phrase fragment.'),
    ('shifted_after_250', reference['window'][0] + .8, [250, 251], 'Same-length shifted window mostly following la phrase.'),
    ('neighbor_before_10', templates[1]['window'][0] - 1.1, [8, 9], 'Same-length preceding nonDNA phrase fragment.')]:
    templates.append(dict(name=name, category='NEGATIVE_CONTROL', source_word_indices=source_ids,
                          source_words=[words[i]['source'] for i in source_ids],
                          window=[start, start + template_duration], selection_basis=reason,
                          units=[], original_score=score_context(start, start + template_duration)))

target_window = [228.1, metadata['duration']]
target_ids = frames(*target_window)
assert len(target_ids) > 0


def subsequence_paths(query, target, skip_penalty):
    """Slope-limited real-frame DTW. Every returned pair is an actual frame."""
    distances = cdist(query, target, metric='cosine')
    distances = np.nan_to_num(distances, nan=1., posinf=2., neginf=0.)
    n, m = distances.shape
    total = np.full((n + 1, m + 1), np.inf)
    trace = np.zeros((n + 1, m + 1), dtype=np.int8)
    total[0, :] = 0.
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            choices = [(total[i - 1, j - 1] + distances[i - 1, j - 1], 1)]
            if j >= 2:
                choices.append((total[i - 1, j - 2] + distances[i - 1, j - 2]
                                + distances[i - 1, j - 1] + skip_penalty, 2))
            if i >= 2:
                choices.append((total[i - 2, j - 1] + distances[i - 2, j - 1]
                                + distances[i - 1, j - 1] + skip_penalty, 3))
            total[i, j], trace[i, j] = min(choices)
    ranked = []
    for stop in np.argsort(total[-1, 1:]):
        end = int(stop) + 1
        if not math.isfinite(total[n, end]):
            continue
        i, j, path = n, end, []
        while i > 0:
            step = trace[i, j]
            if step == 1:
                path.append((i - 1, j - 1)); i -= 1; j -= 1
            elif step == 2:
                path.extend([(i - 1, j - 1), (i - 1, j - 2)]); i -= 1; j -= 2
            elif step == 3:
                path.extend([(i - 1, j - 1), (i - 2, j - 1)]); i -= 2; j -= 1
            else:
                raise AssertionError('Infeasible DTW traceback')
        path.reverse()
        begin = path[0][1]
        # Keep alternatives at genuinely different places in the search, rather
        # than counting adjacent last-frame choices as independent repetitions.
        if any(abs(centers[target_ids[begin]] - r['start_s']) < .45 for r in ranked):
            continue
        pairs = [(int(q), int(t)) for q, t in path]
        assert {q for q, _ in pairs} == set(range(n))
        assert all(q1 <= q2 and t1 <= t2 for (q1, t1), (q2, t2) in zip(pairs, pairs[1:]))
        ranked.append(dict(start_s=float(centers[target_ids[begin]]),
                           end_s=float(centers[target_ids[path[-1][1]]]),
                           cost_per_query_frame=float(total[n, end] / n),
                           mean_pair_cosine_distance=float(np.mean([distances[q, t] for q, t in pairs])),
                           duration_ratio=(path[-1][1] - begin + 1) / n,
                           path_pairs=pairs))
        if len(ranked) == 4:
            break
    return ranked


rows, detailed = [], []
for template in templates:
    query_ids = frames(*template['window'])
    template['frame_indices'] = [int(query_ids[0]), int(query_ids[-1])]
    template['first_feature_center_s'] = float(centers[query_ids[0]])
    template['last_feature_center_s'] = float(centers[query_ids[-1]])
    for feature_name, feature in features.items():
        for penalty in [0., .03]:
            alternatives = subsequence_paths(feature[query_ids], feature[target_ids], penalty)
            best = alternatives[0]
            transferred = []
            for unit in template['units']:
                # The earlier model landmark itself is unverified. Quantize it
                # to the closest actually analyzed query frame and transfer only
                # along the measured path. One-to-many mappings stay intervals.
                query_frame = int(np.argmin(abs(centers[query_ids] - unit['start'])))
                targets = [t for q, t in best['path_pairs'] if q == query_frame]
                assert targets
                mapped = [float(centers[target_ids[t]]) for t in targets]
                transferred.append(dict(source_text=unit['source_text'],
                                        original_model_onset_s=unit['start'],
                                        original_model_ctc_p=unit['p'],
                                        query_feature_center_s=float(centers[query_ids[query_frame]]),
                                        target_path_frame_indices=[int(target_ids[t]) for t in targets],
                                        target_onset_frame_range_s=[min(mapped), max(mapped)],
                                        status='EXPERIMENTAL_UNVERIFIED_TEMPLATE_LANDMARK'))
            entry = dict(template=template['name'], category=template['category'],
                         feature=feature_name, skip_penalty=penalty, alternatives=alternatives,
                         transferred_landmarks=transferred)
            detailed.append(entry)
            rows.append(dict(template=template['name'], category=template['category'], feature=feature_name,
                             skip_penalty=penalty, start_s=best['start_s'], end_s=best['end_s'],
                             cost_per_query_frame=best['cost_per_query_frame'],
                             mean_pair_cosine_distance=best['mean_pair_cosine_distance'],
                             duration_ratio=best['duration_ratio'],
                             starts_in_terminal_score_run=230.3 <= best['start_s'] <= 231.5,
                             onset_ranges=[landmark['target_onset_frame_range_s'] for landmark in transferred]))
    print(json.dumps(dict(template=template['name'], results=rows[-6:]), ensure_ascii=True), flush=True)
    save('progress.json', rows)

after = [file_hash(path) for path in manifest['paths']]
assert after == hashes and notes == before_notes
result = dict(
    purpose='Whole-word acoustic recurrence and unverified DTW landmark candidates, not lyric recognition or timing correction.',
    source_paths=manifest['paths'], source_hashes_before=hashes, source_hashes_after=after,
    audio=metadata, original_notes_unchanged=True, source_words=261, source_note_count=len(notes),
    provenance=dict(model_candidate_file=str(MODEL_OBSERVATIONS),
                    model_candidate_sha256=file_hash(MODEL_OBSERVATIONS),
                    candidate_model='hcX02/echora-mms-300m-multilingual-lyrics-forced-aligner',
                    explicit_alias='di/en/ei forced-label hypotheses; not independently heard/validated',
                    audio_processing='Existing load_waveform mono mean, scipy resample_poly to16000Hz.',
                    feature_grid='Full WAV STFT400sample Hann window,160sample hop,512FFT, no padding. Centers i*.010+.0125s.',
                    features='64logmels80-7600Hz; MFCC1-13/1-20 exclude coefficient0; global channel zscore; cosine distance.',
                    dtw='Subsequence endpoints free; real-frame steps(1,1),(1,2),(2,1), no arbitrary skips. Skip penalty0/.03. Accumulated pair cost/queryframes used for endpoint selection.',
                    original_score_use='Only template overlap/pitch context and candidate comparison; no DTW score-grid forcing.',
                    pitch_treatment='No pitch-shift/resynthesis. Low-order MFCCs reduce harmonic sensitivity but are not pitch/singer invariant; logmel retains it. Singer, backing vocals and duration can confound similarity.',
                    transferred_onsets='Only original unverified model landmark to actual nearest queryframe, then actual DTW path targetframe range. No interpolation or new phonetic labels.',
                    no_new_model_inference=True, cpu_only=True, dependencies_changed=False,
                    responsibility='NO_SPLIT_REQUIRED: standalone read-only acoustic experiment; production modules unchanged.'),
    target_window=target_window, target_original_score=score_context(*target_window),
    direct_target_model_candidate=aliases[260], templates=templates, measurements=rows,
    detailed_paths=detailed, seconds=time.perf_counter() - started,
    status='EXPERIMENTAL_CANDIDATES_ONLY', pronunciation_accuracy='NOT_VERIFIED',
    listening='NOT_RUN', normality='NOT_VERIFIED',
    interpretation='Feature recurrence can reflect melody/backing/singer rather than lexical identity. Controls, path sensitivity and original uncertain template landmarks prevent an accuracy claim. No SVP or production behavior is changed.')
save('summary.json', result)
with (OUT / 'measurements.csv').open('w', encoding='utf-8-sig', newline='') as stream:
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader(); writer.writerows(rows)
print(json.dumps(dict(event='DONE', seconds=result['seconds'], path=str(OUT / 'summary.json'))), flush=True)
