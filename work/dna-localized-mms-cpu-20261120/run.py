"""CPU-only localization ablation of immutable exact-WAV MMS emissions."""

from copy import deepcopy
import json
import math
from pathlib import Path
from statistics import median
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import numpy as np
import torch

from svp_alignment.alignment.general_lyrics import read_words
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.audio.ctc_decoding import decode_words
from svp_alignment.audio.observation_window import rebase_ctc_observations
from svp_alignment.audio.transcript import normalize_words
from svp_alignment.project import read_project
from svp_alignment.verification.general_lyrics import verify_placement
from svp_alignment.verification.preservation import file_hash


OUT = Path(__file__).resolve().parent
CACHE = ROOT / 'work/echora-dna-benchmark-20261119-42af'
FRESH = ROOT / ('work/dna-real-gui-transport-20261119/'
                'run-05c486f0c3a242c9b4c2275211fb7cc9/test-project/work/gradio/'
                '822e2818-39a7-47ae-bee6-c57c8c7ed6c3/audio/result.json')
torch.set_num_threads(2)
torch.set_num_interop_threads(1)
started = time.perf_counter()


def save(name, value):
    (OUT / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


manifest = json.loads((CACHE / 'input.json').read_text(encoding='utf-8'))
inference = json.loads((CACHE / 'mms-inference.json').read_text(encoding='utf-8'))
paths = manifest['paths']
before_hashes = [file_hash(path) for path in paths]
assert before_hashes == manifest['source_hashes']
assert before_hashes[-1] == 'e55c1e4259be717ffcf2ebac4e2cdd34117ada7f44bb8555533cb8937f5890a3'
assert inference['frame_samples'] == 320 and inference['frame_center_samples'] == 200
posterior = np.load(CACHE / 'mms-logprobs.npy', mmap_mode='r')
duration = manifest['audio']['duration']
samples = ((manifest['audio']['frames'] * 16000 + manifest['audio']['sample_rate'] - 1)
           // manifest['audio']['sample_rate'])
assert posterior.shape == (1 + (samples - 400) // 320, len(inference['labels']))
assert posterior.dtype == np.float32 and np.isfinite(posterior).all()
assert np.max(np.abs(np.exp(posterior).sum(axis=1) - 1)) < 1e-5
words = read_words(paths[1])
normalized = normalize_words(words, 'MMS_FA', 'auto')
notes = read_project(paths[0], uploaded=True).target_notes()
notes_before = deepcopy(notes)
fresh = json.loads(FRESH.read_text(encoding='utf-8'))
assert fresh['provenance']['wav_sha256'] == before_hashes[-1]
assert fresh['provenance']['model_sha256'] == inference['model_sha256']
assert [word['normalized'] for word in normalized] == [word['normalized'] for word in fresh['words']]


def localized_decode(ids, start, end):
    # Frame zero is centered at200/16000s. Rebase by frameindex*320/16000,
    # never by requested start, and never create evenly allocated times.
    first = max(0, math.ceil((start * 16000 - 200) / 320))
    stop = min(len(posterior), math.ceil((end * 16000 - 200) / 320))
    offset = first * 320 / 16000
    descriptor = dict(requested_start_s=start, requested_end_s=end,
                      first_frame=first, stop_frame=stop, applied_offset_s=offset,
                      duration_s=end - offset, first_frame_center_s=offset + .0125,
                      last_frame_center_s=(stop - 1) * .02 + .0125,
                      frames=stop - first,
                      frame_end_clipping='decode_words clips only at requested local end')
    selected = [dict(normalized[index], word_index=local, global_word_index=index)
                for local, index in enumerate(ids)]
    decoded = decode_words(np.array(posterior[first:stop], copy=True), inference['labels'],
                           selected, 'MMS_FA', descriptor['duration_s'])
    decoded = rebase_ctc_observations(decoded, descriptor, duration)
    assert all(start <= char['start'] < char['end'] <= end
               for word in decoded for char in word.get('chars', []))
    assert all(left['end'] <= right['start'] for left, right in zip(decoded, decoded[1:]))
    for local, (source_id, row) in enumerate(zip(ids, decoded)):
        assert row['word_index'] == local and row['global_word_index'] == source_id
        assert row['source'] == words[source_id]['source']
    return decoded, descriptor


def metrics(selected_words, observations, selected_notes, ids, note_ids):
    alignment = match_words_to_notes(selected_words, observations, selected_notes)
    rendered = [dict(note, lyrics=alignment['lyric_fields'].get(i, note['lyrics']))
                for i, note in enumerate(selected_notes)]
    checked = verify_placement(selected_words, alignment, rendered)
    residuals = [abs(selected_notes[note]['start_s'] - alignment['syllables'][sid]['onset'])
                 for note, selection in alignment['assignments'].items() for sid in selection
                 if alignment['syllables'][sid]['onset'] is not None]
    rows = []
    for local, source_id in enumerate(ids):
        owned = alignment['word_spans'].get(local, [])
        span = observations[local]
        rows.append(dict(global_word_index=source_id, line=words[source_id]['line'],
                         source=words[source_id]['source'], start_s=span.get('start'), end_s=span.get('end'),
                         ctc_p=span.get('p'), note_numbers=[note_ids[i] + 1 for i in owned],
                         note_starts_s=[selected_notes[i]['start_s'] for i in owned],
                         unplaced_reason=alignment['unplaced'].get(local),
                         source_parts=[{k: item[k] for k in
                                        ('part', 'source_text', 'onset', 'end', 'boundary_basis', 'p')}
                                       for item in alignment['syllables'] if item['word'] == local]))
    return dict(placed_words=len(alignment['word_spans']),
                missing_word_indices=[ids[i] for i in sorted(alignment['unplaced'])],
                compressed_attack_notes=[note_ids[i] + 1 for i, owned in alignment['assignments'].items()
                                         if len(owned) > 1],
                unassigned_note_numbers=[note_ids[i] + 1 for i, action in alignment['note_actions'].items()
                                         if action['action'] == 'UNASSIGNED_ORIGINAL'],
                sustain_notes=len(alignment['continuations']),
                median_abs_candidate_to_score_residual_ms=(1000 * median(residuals) if residuals else None),
                max_abs_candidate_to_score_residual_ms=(1000 * max(residuals) if residuals else None),
                verification=checked, words=rows), alignment


all_ids = list(range(len(words)))
full, full_descriptor = localized_decode(all_ids, 29.025, duration)
save('controlled-full-observations.json', dict(descriptor=full_descriptor, words=full))
full_metrics, full_alignment = metrics(words, full, notes, all_ids, list(range(len(notes))))
fresh_metrics, _ = metrics(words, fresh['words'], notes, all_ids, list(range(len(notes))))
save('controlled-full-placement.json', full_metrics)
save('fresh-production-placement.json', fresh_metrics)
print(json.dumps(dict(event='baseline', controlled_placed=full_metrics['placed_words'],
                      controlled_missing=full_metrics['missing_word_indices'],
                      fresh_placed=fresh_metrics['placed_words']), ensure_ascii=True), flush=True)

# Coarse search priors retain explicit original score and independent ASR bases.
# The ASR intro and ending repeated phrase are rejected as timing anchors.
cases = [
    dict(name='intro_lines_1_2', lines=[1, 2], window=[29.025, 36.5],
         basis='Original first note29.775s, score run through35.790s; intro ASR rejected.',
         sensitivity=[[29.525, 36.0]]),
    dict(name='chorus_a_lines_23_24', lines=[23, 24], window=[91.45, 96.70],
         basis='Original isolated score run91.695-96.435; independent exact-context ASR words94-97 at91.86-94.46.',
         sensitivity=[[90.0, 96.70], [91.45, 99.15]]),
    dict(name='mixed_lines_26_29', lines=[26, 27, 28, 29], window=[103.8, 112.23],
         basis='Previous DNA score ends103.790; next source line starts112.14 in exact-context ASR and112.230 score.',
         sensitivity=[[104.7, 112.23], [103.8, 112.69]]),
    dict(name='chorus_b_lines_47_48', lines=[47, 48], window=[167.3, 172.3],
         basis='Original isolated score run167.590-172.095; exact-context ASR words214-215 at168.08-170.30.',
         sensitivity=[[166.9, 172.3], [167.3, 174.8]]),
    dict(name='ending_line_66', lines=[66], window=[226.5, duration],
         basis='Requested final broad window; terminal score through233.720; ASR final repeated phrase identity not trusted.',
         sensitivity=[[228.1, duration], [229.9, duration], [226.5, 233.9], [226.5, 233.72]]),
]
results = []
combined = deepcopy(full)
for case in cases:
    ids = [i for i, row in enumerate(words) if row['line'] in case['lines']]
    selected_words = [dict(words[i], word_index=local, global_word_index=i) for local, i in enumerate(ids)]
    lo, hi = case['window']
    note_ids = [i for i, note in enumerate(notes) if note['end_s'] > lo and note['start_s'] < hi]
    selected_notes = [notes[i] for i in note_ids]
    baseline_observations = [dict(full[i], word_index=local) for local, i in enumerate(ids)]
    baseline_metrics, _ = metrics(selected_words, baseline_observations, selected_notes, ids, note_ids)
    item = dict(case, word_indices=ids, original_note_numbers=[i + 1 for i in note_ids],
                baseline=baseline_metrics, variants=[])
    for variant_index, (start, end) in enumerate([case['window'], *case['sensitivity']]):
        try:
            decoded, descriptor = localized_decode(ids, start, end)
            candidate_metrics, _ = metrics(selected_words, decoded, selected_notes, ids, note_ids)
            variant = dict(window=[start, end], status='MODEL_CANDIDATES_ONLY',
                           descriptor=descriptor, metrics=candidate_metrics,
                           low_score_word_indices=[ids[i] for i, word in enumerate(decoded) if word['p'] < .05],
                           words_with_window_edge_char=[ids[i] for i, word in enumerate(decoded)
                                                       if any(abs(char['start'] - descriptor['first_frame_center_s']) < 1e-7
                                                              or abs(char['end'] - end) < 1e-7
                                                              for char in word['chars'])])
            save(case['name'] + f'-variant-{variant_index}-observations.json',
                 dict(descriptor=descriptor, words=decoded))
            if variant_index == 0:
                for source_id, row in zip(ids, decoded):
                    combined[source_id] = dict(row, word_index=source_id)
        except Exception as error:
            variant = dict(window=[start, end], status='HARD_FAIL', error=str(error),
                           traceback=traceback.format_exc())
        item['variants'].append(variant)
    results.append(item)
    save('progress.json', results)
    print(json.dumps(dict(event=case['name'], baseline_missing=baseline_metrics['missing_word_indices'],
                          variants=[dict(window=v['window'], status=v['status'],
                                         missing=v.get('metrics', {}).get('missing_word_indices'),
                                         compressed=len(v.get('metrics', {}).get('compressed_attack_notes', [])))
                                    for v in item['variants']]), ensure_ascii=True), flush=True)

combined_metrics, _ = metrics(words, combined, notes, all_ids, list(range(len(notes))))
save('combined-primary-observations.json', dict(words=combined))
save('combined-primary-placement.json', combined_metrics)
after_hashes = [file_hash(path) for path in paths]
assert before_hashes == after_hashes and notes == notes_before
result = dict(
    purpose='Diagnostic of segmentation alone with identical cached posterior; no SVP output or production edits.',
    accuracy='NOT_VERIFIED', listening='NOT_RUN', normality='NOT_VERIFIED',
    source_paths=paths, source_hashes_before=before_hashes, source_hashes_after=after_hashes,
    note_count=len(notes), source_words=len(words), original_note_fields_unchanged=True,
    provenance=dict(cache=str(CACHE / 'mms-logprobs.npy'), cache_sha256=file_hash(CACHE / 'mms-logprobs.npy'),
                    shape=list(posterior.shape), dtype=str(posterior.dtype),
                    input_manifest_sha256=file_hash(CACHE / 'input.json'),
                    inference_manifest=inference, inference_manifest_sha256=file_hash(CACHE / 'mms-inference.json'),
                    benchmark_source_sha256=file_hash(CACHE / 'benchmark.py'),
                    normalization='Current normalize_words(words,MMS_FA,auto); same tokens as fresh production.',
                    controlled_baseline='Same full-WAV cached emissions; first frame chosen from29.025s score window.',
                    fresh_production_reference=str(FRESH), fresh_production_reference_sha256=file_hash(FRESH),
                    cpu_only=True, torch_threads=2, new_model_inference='NOT_RUN',
                    timestamp_contract='Original frame i center=(i*320+200)/16000; rebase once by first_frame*320/16000. No interpolated timestamps.',
                    responsibility='NO_SPLIT_REQUIRED: standalone controlled experiment; existing decoding/matching/verification owners reused.'),
    controlled_baseline=full_metrics, fresh_production_reference=fresh_metrics,
    cases=results, combined_primary=combined_metrics,
    seconds=time.perf_counter()-started,
    interpretation='Forced CTC targets get nonempty spans by construction. Coverage and score residuals are candidate diagnostics, not verified pronunciation accuracy. Search windows can move failures elsewhere; all variants retained.')
save('summary.json', result)
print(json.dumps(dict(event='DONE', seconds=result['seconds'], baseline_missing=full_metrics['missing_word_indices'],
                      combined_missing=combined_metrics['missing_word_indices'],
                      combined_compressed=len(combined_metrics['compressed_attack_notes']),
                      combined_unassigned=len(combined_metrics['unassigned_note_numbers']),
                      path=str(OUT / 'summary.json')), ensure_ascii=True), flush=True)
