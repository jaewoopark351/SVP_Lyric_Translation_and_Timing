"""Recheck already-created fresh inference jobs without repeating inference."""

import json
from pathlib import Path
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from svp_alignment.jobs.manager import JobManager
from svp_alignment.verification.preservation import file_hash


folder = Path(__file__).resolve().parent
record = json.loads((folder/'real-input-validation.json').read_text(encoding='utf-8'))
results = []
with patch('svp_alignment.audio.alignment.align_words', side_effect=AssertionError('Unexpected repeated inference')):
    for case in record['cases']:
        assert case['cache_reused'] is False
        manager = JobManager(ROOT)
        recovered = manager.recover(case['job_id'])
        assert recovered['status'] == 'REVIEW_READY', recovered.get('error')
        result = manager.export(case['job_id'])
        assert result['status'] == 'REVIEW_READY', result.get('error')
        assert result['summary']['export_blocked']
        assert not result['files'] and not manager.store.result_folder(case['job_id']).exists()
        assessment = result['summary']['observation_consistency']
        assert assessment['status'] == 'BLOCKING'
        assert assessment['diagnostics']['unconfirmed_outside_note_count'] == 0
        assert assessment['blocking_issues'][0]['code'] == 'WORD_HEADS_IN_SCORE_REST'
        results.append(dict(label=case['label'], job_id=case['job_id'], check='PASS',
                            status=result['status'], assessment=assessment,
                            source_of_observations='Fresh local MMS inference; replay only for recovery checks'))
assert [file_hash(path) for path in record['source_paths']] == record['source_hashes']
fixed = ROOT/'outputs/buzz-hwalju-20261124/버즈(Buzz) - 활주 (Opening) 나루토 여자 커버_FIXED.svp'
assert file_hash(fixed) == record['existing_fixed_hash']
destination = folder/'real-input-final-check.json'
with destination.open('x', encoding='utf-8') as stream:
    json.dump(dict(check='PASS', repeated_inference=False, originals_unchanged=True,
                   existing_fixed_unchanged=True, cases=results), stream, ensure_ascii=False, indent=2)
print('PASS: Both fresh inference conflicts remain held after recovery/export; originals and corrected SVP unchanged.')
