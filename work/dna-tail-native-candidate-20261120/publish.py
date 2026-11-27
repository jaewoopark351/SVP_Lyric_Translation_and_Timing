"""Publish an isolated, unconfirmed tail correspondence draft via existing APIs."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from svp_alignment.alignment.general_lyrics import read_words
from svp_alignment.alignment.multitrack import compose_tracks
from svp_alignment.alignment.track_review import restore_tracks
from svp_alignment.general_pipeline import restore_song
from svp_alignment.jobs.artifacts import ArtifactStore
from svp_alignment.jobs.manager import JobManager
from svp_alignment.jobs.review_summary import summarize_review
from svp_alignment.jobs.state import JobState
from svp_alignment.multitrack_pipeline import finish_tracks
from svp_alignment.project import read_project
from svp_alignment.verification.lyrics_only import verify_lyrics_only
from svp_alignment.verification.multitrack import verify_tracks
from svp_alignment.verification.preservation import file_hash


OUT = Path(__file__).resolve().parent
JOB_ID = '0b25462f-2205-4913-8bf5-a7da7aa51b92'
OLD_ID = '822e2818-39a7-47ae-bee6-c57c8c7ed6c3'
NESTED = ROOT / 'work/dna-real-gui-transport-20261119/run-05c486f0c3a242c9b4c2275211fb7cc9/test-project'
OLD_FOLDER = NESTED / 'work/gradio' / OLD_ID
old_store = ArtifactStore(NESTED)
old_job = JobState.from_manifest(old_store.load_manifest(OLD_ID))
old_context = old_store.read_context(old_job)
old_store.validate_bundle(old_job, completed=True)
assert old_job.status == 'COMPLETED' and old_job.draft_revision == 0
original_manifest = json.loads((ROOT / 'work/korean-jamo-pilot-20261120-hyyoka-38a1/input-contract.json').read_text(encoding='utf-8'))
original_paths = list(map(Path, original_manifest['source_paths']))
paths = tuple(map(Path, old_job.input_summary['paths']))
input_hashes = [file_hash(path) for path in paths]
assert input_hashes == original_manifest['source_hashes_before'] == [file_hash(path) for path in original_paths]
assert input_hashes == old_job.input_summary['input_hashes']
old_files = [old_store.result_folder(OLD_ID) / name for name in old_store.names(old_job)]
protected_files = [*old_files, *(old_store.draft_folder(old_job) / name for name in old_store.names(old_job)),
                   old_store.draft_folder(old_job) / 'review-context.json', OLD_FOLDER / 'manifest.json',
                   OLD_FOLDER / 'audio/result.json']
protected_files.extend(path for path in (ROOT / 'outputs/0aaebdf3-4c20-4906-b2e2-85df98c826e6').iterdir() if path.is_file())
protected_files.extend(path for path in (ROOT / 'work/gradio/0aaebdf3-4c20-4906-b2e2-85df98c826e6/draft').iterdir() if path.is_file())
protected_files.append(ROOT / 'work/gradio/0aaebdf3-4c20-4906-b2e2-85df98c826e6/manifest.json')
protected_hashes = {str(path): file_hash(path) for path in protected_files}
assert not (OUT / 'result.json').exists()
started = time.perf_counter()


def save(name, value):
    with (OUT / name).open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)


def digest_json(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def leaf_differences(a, b, path=()):
    if type(a) is not type(b):
        return [path]
    if isinstance(a, dict):
        if a.keys() != b.keys():
            return [path]
        return [item for key in a for item in leaf_differences(a[key], b[key], path + (key,))]
    if isinstance(a, list):
        if len(a) != len(b):
            return [path]
        return [item for index, (left, right) in enumerate(zip(a, b))
                for item in leaf_differences(left, right, path + (index,))]
    return [] if a == b else [path]


summary = deepcopy(old_job.input_summary)
summary['title'] += '_TAIL_NATIVE_REVIEW_DRAFT'
title = summary['title']
summary['artifact_names'] = [title + '_LYRICS_FILLED.svp', title + ' - Note comparison.csv',
                             title + ' - Lyric verification.csv', title + ' - Verification.md']
context = deepcopy(old_context)
evidence_paths = [
    ROOT / 'work/korean-jamo-pilot-20261120-hyyoka-38a1/ending_context/raw.json',
    ROOT / 'work/korean-jamo-pilot-20261120-hyyoka-38a1/ending_context_wide/raw.json',
    ROOT / 'work/korean-jamo-pilot-20261120-hyyoka-38a1/context-summary.json',
    ROOT / 'work/korean-jamo-pilot-20261120-hyyoka-38a1/input-contract.json',
    OUT / 'score-dtw-summary.json',
]
evidence = [dict(path=str(path), sha256=file_hash(path)) for path in evidence_paths]
score_notes = read_project(paths[0], uploaded=True).target_notes(track_indices=[0])
raw_primary = json.loads(evidence_paths[0].read_text(encoding='utf-8'))
raw_secondary = json.loads(evidence_paths[1].read_text(encoding='utf-8'))
assert raw_primary['source_hashes'] == raw_secondary['source_hashes'] == input_hashes
primary_units = [u for u in raw_primary['syllable_candidates'] if u['source_word_index'] == 260]
secondary_units = [u for u in raw_secondary['syllable_candidates'] if u['source_word_index'] == 260]
assert all(u['source_text'] == 'DNA' and 0 <= u['source_char_start'] < u['source_char_end'] <= 3 for u in primary_units)
derived = []
for part in range(3):
    unit = min((u for u in primary_units if u['source_char_start'] == part), key=lambda u: u['start_s'])
    alternate = min((u for u in secondary_units if u['source_char_start'] == part), key=lambda u: u['start_s'])
    ranked = sorted((abs(n['start_s'] - unit['start_s']), i) for i, n in enumerate(score_notes))
    distance, index = ranked[0]
    derived.append(dict(source_word_index=260, source_char_start=part, native_text=unit['text'],
                        primary_measured_onset_s=unit['start_s'], secondary_measured_onset_s=alternate['start_s'],
                        original_note_number=index + 1, original_note_start_s=score_notes[index]['start_s'],
                        absolute_difference_ms=distance * 1000, second_best_difference_ms=ranked[1][0] * 1000,
                        primary_ctc_p=unit['ctc_p'], status='UNCONFIRMED_MODEL_CANDIDATE'))
derived_note_numbers = [r['original_note_number'] for r in derived]
assert derived_note_numbers == [621, 622, 623]
assert derived[0]['primary_measured_onset_s'] == derived[0]['secondary_measured_onset_s']
assert abs(derived[1]['primary_measured_onset_s'] - derived[1]['secondary_measured_onset_s'] - .1) < 1e-8
assert abs(derived[2]['primary_measured_onset_s'] - derived[2]['secondary_measured_onset_s']) < 1e-8
save('native-head-derivation.json', dict(
    basis='Primary native fair-context source260 candidates matched to nearest original note onset over all625notes.',
    primary_raw=str(evidence_paths[0]), primary_sha256=file_hash(evidence_paths[0]),
    secondary_raw=str(evidence_paths[1]), secondary_sha256=file_hash(evidence_paths[1]),
    model_id=original_manifest['model_id'], revision=original_manifest['revision'], parts=derived,
    ambiguity='Secondary context N starts100ms earlier. Low-scoring A diphthong and all long-tail release remain UNKNOWN.',
    note_timing='UNCHANGED', user_confirmed=False))
agent_review = dict(
    actor='agent', user_confirmed=False, publication='PARTIAL_REVIEW_DRAFT', normality='FAIL',
    original_source_job=OLD_ID, evidence=evidence, deterministic_native_derivation=derived,
    purpose='Relocate source260 DNA from note620 to621-625 and retain note620 as previous-word continuation candidate.',
    interpretation='The primary native Korean fair-context source260 D/N/A candidates independently choose original notes621/622/623 by nearest onset. The second native context agrees on D/A but has a100ms N shift. Original-score/WAV-only DTW is separate nonlexical recurrence evidence. No candidate is listened ground truth.',
    limitations='17 source words remain unplaced; other phrase drifts and original placeholder notes remain. D/N/A boundaries and especially held-vowel notes624/625 are unconfirmed. Word257/258/259 heads are untouched.',
    original_mms_observations_unchanged=True,
    original_mms_result=dict(path=str(OLD_FOLDER / 'audio/result.json'),
                             sha256=protected_hashes[str(OLD_FOLDER / 'audio/result.json')]),
    original_model_provenance=deepcopy(old_context['provenance']),
    observations_policy='No native-model or DTW time or confidence is inserted into the saved MMS word/syllable observations.',
    note_timing='UNCHANGED', original_score_note_start_s=[230.4, 230.595, 230.855, 231.305, 231.89],
    confirmed_flags_policy='All four existing correction API edits use confirmed=False; no USER_CONFIRMED status.')
context['provenance'].update(cache_reused=True, original_source_job=OLD_ID,
                             fresh_inference_for_this_job='NOT_RUN', agent_model_review=agent_review)
baseline = restore_song(paths, summary, context)
baseline_alignment = restore_tracks(baseline.review_context['alignment'])
before_syllables = deepcopy([lane['alignment']['syllables'] for lane in baseline_alignment['lanes']])
before_words = deepcopy([lane['alignment']['words'] for lane in baseline_alignment['lanes']])
before_missing = deepcopy([lane['alignment']['unplaced'] for lane in baseline_alignment['lanes']])
before_actions = deepcopy(baseline_alignment['note_actions'])
heads_before = {word: [i for i, action in before_actions.items()
                       if action['word_index'] == word and action['action'] == 'WORD_START']
                for word in (257, 258, 259)}
edits = [dict(note_number=derived_note_numbers[0], action='WORD_START', word_index=260, end_note_number=625,
              confirmed=False),
         dict(note_number=derived_note_numbers[1], action='NEXT_SYLLABLE', word_index=260, syllable_index=1,
              confirmed=False),
         dict(note_number=derived_note_numbers[2], action='NEXT_SYLLABLE', word_index=260, syllable_index=2,
              confirmed=False),
         dict(note_number=derived_note_numbers[0] - 1, action='SUSTAIN', word_index=259, confirmed=False)]
prepared = baseline
for edit in edits:
    prepared = restore_song(paths, summary, prepared.review_context, edit=edit)
alignment = restore_tracks(prepared.review_context['alignment'])
for lane in alignment['lanes']:
    for local, global_index in enumerate(lane['global_note_indices']):
        if not 619 <= global_index <= 624:
            continue
        action = lane['alignment']['note_actions'][local]
        if global_index == 619:
            reason = ('에이전트의 검토 초안입니다. 앞 원문 단어의 기존 시작은 유지하고 이 음표를 '
                      '앞 음절 지속 후보로 연결했습니다. 해당 단어의 시작·지속 종료·실제 가창은 미확인입니다. '
                      '사용자가 확인한 결과가 아닙니다.')
        elif global_index >= 623:
            reason = ('에이전트의 마지막 A 지속음 후보입니다. 모델 간 공통 시작 후보는 있으나 '
                      '이 긴 꼬리의 실제 발음·종료는 검증하지 않았습니다. UNKNOWN/NEEDS_REVIEW이며 '
                      '사용자가 확인한 결과가 아닙니다. 기존 MMS 관측 시각과 원본 음표 시각은 유지합니다.')
        else:
            reason = ('에이전트가 한국어 자모 CTC의 주 문맥 후보와 기존 음표의 가까운 시작을 '
                      '대응해 제안한 마지막 DNA 배치입니다. 다른 문맥의 N 시작은 0.1초 다릅니다. '
                      'D/N/A 경계·실제 가창은 미확인이고 '
                      '사용자 확인이 아닙니다. 기존 MMS 관측 시각과 원본 음표 시각은 유지합니다.')
        action.update(reason=reason, review_status='NEEDS_REVIEW')
        lane['alignment']['unknown'][local] = reason
alignment = compose_tracks(alignment['lanes'], alignment['selection_signature'])
prepared = finish_tracks(prepared.document, summary, alignment,
                         prepared.provenance, prepared.review_context['edits'])
assert before_syllables == [lane['alignment']['syllables'] for lane in alignment['lanes']]
assert before_words == [lane['alignment']['words'] for lane in alignment['lanes']]
assert before_missing == [lane['alignment']['unplaced'] for lane in alignment['lanes']]
assert heads_before == {word: [i for i, action in alignment['note_actions'].items()
                              if action['word_index'] == word and action['action'] == 'WORD_START']
                       for word in (257, 258, 259)}
assert all(edit['confirmed'] is False for edit in prepared.review_context['edits'])
assert not any(action['review_status'] == 'USER_CONFIRMED' for action in alignment['note_actions'].values())
for index in range(619):
    assert alignment['note_actions'][index] == before_actions[index]
document = prepared.document
before = document.target_notes(track_indices=[0])
after = document.target_notes(project=prepared.updated, track_indices=[0])
assert len(before) == len(after) == 625
assert all({k: v for k, v in a['note'].items() if k != 'lyrics'} ==
           {k: v for k, v in b['note'].items() if k != 'lyrics'} for a, b in zip(before, after))
allowed_paths = {tuple(note['locator']) + ('lyrics',) for note in before}
assert set(leaf_differences(document.data, prepared.updated)).issubset(allowed_paths)
verify_lyrics_only(document, prepared.updated, track_indices=[0])
words = read_words(paths[1])
semantic_verification = verify_tracks(words, alignment, after, summary['selection'])
assert len(words) == len(prepared.lyric_rows) == 261
assert [row['source_word_index'] for row in prepared.lyric_rows] == list(range(261))
store = ArtifactStore(ROOT)
job = JobState(JOB_ID, input_summary=summary)
job.summary = summarize_review(job, prepared, prepared.comparison_rows, prepared.lyric_rows)
assert job.summary['unresolved_notes'] == 23 and job.summary['unplaced_words'] == 17
assert job.summary['confirmed_notes'] == 0 and job.summary['symbol_risks'] == 0
assert job.summary['placement_complete'] is False and job.summary['fresh_analysis'] == 'NOT_RUN'
assert job.summary['provenance']['cache_reused'] is True
resolved_paths = dict(job_folder=str(store.job_folder(JOB_ID)), output_folder=str(store.result_folder(JOB_ID)))
assert not store.job_folder(JOB_ID).exists() and not store.result_folder(JOB_ID).exists()
save('resolved-publication-paths.json', resolved_paths)
print(json.dumps(resolved_paths), flush=True)
store.create(JOB_ID)
rows, lyrics, report, hashes_by_name = store.write_draft(job, prepared)
job.artifact_hashes = hashes_by_name
job.review_context_hash = store.context_hash(job)
job.status, job.stage, job.progress = 'REVIEW_READY', '에이전트 미확인 마지막 DNA 검토 초안', 1.0
store.save_manifest(job)
store.validate_bundle(job, prepared=prepared)
manager = JobManager(root=ROOT)
recovered = manager.recover(JOB_ID)
assert recovered['status'] == 'REVIEW_READY', recovered.get('error')
published = manager.export(JOB_ID)
assert published['status'] == 'COMPLETED', published.get('error')
assert published['stage'] == '부분 초안 저장 완료'
assert len(published['files']) == 4
new_manager = JobManager(root=ROOT)
roundtrip = new_manager.recover(JOB_ID)
assert roundtrip['status'] == 'COMPLETED', roundtrip.get('error')
assert roundtrip['summary'] == published['summary']
recovered_job = JobState.from_manifest(store.load_manifest(JOB_ID))
recovered_context = store.read_context(recovered_job)
assert recovered_context == json.loads(json.dumps(prepared.review_context))
assert digest_json(recovered_context['alignment']['lanes'][0]['alignment']['syllables']) == digest_json(before_syllables[0])
written = read_project(published['files'][0], uploaded=True)
assert written.suffix == document.suffix
assert written.data == prepared.updated
assert set(leaf_differences(document.data, written.data)).issubset(allowed_paths)
verify_lyrics_only(document, written.data, track_indices=[0])
verify_tracks(words, restore_tracks(recovered_context['alignment']),
              written.target_notes(track_indices=[0]), summary['selection'])
assert [file_hash(path) for path in paths] == input_hashes
assert [file_hash(path) for path in original_paths] == input_hashes
assert all(file_hash(path) == digest for path, digest in protected_hashes.items())
changes = [dict(note=index + 1, start_s=before[index]['start_s'], end_s=before[index]['end_s'],
                before=before_actions[index], after=action)
           for index, action in alignment['note_actions'].items() if action != before_actions[index]]
assert [row['note'] for row in changes] == [620, 621, 622, 623, 624, 625]
artifact_hashes = {str(path): file_hash(path) for path in published['files']}
result = dict(job_id=JOB_ID, files=published['files'], artifact_hashes=artifact_hashes,
              status=published['status'], stage=published['stage'],
              publication='PARTIAL_REVIEW_DRAFT', normality='FAIL', overall='NOT_VERIFIED',
              user_confirmed=False, summary=published['summary'],
              previous_job=OLD_ID, original_source_paths=list(map(str, original_paths)),
              input_hashes=input_hashes, source_inputs_unchanged=True, managed_inputs_unchanged=True,
              previous_artifacts_unchanged=True, previous_experimental_job_unchanged=True, protected_file_hashes=protected_hashes,
              original_mms_observations_unchanged=True, cached_syllable_evidence_sha256=digest_json(before_syllables),
              all625_notes_order_and_non_lyrics_fields_preserved=True,
              full_project_non_lyrics_comparison='PASS', suffix_preserved=True,
              all261_source_words_ledger='PASS', semantic_verification=semantic_verification,
              parse='PASS', root_job_manager_recovery='PASS', full4artifact_roundtrip='PASS',
              source_order='PASS', symbol_risks=0, confirmed_notes=0, changed_note_numbers=[620,621,622,623,624,625],
              previous_unassigned=28, candidate_unassigned=23, unplaced_words=17,
              word257_258_259_heads_unchanged=True, review_edits=edits, deterministic_native_derivation=derived,
              actual_studio_open='NOT_RUN_USER_ESC_STOPPED', synthesis='NOT_RUN', listening='NOT_RUN',
              responsibility='NO_SPLIT_REQUIRED: standalone publication of an existing-policy review draft; no production edits.',
              seconds=time.perf_counter() - started)
save('placement-changes.json', changes)
save('recovered-snapshot.json', roundtrip)
save('result.json', result)
print(json.dumps({k: v for k, v in result.items() if k in
                 ('job_id', 'files', 'stage', 'normality', 'candidate_unassigned', 'unplaced_words', 'seconds')},
                 ensure_ascii=True), flush=True)
