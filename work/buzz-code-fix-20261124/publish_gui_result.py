"""Publish the validated complete-lyrics result without modifying inputs."""

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from svp_alignment.jobs.manager import JobManager
from svp_alignment.verification.preservation import file_hash


def main():
    report_path = Path(__file__).with_name('download-publication.json')
    if report_path.exists():
        raise FileExistsError(report_path)
    prepared = json.loads(Path(__file__).with_name('gui-production-job.json').read_text(encoding='utf-8'))
    original = json.loads((ROOT/'work/buzz-hwalju-20261124/input-manifest.json').read_text(encoding='utf-8'))
    paths = [Path(value).resolve(strict=True) for value in original['paths']]
    assert [file_hash(path) for path in paths] == original['sha256']
    manager = JobManager(ROOT)
    job_id = prepared['job_id']
    before = manager.recover(job_id)
    assert before['status'] == 'REVIEW_READY', before
    assert not before['summary']['export_blocked']
    after = manager.export(job_id)
    assert after['status'] == 'COMPLETED', after
    assert len(after['files']) == 4, after['files']
    files = [Path(value).resolve(strict=True) for value in after['files']]
    result_folder = manager.store.result_folder(job_id).resolve(strict=True)
    assert result_folder.is_relative_to((ROOT/'outputs').resolve())
    assert all(path.is_relative_to(result_folder) for path in files)
    restored = JobManager(ROOT).recover(job_id)
    assert restored['status'] == 'COMPLETED' and restored['files'] == after['files']
    evidence = dict(job_id=job_id, status=after['status'], result_folder=str(result_folder),
                    files=[dict(path=str(path), bytes=path.stat().st_size, sha256=file_hash(path)) for path in files],
                    summary=after['summary'], completed_recovery='PASS',
                    originals_unchanged=[file_hash(path) for path in paths] == original['sha256'])
    assert evidence['originals_unchanged']
    report_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key: evidence[key] for key in ('job_id', 'status', 'result_folder', 'files', 'originals_unchanged')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
