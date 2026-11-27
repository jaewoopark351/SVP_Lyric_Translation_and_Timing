"""Exercise production jobs on untouched Buzz inputs with fresh local inference."""

import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from svp_alignment.jobs.manager import JobManager
from svp_alignment.verification.preservation import file_hash


def main():
    destination = Path(__file__).resolve().parent
    report_path = destination / 'real-input-validation.json'
    if report_path.exists():
        raise FileExistsError(report_path)
    manifest = json.loads((ROOT / 'work/buzz-hwalju-20261124/input-manifest.json').read_text(encoding='utf-8'))
    paths = [Path(value).resolve(strict=True) for value in manifest['paths']]
    corrected = (ROOT / 'outputs/buzz-hwalju-20261124/활주_음원기준_전곡가사.txt').resolve(strict=True)
    fixed = (ROOT / 'outputs/buzz-hwalju-20261124/버즈(Buzz) - 활주 (Opening) 나루토 여자 커버_FIXED.svp').resolve(strict=True)
    original_hashes = [file_hash(path) for path in paths]
    fixed_hash = file_hash(fixed)
    assert original_hashes == manifest['sha256']
    report = dict(source_paths=[str(path) for path in paths], source_hashes=original_hashes,
                  existing_fixed_hash=fixed_hash, cases=[])
    for label, text in [('original_incomplete_txt', paths[1]), ('reconstructed_complete_txt', corrected)]:
        started = time.monotonic()
        manager = JobManager(ROOT)
        inspected = manager.inspect(paths[0], text, paths[2], model_choice='auto')
        assert inspected['status'] == 'READY', inspected
        job_id = inspected['job_id']
        print(label, job_id, flush=True)
        review = manager.run(job_id, progress=lambda message, fraction: print(round(fraction, 3), message, flush=True))
        assert review['status'] == 'REVIEW_READY', review.get('error')
        restarted = JobManager(ROOT)
        restored = restarted.recover(job_id)
        assert restored['status'] == 'REVIEW_READY', restored.get('error')
        assert restored['summary']['export_blocked'] == review['summary']['export_blocked']
        exported = restarted.export(job_id)
        case = dict(label=label, job_id=job_id, seconds=round(time.monotonic()-started, 3),
                    txt_path=str(text), txt_hash=file_hash(text), status=exported['status'],
                    stage=exported['stage'], error=exported.get('error', ''),
                    assessment=exported['summary']['observation_consistency'],
                    placement_complete=exported['summary']['placement_complete'],
                    unresolved_notes=exported['summary']['unresolved_notes'],
                    unplaced_words=exported['summary']['unplaced_words'],
                    files=exported['files'],
                    cache_reused=review['summary']['provenance'].get('cache_reused'),
                    request_signature=review['summary']['provenance'].get('request_signature'))
        report['cases'].append(case)
        report['sources_unchanged'] = [file_hash(path) for path in paths] == original_hashes
        report['existing_fixed_unchanged'] = file_hash(fixed) == fixed_hash
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps(case, ensure_ascii=False, indent=2), flush=True)
        if label == 'original_incomplete_txt':
            assert exported['status'] == 'REVIEW_READY' and not exported['files']
            assert case['assessment']['status'] == 'BLOCKING'
            assert not manager.store.result_folder(job_id).exists()
        else:
            # Complete text does not guarantee correct forced observations.
            # A conflicting result must never be published.
            if case['assessment']['status'] == 'BLOCKING':
                assert exported['status'] == 'REVIEW_READY' and not exported['files']
                assert not manager.store.result_folder(job_id).exists()
            else:
                assert exported['status'] == 'COMPLETED', exported.get('error')
                assert case['assessment']['status'] == 'PASS'
    assert report['sources_unchanged'] and report['existing_fixed_unchanged']


if __name__ == '__main__':
    main()
