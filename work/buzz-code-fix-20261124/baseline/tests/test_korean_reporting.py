"""Report actual Hangul unit observations without inventing CTC data or scores."""

from copy import deepcopy
import unittest

from svp_alignment.alignment.general_lyrics import parse_words
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.audio.model_catalog import HEAVY_MODEL, MULTILINGUAL_MODEL, QWEN_MODEL
from svp_alignment.general_pipeline import _finish
from svp_alignment.project import BLICK_PER_QUARTER as Q, SvpDocument
from svp_alignment.verification.general_reporting import (
    lyric_rows, markdown, note_rows, placement_evidence,
)
from svp_alignment.verification.multitrack_reporting import build_track_report


def document():
    notes = [dict(onset=round(start * 2 * Q), duration=round((end - start) * 2 * Q),
                  pitch=60 + index, detune=3, lyrics='la', uuid=f'n{index}')
             for index, (start, end) in enumerate(((0, .2), (.25, .45), (.6, .9)))]
    return SvpDocument(dict(version=153, time=dict(tempo=[dict(position=0, bpm=120)], meter=[]),
                            library=[], tracks=[dict(name='보컬', groups=[],
                            mainGroup=dict(uuid='lead', notes=notes),
                            mainRef=dict(groupID='lead', isInstrumental=False))]))


def fixture():
    source = document()
    notes = source.target_notes()
    words = parse_words('별빛 go')
    observed = [dict(source='별빛', word_index=0, start=.05, end=.45, p=None, chars=[],
                     status='AUTO', alignment_unit='word', score_unavailable=True,
                     observed_units=[dict(text='별', start=.05, end=.2),
                                     dict(text='빛', start=.25, end=.45)]),
                dict(source='go', word_index=1, start=.65, end=.85, p=None, chars=[],
                     status='AUTO', alignment_unit='word', score_unavailable=True,
                     observed_units=[dict(text='go', start=.65, end=.85)])]
    return source, notes, words, match_words_to_notes(words, observed, notes)


