"""Build source-exact coarse benchmark anchors from immutable saved ASR output."""

from collections import Counter
from copy import deepcopy
import csv
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from svp_alignment.alignment.general_lyrics import read_words
from svp_alignment.audio.asr_reference import map_recognition, _observations, RECOGNITION_POLICY
from svp_alignment.audio.model_catalog import QWEN_MODEL
from svp_alignment.audio.transcript import clean_qwen_token, normalize_words
from svp_alignment.verification.preservation import file_hash


ASR_PATH = ROOT / 'work/dna-end-to-end-20261119/whisper-original.json'
MMS_PATH = ROOT / 'work/korean-validation-dna-mms-20261119/audio/result.json'
QWEN_PATH = ROOT / 'work/timing-phrase-pilot-20261119-qwen-exact-518f/comparison.json'
OUT = Path(__file__).resolve().parent
AGREEMENT_SECONDS = .25

raw = json.loads(ASR_PATH.read_text(encoding='utf-8'))
paths = raw['paths']
hashes = [file_hash(path) for path in paths]
if hashes != raw['hashes']:
    raise ValueError('Whisper observations do not identify the exact current source files.')
duration = raw['audio']['duration']
source = read_words(paths[1])
words = normalize_words(source, QWEN_MODEL, 'kor')
if len(words) != 261:
    raise ValueError('Unexpected source token count; the benchmark must be reviewed.')

items = []
for chunk in raw['result']['chunks']:
    timestamp = chunk.get('timestamp')
    start, end = timestamp if isinstance(timestamp, (tuple, list)) and len(timestamp) == 2 else (None, None)
    items.append(dict(text=chunk['text'], start_time=start, end_time=end))
original_items = deepcopy(items)

# Reject identical observation copies as a pair, without silently choosing a
# stride copy as correct. Legitimate repeated words at distinct times remain.
keys = [(clean_qwen_token(item['text']), item['start_time'], item['end_time']) for item in items]
copies = Counter(keys)
duplicate_indices = [index for index, key in enumerate(keys) if key[0] and copies[key] > 1]
for index in duplicate_indices:
    items[index]['start_time'] = items[index]['end_time'] = None

observations = _observations(items, duration)
mapped = map_recognition(words, items, duration)
for index, (original, match) in enumerate(zip(source, mapped)):
    if any(match[key] != original[key] for key in ('word_index', 'line', 'column', 'source')):
        raise AssertionError('ASR mapping changed source identity.')

# Add a conservative local-context screen. Exact unique isolated matches remain
# available for audit but do not become trusted lexical benchmark anchors.
runs, current = [], []
for index, match in enumerate(mapped):
    if match['recognition_status'] != 'MATCHED':
        if current:
            runs.append(current)
        current = []
        continue
    adjacent = (current and current[-1] + 1 == index
                and mapped[current[-1]]['recognized_unit_indices'][-1] + 1 == match['recognized_unit_indices'][0]
                and mapped[current[-1]]['end'] <= match['start'])
    if current and not adjacent:
        runs.append(current)
        current = []
    current.append(index)
if current:
    runs.append(current)
run_lengths = {index: len(run) for run in runs for index in run}

mms = json.loads(MMS_PATH.read_text(encoding='utf-8'))
if mms['provenance']['wav_sha256'] != hashes[2] or len(mms['words']) != len(source):
    raise ValueError('MMS cache is not from the exact supplied WAV and source token sequence.')
for original, span in zip(source, mms['words']):
    if original['source'] != span['source'] or original['word_index'] != span['word_index']:
        raise ValueError('MMS source word identity differs.')

qwen = json.loads(QWEN_PATH.read_text(encoding='utf-8'))
if list(qwen['source_hashes_before'].values()) != list(qwen['source_hashes_after'].values()):
    raise ValueError('Phrase Qwen input preservation did not pass.')
if qwen['source_hashes_before']['.wav'] != hashes[2]:
    raise ValueError('Phrase Qwen cache is not from the exact supplied WAV.')
qwen_rows = {row['word_index']: row for row in qwen['rows']}


def comparison(start, end, other_start, other_end):
    valid = all(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
                for value in (other_start, other_end)) and 0 <= other_start < other_end <= duration
    if not valid:
        return dict(status='NO_VALID_SECONDARY_WORD_WINDOW')
    delta = start - other_start
    return dict(status='COARSE_START_AGREEMENT' if abs(delta) <= AGREEMENT_SECONDS else 'COARSE_START_DISAGREEMENT',
                start_delta_ms=round(1000 * delta, 3), end_delta_ms=round(1000 * (end - other_end), 3),
                window_overlap_s=max(0., min(end, other_end) - max(start, other_start)),
                secondary_start_s=other_start, secondary_end_s=other_end)


