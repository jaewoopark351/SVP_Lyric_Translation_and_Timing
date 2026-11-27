"""Prepare a fresh production job for visible GUI recovery and publication."""

import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from svp_alignment.jobs.manager import JobManager
from svp_alignment.verification.preservation import file_hash


def main():
    folder = Path(__file__).resolve().parent
    report_path = folder/'gui-production-job.json'
    if report_path.exists():
        raise FileExistsError(report_path)
    original = json.loads((ROOT/'work/buzz-hwalju-20261124/input-manifest.json').read_text(encoding='utf-8'))
    paths = [Path(value).resolve(strict=True) for value in original['paths']]
    assert [file_hash(path) for path in paths] == original['sha256']
    txt = (ROOT/'outputs/buzz-hwalju-20261124/활주_음원기준_전곡가사.txt').resolve(strict=True)
    existing_fixed = (ROOT/'outputs/buzz-hwalju-20261124/버즈(Buzz) - 활주 (Opening) 나루토 여자 커버_FIXED.svp').resolve(strict=True)
    fixed_hash = file_hash(existing_fixed)
    manager = JobManager(ROOT)
    ready = manager.inspect(paths[0], txt, paths[2], model_choice='auto')
    assert ready['status'] == 'READY', ready.get('error')
    job_id = ready['job_id']
    print('PREPARING', job_id, flush=True)
    started = time.monotonic()
    fractions = []
    def progress(label, fraction):
        assert not fractions or fraction >= fractions[-1], (fraction, fractions[-1])
        fractions.append(fraction)
        print(round(fraction, 4), label, flush=True)
    review = manager.run(job_id, progress=progress)
    evidence = dict(job_id=job_id, status=review['status'], seconds=time.monotonic()-started,
                    stage=review['stage'], error=review.get('error'), summary=review['summary'],
                    input_summary=review['input_summary'], original_hashes=original['sha256'],
                    originals_unchanged=[file_hash(path) for path in paths] == original['sha256'],
                    existing_corrected_svp_unchanged=file_hash(existing_fixed) == fixed_hash,
                    progress_monotonic=fractions == sorted(fractions), public_files=review['files'],
                    publication='NOT_RUN: publication will be exercised in the visible GUI')
    report_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')
    assert review['status'] == 'REVIEW_READY', review.get('error')
    assert not review['summary']['export_blocked'], review['summary']['observation_consistency']
    assert review['summary']['unplaced_words'] == 0, review['summary']
    assert evidence['originals_unchanged'] and evidence['existing_corrected_svp_unchanged']
    assert not review['files'] and not manager.store.result_folder(job_id).exists()
    print('REVIEW_READY', job_id, 'unresolved notes:', review['summary']['unresolved_notes'], flush=True)
    print('summary:', json.dumps(review['summary'], ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    main()
