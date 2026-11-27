from pathlib import Path
from uuid import uuid4
import collections
import json
import sys

from svp_alignment.general_pipeline import prepare_song
from svp_alignment.jobs.artifacts import ArtifactStore
from svp_alignment.jobs.review_summary import summarize_review
from svp_alignment.jobs.state import JobState
from svp_alignment.jobs.song_inputs import inspect_song
from svp_alignment.project import read_project
from svp_alignment.verification.lyrics_only import verify_lyrics_only
from svp_alignment.verification.preservation import file_hash

root = Path.cwd().resolve()
kind = sys.argv[1]
assert kind == 'mms', 'The unsupported heavy partial result must not be exported'
workspace = (root / 'work' / f'korean-validation-dna-{kind}-20261119').resolve()
original_summary = json.loads((workspace / 'input-summary.json').read_text(encoding='utf-8'))
paths = tuple(Path(value) for value in original_summary['paths'])
summary = inspect_song(*paths, language='auto', model_choice='auto')
assert summary['model_id'] == 'MMS_FA', 'Verify the agreed exact auto Korean default'
assert summary['input_hashes'] == original_summary['input_hashes']
(workspace / 'final-input-summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
prepared = prepare_song(paths, summary, workspace,
    progress=lambda label, fraction: print(json.dumps(
        {'label': label, 'fraction': fraction}, ensure_ascii=False), flush=True))
assert prepared.provenance['model_id'] == 'MMS_FA'
verify_lyrics_only(prepared.document, prepared.updated)
before = prepared.document.target_notes()
after = prepared.document.target_notes(project=prepared.updated)
assert len(before) == len(after) == 625
assert all(all(old['note'].get(key) == new['note'].get(key)
               for key in set(old['note']) | set(new['note']) if key != 'lyrics')
           for old, new in zip(before, after))

store = ArtifactStore(root)
job = JobState(str(uuid4()), input_summary=summary)
print(json.dumps({'job_folder': str(store.job_folder(job.job_id)),
                  'output_folder': str(store.result_folder(job.job_id)),
                  'new_paths_required': True}, ensure_ascii=False), flush=True)
assert not store.job_folder(job.job_id).exists()
assert not store.result_folder(job.job_id).exists()
store.create(job.job_id)
rows, lyrics, report, hashes = store.write_draft(job, prepared)
job.prepared = prepared
job.comparison_rows, job.lyric_rows, job.report = rows, lyrics, report
job.artifact_hashes = hashes
job.review_context_hash = store.context_hash(job)
job.summary = summarize_review(job, prepared, rows, lyrics)
job.status, job.stage, job.progress = 'REVIEW_READY', '한국어 실제 입력 검증 초안', 1.0
store.save_manifest(job)
store.validate_bundle(job, prepared=prepared)
files = store.publish(job, prepared)
job.status = 'COMPLETED'
job.stage = '부분 초안 저장 완료' if not job.summary['placement_complete'] else '새 결과 폴더 저장 완료'
store.save_manifest(job)
store.validate_bundle(job, completed=True, prepared=prepared)
written = read_project(files[0], uploaded=True)
verify_lyrics_only(prepared.document, written.data)
preserved = summary['input_hashes'] == [file_hash(value) for value in paths]
assert preserved
alignment = prepared.review_context['alignment']
result = {'job_id': job.job_id, 'files': files, 'summary': job.summary,
          'source_inputs_unchanged': preserved,
          'note_count_before': len(before), 'note_count_after': len(after),
          'changed_lyrics': sum(a.get('lyrics') != b.get('lyrics') for a, b in zip(before, after)),
          'non_lyrics_fields_preserved': True,
          'action_counts': dict(collections.Counter(action['action'] for action in alignment['note_actions'].values())),
          'placed_words': len(alignment['words']) - len(alignment['unplaced']),
          'unplaced_words': len(alignment['unplaced']),
          'parse': 'PASS', 'studio_open': 'NOT_RUN',
          'studio_reason': 'No Synthesizer V UI opening was performed by this diagnostic agent',
          'overall': 'NOT_VERIFIED'}
(workspace / 'export-result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