anchors, candidates, ledger = [], [], []
for index, match in enumerate(mapped):
    row = dict(source[index], recognition_status=match['recognition_status'],
               status=match['status'], reason=match['reason'],
               recognized_unit_indices=match['recognized_unit_indices'],
               context_run_length=run_lengths.get(index, 0),
               normalized_exact_match=match['recognition_status'] == 'MATCHED',
               independent_acoustic_accuracy_verified=False)
    if match['recognition_status'] == 'MATCHED':
        row.update(start_s=match['start'], end_s=match['end'],
                   recognized_text=[original_items[unit]['text'] for unit in match['recognized_unit_indices']],
                   mms=comparison(match['start'], match['end'], mms['words'][index]['start'], mms['words'][index]['end']))
        secondary = qwen_rows.get(index)
        if secondary is not None and secondary['source'] == source[index]['source']:
            row['phrase_qwen'] = comparison(match['start'], match['end'],
                                            secondary.get('qwen_phrase_start_s'), secondary.get('qwen_phrase_end_s'))
        else:
            row['phrase_qwen'] = dict(status='OUTSIDE_SAVED_PHRASE_SCOPE')
        row['benchmark_anchor'] = run_lengths.get(index, 0) >= 2
        row['anchor_basis'] = ('EXACT_UNIQUE_MONOTONIC_RECOGNITION_WITH_ADJACENT_CONTEXT'
                               if row['benchmark_anchor'] else 'ISOLATED_EXACT_UNIQUE_CANDIDATE')
        candidates.append(row)
        if row['benchmark_anchor']:
            anchors.append(row)
    else:
        row['benchmark_anchor'] = False
    ledger.append(row)

used = [unit for row in anchors for unit in row['recognized_unit_indices']]
consensus = [row for row in anchors if row['mms']['status'] == 'COARSE_START_AGREEMENT']
assert len(used) == len(set(used))
assert all(left['end_s'] <= right['start_s'] for left, right in zip(anchors, anchors[1:]))
assert [row['word_index'] for row in ledger] == list(range(len(source)))
assert not set(used).intersection(duplicate_indices)
assert [file_hash(path) for path in paths] == hashes

# Exercise the reused source/timing rejection contract with meaningful failure
# cases; these never touch production or the supplied files.
synthetic = normalize_words([{'source': 'go'}, {'source': 'go'}], QWEN_MODEL, 'eng')
ambiguous = map_recognition(synthetic, [dict(text='go', start_time=0., end_time=.2)], 1.)
assert all(row['status'] == 'UNKNOWN' for row in ambiguous)
bad = map_recognition(normalize_words([{'source': 'go'}], QWEN_MODEL, 'eng'),
                      [dict(text='go', start_time=.2, end_time=.1)], 1.)
assert bad[0]['recognition_status'] == 'INVALID_OBSERVATION'

result = dict(description='Trusted exact-text coarse anchors only, not trusted phonetic timing or ground truth. TXT retained verbatim with all 261 source identities. New model inference NOT_RUN.',
              source_paths=paths, input_hashes=hashes, source_word_count=len(source),
              provenance=dict(asr_model_id='openai/whisper-large-v3', model_snapshot=raw['model'],
                              raw_asr_path=str(ASR_PATH), raw_asr_sha256=file_hash(ASR_PATH),
                              recognition_policy=RECOGNITION_POLICY,
                              normalization='existing clean_qwen_token exact normalization; no fuzzy spelling match',
                              duplicate_policy='all identical normalized text/start/end copies invalidated',
                              local_context_policy='at least 2 consecutive source words and adjacent recognized observation ranges',
                              mms_cache_path=str(MMS_PATH), mms_cache_sha256=file_hash(MMS_PATH),
                              phrase_qwen_comparison_path=str(QWEN_PATH), phrase_qwen_comparison_sha256=file_hash(QWEN_PATH),
                              coarse_start_agreement_window_seconds=AGREEMENT_SECONDS,
                              word_window_ends='model word spans, not measured vocal releases',
                              listening='NOT_RUN', overall='NOT_VERIFIED'),
              statistics=dict(raw_observations=len(items), duplicate_observation_indices=duplicate_indices,
                              timing_issue_observations=sum(bool(item['issue']) for item in observations),
                              recognition_counts=dict(Counter(row['recognition_status'] for row in mapped)),
                              exact_unique_coarse_candidates=len(candidates), context_supported_anchors=len(anchors),
                              coarse_multi_model_consensus_anchors=len(consensus),
                              mms_anchor_comparison=dict(Counter(row['mms']['status'] for row in anchors)),
                              phrase_qwen_anchor_comparison=dict(Counter(row['phrase_qwen']['status'] for row in anchors))),
              anchors=anchors, consensus_anchors=consensus,
              consensus_interpretation='Both saved model starts agree within the stated coarse window. Original starts are retained separately; neither averaging nor phonetic accuracy is asserted. Unique recognition is algorithmic identity only.',
              exact_unique_candidates=candidates, source_ledger=ledger,
              rejected_observations=[dict(item, duplicate_copy=item['index'] in duplicate_indices)
                                     for item in observations if item['issue']])
(OUT / 'anchors.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
flat = [dict(word_index=row['word_index'], line=row['line'], source=row['source'],
             start_s=row['start_s'], end_s=row['end_s'], context_run_length=row['context_run_length'],
             mms_status=row['mms']['status'], mms_start_delta_ms=row['mms'].get('start_delta_ms'),
             phrase_qwen_status=row['phrase_qwen']['status']) for row in anchors]
with (OUT / 'anchors.csv').open('w', encoding='utf-8-sig', newline='') as stream:
    writer = csv.DictWriter(stream, fieldnames=list(flat[0]) if flat else ['word_index'])
    writer.writeheader()
    writer.writerows(flat)
print(json.dumps(result['statistics'], ensure_ascii=True))
print(OUT / 'anchors.json')
