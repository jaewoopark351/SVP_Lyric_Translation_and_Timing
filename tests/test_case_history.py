"""Portable case evidence keeps input versions and verification scopes separate."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import unittest

from svp_alignment.alignment.general_lyrics import parse_words
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.alignment.multitrack import match_tracks
from svp_alignment.alignment.track_selection import normalize_selection
from svp_alignment.verification.general_lyrics import verify_placement
from svp_alignment.verification.observation_consistency import assessment
from svp_alignment.verification.placement_quality import summarize_quality
from tests.test_multitrack_alignment import document_for, observed


FIXTURES = Path(__file__).with_name('fixtures')
HISTORY = FIXTURES / 'case_history'


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def pointer(value, selector):
    for part in selector.strip('/').split('/') if selector != '/' else []:
        value = value[int(part)] if isinstance(value, list) else value[part]
    return value


def quality_inputs(run):
    """Expand lossless quality-column groups without inventing note mappings."""
    rows = [deepcopy(group['row']) for group in run['quality_row_groups']
            for _ in range(group['count'])]
    counts = run['word_report_counts']
    # The quality policy consumes presence only; these booleans are report counts,
    # not replacement note IDs or source ownership evidence.
    words = [dict(note_numbers=True)] * counts['with_owned_notes']
    words += [dict(note_numbers=False)] * (counts['total'] - len(words))
    return rows, words


def checked(words, score, observations):
    before = deepcopy((words, score, observations))
    alignment = match_words_to_notes(words, observations, score)
    output = [dict(note, lyrics=alignment['lyric_fields'].get(index, note['lyrics']))
              for index, note in enumerate(score)]
    result = verify_placement(words, alignment, output)
    if before != (words, score, observations):
        raise AssertionError('Matching changed source text, notes or observations')
    return alignment, output, result


class CaseHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = read_json(HISTORY / 'registry.json')
        cls.cases = {case['id']: case for case in cls.registry['cases']}
        cls.runs = read_json(HISTORY / 'buzz_saved_runs.json')['runs']
        cls.versions = read_json(HISTORY / 'buzz_manual_versions.json')['versions']

    def test_registry_resolves_only_portable_hash_bound_evidence(self):
        self.assertEqual(1, self.registry['schema'])
        self.assertEqual(len(self.cases), len(self.registry['cases']))
        self.assertEqual({'buzz-hwalju', 'run-boy-run', 'bts-dna'},
                         {case['song_id'] for case in self.cases.values()})
        for case in self.cases.values():
            with self.subTest(case=case['id']):
                reference = case['portable_evidence']
                path = (HISTORY / reference['path']).resolve()
                self.assertTrue(path.is_relative_to(FIXTURES.resolve()))
                self.assertEqual('.json', path.suffix)
                self.assertEqual(reference['sha256'], hashlib.sha256(path.read_bytes()).hexdigest())
                self.assertTrue(pointer(read_json(path), reference['selector']))
                self.assertEqual(3, len(case['source_hashes']))
                for digest in case['source_hashes']:
                    self.assertRegex(digest, r'^[0-9a-f]{64}$')
                self.assertEqual('NOT_VERIFIED', case['expected']['overall'])

    def test_complemented_input_cannot_replace_original_input_failure(self):
        original, completed = self.cases['buzz-original-109'], self.cases['buzz-complemented-188']
        self.assertEqual(original['id'], completed['relations']['complements'])
        self.assertEqual(original['source_hashes'][::2], completed['source_hashes'][::2])
        self.assertNotEqual(original['source_hashes'][1], completed['source_hashes'][1])
        self.assertEqual((109, 188),
                         (original['expected']['word_count'], completed['expected']['word_count']))
        self.assertEqual(('BLOCKING', 'PASS'),
                         (original['expected']['observation'], completed['expected']['observation']))
        for case, key in ((original, 'original_109'), (completed, 'complemented_188')):
            run = self.runs[key]
            self.assertEqual(case['source_hashes'], run['input_hashes'])
            self.assertEqual(case['expected']['historical_status'], run['historical_status'])
            self.assertEqual(case['expected']['word_count'], run['summary']['word_count'])
            self.assertEqual(case['expected']['observation'],
                             run['summary']['observation_consistency']['status'])
            self.assertEqual('MMS_FA', run['provenance']['model_id'])
            self.assertIs(False, run['provenance']['cache_reused'])
        self.assertEqual(9, self.runs['original_109']['summary']['unplaced_words'])
        self.assertEqual(2, self.runs['complemented_188']['score_recovery']['accepted_count'])

    def test_manual_artifact_versions_do_not_inherit_initial_validation(self):
        initial, edited = self.versions['initial_generated'], self.versions['user_edited']
        self.assertNotEqual(initial['artifact_sha256'], edited['artifact_sha256'])
        self.assertEqual(initial['artifact_sha256'], edited['parent_artifact_sha256'])
        self.assertEqual('USER_REPORTED', initial['user_report'])
        self.assertEqual(('PASS', 'NOT_RUN'),
                         (initial['validation']['studio'], edited['validation']['studio']))
        self.assertEqual(('PASS', 'NOT_VERIFIED'),
                         (initial['validation']['preservation'], edited['validation']['preservation']))
        for value in (initial, edited):
            self.assertEqual('NOT_RUN', value['validation']['listening'])
            self.assertEqual('NOT_RUN', value['validation']['synthesis'])
            self.assertEqual('NOT_VERIFIED', value['validation']['overall'])
        self.assertNotIn('user_report', edited)

    def test_actual_publication_and_download_do_not_certify_singing(self):
        run = self.runs['complemented_188']
        download = run['download']
        self.assertEqual(run['job_id'], download['job_id'])
        self.assertEqual('COMPLETED', run['historical_status'])
        self.assertEqual('PASS', download['status'])
        self.assertEqual(4, len(download['live_http_downloads']))
        self.assertEqual(set(run['artifact_hashes']),
                         {row['filename'] for row in download['live_http_downloads']})
        for row in download['live_http_downloads']:
            self.assertEqual(200, row['status'])
            self.assertGreater(row['bytes'], 0)
            self.assertEqual(run['artifact_hashes'][row['filename']], row['sha256'])
        for key in ('listening', 'studio', 'synthesis'):
            self.assertEqual('NOT_RUN', run['summary'][key])
        self.assertEqual('NOT_VERIFIED', run['summary']['overall'])

    def test_all_assigned_saved_run_still_has_unknown_review_and_unverified_audio(self):
        run = self.runs['complemented_188']
        before = deepcopy(run)
        rows, lyrics = quality_inputs(run)
        quality = summarize_quality(rows, lyrics, run['summary']['observation_consistency'])
        self.assertEqual(run['summary']['note_count'], len(rows))
        self.assertEqual(run['summary']['word_count'], len(lyrics))
        self.assertEqual((True, 0, 477, True),
                         tuple(quality[key] for key in ('quality_known', 'unresolved_notes',
                                                       'review_required_notes', 'placement_complete')))
        self.assertEqual(477, run['summary']['unknown_notes'])
        self.assertEqual({'UNKNOWN': 188}, run['word_report_counts']['status_counts'])
        self.assertEqual('NOT_VERIFIED', run['summary']['overall'])
        self.assertEqual(before, run)

    def test_historical_long_rest_block_is_preserved_beside_current_review_draft_policy(self):
        run = self.runs['original_109']
        excerpt = run['rest_excerpt']
        before = deepcopy(run)
        result = assessment(excerpt['alignment'], excerpt['notes'])
        self.assertEqual('BLOCKING', result['status'])
        issue, = result['blocking_issues']
        self.assertEqual('WORD_HEADS_IN_SCORE_REST', issue['code'])
        self.assertEqual(excerpt['expected_word_indices'], issue['word_indices'])
        self.assertGreater(issue['score_rest_duration_s'], 32.)
        self.assertTrue(run['summary']['export_blocked'])  # Historical fact, not the new policy.
        rows, lyrics = quality_inputs(run)
        current = summarize_quality(rows, lyrics, result)
        self.assertTrue(current['export_warning'])
        self.assertFalse(current['export_blocked'])
        self.assertFalse(current['placement_complete'])
        self.assertEqual(100, current['unresolved_notes'])
        self.assertEqual(before, run)

    def test_all_assigned_cannot_hide_a_contradictory_observation(self):
        rows, lyrics = quality_inputs(self.runs['complemented_188'])
        excerpt = self.runs['original_109']['rest_excerpt']
        contradiction = assessment(excerpt['alignment'], excerpt['notes'])
        quality = summarize_quality(rows, lyrics, contradiction)
        self.assertEqual((0, 477), (quality['unresolved_notes'], quality['review_required_notes']))
        self.assertFalse(quality['placement_complete'])
        self.assertTrue(quality['export_warning'])
        self.assertFalse(quality['export_blocked'])

    def test_complete_source_tokens_can_still_have_wrong_audio_observations(self):
        words = parse_words('가 나')
        score = [dict(start_s=0., end_s=.4, lyrics='la'),
                 dict(start_s=10., end_s=10.4, lyrics='la')]
        observations = [dict(word, start=time, end=time + .2, chars=[], p=None,
                             status='AUTO', observed_units=[
                                 dict(text=word['source'], start=time, end=time + .2)])
                        for word, time in zip(words, (4., 5.))]
        alignment, _, verified = checked(words, score, observations)
        self.assertEqual(len(words), len(observations))
        self.assertEqual([word['source'] for word in words],
                         [span['source'] for span in observations])
        self.assertEqual('PASS', verified['source_accounting'])
        self.assertEqual({0, 1}, set(alignment['unplaced']))
        result = assessment(alignment, score)
        self.assertEqual('BLOCKING', result['status'])
        self.assertEqual([0, 1], result['blocking_issues'][0]['word_indices'])

    def test_repeated_words_keep_source_occurrence_order_and_ownership(self):
        words = parse_words('Go Now\nGo End')
        document = document_for(((0., .4), (1., 1.4), (10., 10.4), (11., 11.4)))
        score = document.target_notes()
        spans = observed(words, (0., .4), (1., 1.4), (10., 10.4), (11., 11.4))
        alignment, output, verified = checked(words, score, spans)
        self.assertEqual(['Go', 'Now', 'Go', 'End'], [note['lyrics'] for note in output])
        self.assertEqual([(1, 1), (1, 4), (2, 1), (2, 4)],
                         [(word['line'], word['column']) for word in words])
        self.assertEqual({0: [0], 1: [1], 2: [2], 3: [3]}, alignment['word_spans'])
        self.assertEqual('PASS', verified['source_accounting'])
        bad = deepcopy(alignment)
        bad['note_actions'][2]['owner_note'] = 0
        with self.assertRaises(ValueError):
            verify_placement(words, bad, output)

    def test_parallel_harmony_gap_is_supported_only_by_its_own_flow(self):
        document = document_for(((0., .3), (4., 4.3), (5., 5.3), (10., 10.3)),
                                ((0., .3), (10., 10.3)))
        words = parse_words('Go Now Go End')
        selection = normalize_selection(document, words,
                                        dict(track_indices=[0, 1], mode='parallel'))
        score = document.target_notes(track_indices=[0, 1])
        bundle = match_tracks(words, observed(words, (0., .3), (4., 4.3),
                                             (5., 5.3), (10., 10.3)), score, selection)
        before = deepcopy((bundle, score))
        self.assertEqual('PASS', assessment(bundle, score)['status'])
        isolated = deepcopy(bundle)
        isolated['lanes'][1]['flow_id'] = 'independent-flow'
        result = assessment(isolated, score)
        self.assertEqual('BLOCKING', result['status'])
        self.assertEqual(['WORD_HEADS_IN_SCORE_REST'],
                         [issue['code'] for issue in result['blocking_issues']])
        self.assertEqual(before, (bundle, score))

    def test_registered_english_and_korean_raw_cases_replay_without_external_files(self):
        english = read_json(FIXTURES / 'lyrics_placement_run_boy_run.json')
        korean = read_json(FIXTURES / 'korean_word_boundary_dna.json')
        examples = [(item['name'], item) for item in english['cases']]
        examples += [('dna_boundary', korean), ('dna_rest', korean['rest_case'])]
        for name, case in examples:
            with self.subTest(case=name):
                alignment, _, verified = checked(case['words'], case['notes'], case['aligned_words'])
                self.assertEqual('PASS', verified['source_accounting'])
                self.assertEqual('PASS', verified['symbol_chains'])
                self.assertEqual('PASS', assessment(alignment, case['notes'])['status'])
        self.assertIn('focused', self.cases['run-boy-run-focused']['input_revision'])
        self.assertIn('focused', self.cases['dna-focused']['input_revision'])


if __name__ == '__main__':
    unittest.main()
