"""Publish a separate, preservation-checked draft using the existing observations."""
from collections import Counter
import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from svp_alignment.general_pipeline import prepare_song
from svp_alignment.jobs.artifacts import ArtifactStore
from svp_alignment.jobs.review_summary import summarize_review
from svp_alignment.jobs.state import JobState
from svp_alignment.jobs.song_inputs import inspect_song
from svp_alignment.project import read_project
from svp_alignment.verification.lyrics_only import verify_lyrics_only
from svp_alignment.verification.preservation import file_hash

root = Path.cwd().resolve(strict=True)
evidence = (root / 'work/korean-placement-timing-fix-20261119').resolve(strict=True)
workspace = (root / 'work/korean-validation-dna-mms-20261119').resolve(strict=True)
assert evidence.is_relative_to(root / 'work') and workspace.is_relative_to(root / 'work')
result_path = evidence / 'export-result.json'
assert not result_path.exists()
original_summary = json.loads((workspace / 'input-summary.json').read_text(encoding='utf-8'))
previous = json.loads((workspace / 'export-result.json').read_text(encoding='utf-8'))
old_files = [Path(value) for value in previous['files']]
old_hashes = [file_hash(path) for path in old_files]
paths = tuple(Path(value) for value in original_summary['paths'])
source_hashes = [file_hash(path) for path in paths]
summary = inspect_song(*paths, language='auto', model_choice='auto')
assert summary['input_hashes'] == source_hashes == original_summary['input_hashes']
assert summary['model_id'] == 'MMS_FA'
started = perf_counter()
prepared = prepare_song(paths, summary, workspace,
    progress=lambda label, fraction: print(json.dumps(
        {'label': label, 'fraction': fraction}, ensure_ascii=False), flush=True))
elapsed = perf_counter() - started
assert prepared.provenance['cache_reused'], 'No acoustic rerun is required for a placement fix'
verify_lyrics_only(prepared.document, prepared.updated)
before = prepared.document.target_notes()
after = prepared.document.target_notes(project=prepared.updated)
assert len(before) == len(after) == 625
assert all({key: value for key, value in old['note'].items() if key != 'lyrics'} ==
           {key: value for key, value in new['note'].items() if key != 'lyrics'}
           for old, new in zip(before, after))

store = ArtifactStore(root)
job = JobState(str(uuid4()), input_summary=summary)
print(json.dumps({'resolved_job_folder': str(store.job_folder(job.job_id)),
                  'resolved_output_folder': str(store.result_folder(job.job_id))}, ensure_ascii=False), flush=True)
assert not store.job_folder(job.job_id).exists()
assert not store.result_folder(job.job_id).exists()
store.create(job.job_id)
rows, lyrics, report, hashes = store.write_draft(job, prepared)
job.prepared = prepared
job.comparison_rows, job.lyric_rows, job.report = rows, lyrics, report
job.artifact_hashes = hashes
job.review_context_hash = store.context_hash(job)
job.summary = summarize_review(job, prepared, rows, lyrics)
job.status, job.stage, job.progress = 'REVIEW_READY', '배치 오류 수정 초안', 1.0
store.save_manifest(job)
store.validate_bundle(job, prepared=prepared)
files = store.publish(job, prepared)
job.status, job.stage = 'COMPLETED', '별도 배치 수정 초안 저장 완료'
store.save_manifest(job)
store.validate_bundle(job, completed=True, prepared=prepared)
written = read_project(files[0], uploaded=True)
verify_lyrics_only(prepared.document, written.data)
assert source_hashes == [file_hash(path) for path in paths]
assert old_hashes == [file_hash(path) for path in old_files]

alignment = prepared.review_context['alignment']
old_context_path = store.job_folder(previous['job_id']) / 'draft/review-context.json'
old_alignment = json.loads(old_context_path.read_text(encoding='utf-8'))['alignment']
actions = alignment['note_actions']
old_actions = old_alignment['note_actions']
changes = [dict(note=index + 1, onset_s=before[index]['start_s'],
                previous=old_actions[str(index)]['text'], corrected=action['text'],
                old_word=old_actions[str(index)]['word_index'], new_word=action['word_index'],
                old_action=old_actions[str(index)]['action'], new_action=action['action'])
           for index, action in actions.items()
           if action['text'] != old_actions[str(index)]['text'] or
              action['word_index'] != old_actions[str(index)]['word_index']]
compressed = lambda values: sum(len(value['syllable_ids']) > 1 for value in values)
result = dict(job_id=job.job_id, files=files, summary=job.summary,
              source_inputs_unchanged=True, previous_outputs_unchanged=True,
              acoustic_cache_reused=True, preparation_elapsed_s=elapsed,
              non_lyrics_fields_preserved=True, note_count=625,
              changed_lyrics_from_original=sum(a['lyrics'] != b['lyrics'] for a, b in zip(before, after)),
              changed_lyrics_or_word_ownership_from_previous=len(changes),
              previous_compressed_notes=compressed(old_actions.values()),
              corrected_compressed_notes=compressed(actions.values()),
              previous_actions=dict(Counter(action['action'] for action in old_actions.values())),
              corrected_actions=dict(Counter(action['action'] for action in actions.values())),
              unplaced=[dict(word_index=index, source=alignment['words'][index]['source'], reason=reason)
                        for index, reason in alignment['unplaced'].items()],
              parse='PASS', whole_project_non_lyrics_comparison='PASS',
              studio_open='NOT_RUN', listening='NOT_RUN', overall='NOT_VERIFIED')
with result_path.open('x', encoding='utf-8') as stream:
    json.dump(result, stream, ensure_ascii=False, indent=2)
with (evidence / 'placement-changes.json').open('x', encoding='utf-8') as stream:
    json.dump(changes, stream, ensure_ascii=False, indent=2)
print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
