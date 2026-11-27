"""Direct publication must retain verified reviewed-TXT source lineage."""

from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from tests import test_lyrics_preparation as preparation_tests
from tests.test_general_jobs import deterministic_alignment


class ReviewedLyricsPublicationTests(unittest.TestCase):
    setUp = preparation_tests.LyricsPreparationTests.setUp
    tearDown = preparation_tests.LyricsPreparationTests.tearDown
    prepared = preparation_tests.LyricsPreparationTests.prepared
    accepted = preparation_tests.LyricsPreparationTests.accepted

    def review_job(self, reviewed=True):
        if reviewed:
            self.accepted()
        effective = self.store.resolve('browser', self.paths)
        ready = self.manager.inspect(*effective)
        self.assertEqual('READY', ready['status'], ready.get('error'))
        with patch('svp_alignment.audio.alignment.align_words', side_effect=deterministic_alignment):
            result = self.manager.run(ready['job_id'])
        self.assertEqual('REVIEW_READY', result['status'], result.get('error'))
        return self.manager._job(result['job_id'])

    def assert_not_published(self, job):
        self.assertFalse(self.manager.store.result_folder(job.job_id).exists())
        self.assertFalse((self.manager.store.output / ('.publish-' + job.job_id)).exists())

    def test_verified_reviewed_source_can_be_published_directly(self):
        job = self.review_job()
        paths = self.manager.store.publish(job, job.prepared)
        self.assertEqual(4, len(paths))
        self.assertTrue(all(Path(path).is_file() for path in paths))
        self.assertIn('사용자 검토로 확정한 가사 입력', Path(paths[3]).read_text(encoding='utf-8'))

    def test_original_txt_change_cannot_bypass_direct_publication(self):
        job = self.review_job()
        self.paths[1].write_text('changed original TXT', encoding='utf-8')
        try:
            with self.assertRaisesRegex(ValueError, '출처'):
                self.manager.store.publish(job, job.prepared)
            self.assert_not_published(job)
        finally:
            self.paths[1].write_bytes(self.original[1])

    def test_review_sidecar_and_preparation_tampering_block_direct_publication(self):
        job = self.review_job()
        review = job.input_summary['lyrics_review']
        for value in (review['manifest_path'], review['preparation_evidence']['path']):
            path = Path(value)
            original = path.read_bytes()
            with self.subTest(path=path.name):
                try:
                    path.write_text('{}', encoding='utf-8')
                    with self.assertRaisesRegex(ValueError, '출처'):
                        self.manager.store.publish(job, job.prepared)
                    self.assert_not_published(job)
                finally:
                    path.write_bytes(original)

    def test_valid_sidecar_metadata_change_must_match_inspected_lineage(self):
        job = self.review_job()
        path = Path(job.input_summary['lyrics_review']['manifest_path'])
        original = path.read_bytes()
        changed = json.loads(original)
        changed['candidate_edited'] = not changed['candidate_edited']
        try:
            path.write_text(json.dumps(changed, ensure_ascii=False), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, '출처'):
                self.manager.store.publish(job, job.prepared)
            self.assert_not_published(job)
        finally:
            path.write_bytes(original)

    def test_missing_or_forged_summary_cannot_hide_reviewed_source(self):
        job = self.review_job()
        original = deepcopy(job.input_summary['lyrics_review'])
        forged = {**original, 'original_word_count': 999}
        for changed in (None, forged):
            with self.subTest(missing=changed is None):
                try:
                    if changed is None:
                        job.input_summary.pop('lyrics_review')
                    else:
                        job.input_summary['lyrics_review'] = changed
                    with self.assertRaisesRegex(ValueError, '출처'):
                        self.manager.store.publish(job, job.prepared)
                    self.assert_not_published(job)
                finally:
                    job.input_summary['lyrics_review'] = deepcopy(original)

    def test_lineage_evidence_hashes_are_required_at_direct_publication(self):
        job = self.review_job()
        evidence = job.input_summary['evidence_hashes']
        for key in ('lyrics_review', 'lyrics_preparation'):
            original = evidence[key]
            for changed in (None, '0' * 64):
                with self.subTest(key=key, missing=changed is None):
                    try:
                        if changed is None:
                            evidence.pop(key)
                        else:
                            evidence[key] = changed
                        with self.assertRaisesRegex(ValueError, '출처'):
                            self.manager.store.publish(job, job.prepared)
                        self.assert_not_published(job)
                    finally:
                        evidence[key] = original

    def test_ordinary_txt_keeps_its_existing_publication_contract(self):
        job = self.review_job(reviewed=False)
        self.assertNotIn('lyrics_review', job.input_summary)
        paths = self.manager.store.publish(job, job.prepared)
        self.assertEqual(4, len(paths))
        self.assertNotIn('사용자 검토로 확정한 가사 입력', Path(paths[3]).read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