class KoreanReportingTests(unittest.TestCase):
    def test_single_track_finish_keeps_syllable_and_word_basis_separate(self):
        source, before, words, alignment = fixture()
        original = deepcopy(source.data)
        prepared = _finish(source, dict(input_hashes=[], model_id=QWEN_MODEL,
                                       operation='lyrics_only'), alignment,
                           dict(model_id=QWEN_MODEL))
        self.assertEqual(original, source.data)
        self.assertEqual(['MODEL_SYLLABLE_OBSERVATION'] * 2 + ['MODEL_WORD_WINDOW_ONLY'],
                         [row['start_basis'] for row in prepared.comparison_rows])
        self.assertEqual(['FRESH_QWEN_SYLLABLE_CANDIDATE'] * 2 + ['MODEL_WORD_WINDOW_ONLY'],
                         [row['timing_evidence'] for row in prepared.comparison_rows])
        self.assertTrue(all(row['onset_change_ms'] == 0 for row in prepared.comparison_rows))
        self.assertEqual('syllable', prepared.lyric_rows[0]['alignment_unit'])
        self.assertEqual('word', prepared.lyric_rows[1]['alignment_unit'])

    def test_qwen_and_heavy_lyric_csv_use_syllable_columns_without_ctc_scores(self):
        source, notes, words, alignment = fixture()
        for model_id in (QWEN_MODEL, HEAVY_MODEL):
            with self.subTest(model_id=model_id):
                rows = lyric_rows(words, alignment, notes, model_id=model_id)
                self.assertEqual('0.050 / 0.250', rows[0]['observed_syllable_starts_s'])
                self.assertEqual('0.200 / 0.450', rows[0]['observed_syllable_ends_s'])
                self.assertEqual('', rows[1]['observed_syllable_starts_s'])
                for row in rows:
                    self.assertFalse(row['score_available'])
                    for column in ('ctc_starts_s', 'ctc_end_s', 'ctc_p'):
                        self.assertEqual('', row[column])

    def test_multitrack_report_retains_same_evidence_and_global_identities(self):
        source, notes, words, alignment = fixture()
        bundle = dict(placement_policy='multi_track_flows_v1', lanes=[dict(
            global_note_indices=[0, 1, 2], source_word_indices=[4, 5],
            flow_id='sequence', lane_id='lead', alignment=alignment)])
        summary = dict(vocal_tracks=[dict(track_index=0, name='보컬')], word_count=2,
                       operation='lyrics_only', selection=dict(mode='sequence', track_indices=[0]))
        rows, lyrics, report = build_track_report(notes, notes, bundle, summary, dict(model_id=HEAVY_MODEL))
        self.assertEqual(['MODEL_SYLLABLE_OBSERVATION'] * 2 + ['MODEL_WORD_WINDOW_ONLY'],
                         [row['start_basis'] for row in rows])
        self.assertEqual([4, 4, 5], [row['source_word_index'] for row in rows])
        self.assertEqual([4, 5], [row['source_word_index'] for row in lyrics])
        self.assertIn('모델이 반환한 음절 시각', report)
        self.assertNotIn('CTC 문자 시각', report)

    def test_mixed_compressed_boundaries_do_not_claim_ctc_evidence(self):
        source, notes, words, alignment = fixture()
        alignment = deepcopy(alignment)
        alignment['syllables'][1].update(alignment_unit='word', boundary_basis='MODEL_WORD_WINDOW')
        alignment['assignments'] = {0: [0, 1]}
        evidence = placement_evidence(alignment, len(notes))
        self.assertEqual('MODEL_SYLLABLE_OBSERVATION', evidence[0]['start_basis'])
        self.assertEqual('MODEL_WORD_WINDOW_ONLY', evidence[0]['end_basis'])
        rows = note_rows(notes, notes, alignment, evidence)
        self.assertEqual('MIXED_MODEL_CANDIDATE', rows[0]['timing_evidence'])
        lyrics = lyric_rows(words, alignment, notes, model_id=QWEN_MODEL)
        self.assertEqual('mixed', lyrics[0]['alignment_unit'])
        self.assertEqual('0.050', lyrics[0]['observed_syllable_starts_s'])
        self.assertEqual('', lyrics[0]['ctc_starts_s'])

    def test_report_separates_model_syllable_candidates_from_verified_singing(self):
        source, notes, words, alignment = fixture()
        rows = note_rows(notes, notes, alignment, placement_evidence(alignment, len(notes)))
        for model_id in (QWEN_MODEL, HEAVY_MODEL):
            with self.subTest(model_id=model_id):
                lyrics = lyric_rows(words, alignment, notes, model_id=model_id)
                report = markdown(rows, lyrics, dict(operation='lyrics_only'), dict(model_id=model_id))
                self.assertIn('모델이 반환한 음절 시각', report)
                self.assertIn('음절 사이의 시각을 보간하지 않습니다', report)
                self.assertIn('신뢰도 점수는 제공되지 않습니다', report)
                self.assertIn('전체 가창 정렬 판정: `NOT_VERIFIED`', report)
                self.assertNotIn('CTC 문자 시각', report)

    def test_mms_ctc_syllable_report_retains_real_scores_and_backend(self):
        source, notes, words, alignment = fixture()
        for item in alignment['syllables'][:2]:
            item.update(observation_method='CTC', p=.93)
        evidence = placement_evidence(alignment, len(notes))
        rows = note_rows(notes, notes, alignment, evidence)
        self.assertEqual(['MODEL_CTC_SYLLABLE_OBSERVATION'] * 2,
                         [row['start_basis'] for row in rows[:2]])
        self.assertEqual(['FRESH_CTC_SYLLABLE_CANDIDATE'] * 2,
                         [row['timing_evidence'] for row in rows[:2]])
        lyrics = lyric_rows(words, alignment, notes, model_id=MULTILINGUAL_MODEL)
        self.assertEqual('CTC', lyrics[0]['observation_method'])
        self.assertTrue(lyrics[0]['score_available'])
        self.assertEqual('0.930 / 0.930', lyrics[0]['observed_syllable_p'])
        self.assertEqual('0.930 / 0.930', lyrics[0]['ctc_p'])
        self.assertEqual('0.050 / 0.250', lyrics[0]['ctc_starts_s'])
        report = markdown(rows, lyrics, dict(operation='lyrics_only'), dict(model_id=MULTILINGUAL_MODEL))
        self.assertIn('로마자 CTC 문자 관측을 원문 한글 음절에 정확히 대응', report)
        self.assertIn('실제 가창 정확도의 확률이 아닙니다', report)
        self.assertNotIn('Qwen에 한글 음절을 개별 단위로 입력', report)
        self.assertNotIn('신뢰도 점수는 제공되지 않습니다', report)


if __name__ == '__main__':
    unittest.main()
