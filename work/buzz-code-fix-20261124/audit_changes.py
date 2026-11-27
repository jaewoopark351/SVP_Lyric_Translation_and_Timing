"""Distinguish this code fix from the user's pre-existing working tree edits."""

from difflib import unified_diff
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FOLDER = Path(__file__).resolve().parent
baseline = json.loads((FOLDER/'baseline_manifest.json').read_text(encoding='utf-8-sig'))
allowed = {
    'README.md', 'svp_alignment/alignment/general_matching.py', 'svp_alignment/general_pipeline.py',
    'svp_alignment/multitrack_pipeline.py', 'svp_alignment/jobs/artifacts.py',
    'svp_alignment/jobs/manager.py', 'svp_alignment/jobs/review_summary.py',
    'svp_alignment/ui/callbacks.py', 'svp_alignment/ui/presentation.py',
    'svp_alignment/verification/general_reporting.py', 'svp_alignment/verification/job_result.py',
}
changed, unchanged, diffs = [], [], []
for item in baseline:
    relative = Path(item['Path'])
    name = relative.as_posix()
    current = ROOT/relative
    original = FOLDER/'baseline'/relative
    assert sha256(original.read_bytes()).hexdigest().upper() == item['Sha256'].upper(), name
    if sha256(current.read_bytes()).hexdigest().upper() == item['Sha256'].upper():
        unchanged.append(name)
        continue
    assert name in allowed, f'Unrelated baseline file changed: {name}'
    changed.append(name)
    diffs.extend(unified_diff(original.read_text(encoding='utf-8-sig').splitlines(True),
                              current.read_text(encoding='utf-8-sig').splitlines(True),
                              fromfile='baseline/'+name, tofile='current/'+name))
new_paths = [
    'svp_alignment/verification/observation_consistency.py',
    'svp_alignment/verification/observation_reporting.py',
    'tests/test_observed_syllable_placement.py', 'tests/test_observation_consistency.py',
    'tests/test_observation_export.py', 'tests/test_observation_ui.py',
    'tests/fixtures/buzz_syllable_placement.json', 'tests/fixtures/buzz_observation_consistency.json',
]
for name in new_paths:
    assert (ROOT/name).is_file() and not (FOLDER/'baseline'/name).exists(), name
(FOLDER/'code-fix.diff').write_text(''.join(diffs), encoding='utf-8')
result = dict(status='PASS', baseline_count=len(baseline), modified_existing=changed,
              unchanged_count=len(unchanged), new_code_tests_fixtures=new_paths,
              unrelated_existing_changes=0)
(FOLDER/'change-audit.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
print(json.dumps(result, indent=2))
