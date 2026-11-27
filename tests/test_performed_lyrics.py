"""Keep repeated performances bound to original TXT tokens through review and export."""

from copy import deepcopy
import unittest
from unittest.mock import patch

from svp_alignment.alignment.performed_lyrics import REPEAT_POLICY, performed_words
from svp_alignment.alignment.source_lyrics import parse_words
from svp_alignment.audio.model_catalog import LARGE_ENGLISH_MODEL
from svp_alignment.audio.repeated_stanzas import _refine_intervals
from svp_alignment.jobs.manager import JobManager
from tests import test_general_jobs as general


def repeat_plan(start=1., end=3.):
    return dict(policy=REPEAT_POLICY, insertions=[dict(
        first_line=1, last_line=2, after_line=2, start_s=start, end_s=end,
        evidence='UNPROMPTED_WORDS')])


class PerformedLyricsTests(unittest.TestCase):
    def test_replay_preserves_source_positions_and_originals(self):
        original = parse_words("Fly high\nFly on\n\nAgain")
        untouched = deepcopy(original)
        expanded = performed_words(original, repeat_plan(), 4.)
        self.assertEqual([0, 1, 2, 3, 0, 1, 2, 3, 4], [w['txt_word_index'] for w in expanded])
        self.assertEqual(list(range(9)), [w['word_index'] for w in expanded])
        for word in expanded:
            source = original[word['txt_word_index']]
            self.assertEqual([source[k] for k in ('line', 'column', 'source')],
                             [word[k] for k in ('line', 'column', 'source')])
        self.assertEqual(original, untouched)
        with self.assertRaises(ValueError):
            performed_words(original, repeat_plan(5., 6.), 4.)

    def test_late_word_is_redecoded_only_inside_its_stanza(self):
        import numpy as np

        source = parse_words('a\nb')
        words = [dict(w, normalized=w['source']) for w in performed_words(source, repeat_plan(), 4.)]
        spans = [dict(w, start=start, end=start + .04) for w, start in zip(words, (.1, .4, 2., 3.9))]
        spans[1]['end'] = 1.5  # First occurrence ends in a sustained vowel after the lexical match.
        # The final 'b' has a competing peak beyond the observed second performance.
        labels = ('-', '|', 'A', 'B')
        probabilities = np.full((200, 4), -9., dtype=np.float32)
        probabilities[:, 0] = -.01
        for frame, label in ((100, 2), (105, 1), (115, 3), (195, 3)):
            probabilities[frame, label] = 0.
            probabilities[frame, 0] = -9.
        occurrences = [dict(first_line=1, last_line=2, start_s=s, end_s=e)
                       for s, e in ((.1, .45), (2., 2.4))]
        changes = _refine_intervals(dict(words=source, model_id=LARGE_ENGLISH_MODEL),
                                    probabilities, labels, words, spans, occurrences, 4.)
        self.assertEqual([(c['first_word'], c['word_stop']) for c in changes], [(2, 4)])
        self.assertAlmostEqual(spans[-1]['start'], 2.3125)
        self.assertEqual(spans[0]['start'], .1)
        self.assertEqual(spans[1]['end'], 1.5)


class PerformedJobTests(unittest.TestCase):
    setUp = general.GeneralJobTests.setUp
    tearDown = general.GeneralJobTests.tearDown

    def test_repeat_occurrences_survive_draft_restore_edit_and_export(self):
        self.paths[1].write_text('cat\ndog', encoding='utf-8')
        self.expected_input_bytes[1] = self.paths[1].read_bytes()
        plan = repeat_plan()

        def acoustic(wav, words, workspace, **options):
            spans, meta = general.deterministic_alignment(wav, words, workspace)
            expanded = performed_words(words, plan, 4.)
            observations = [dict(spans[i % 2], **w) for i, w in enumerate(expanded)]
            for item in observations[:2]:
                item.update(start=None, end=None, chars=[], reason='unobserved')
            return observations, dict(meta, stanza_repeats=plan)

        for selection in (None, dict(mode='sequence', track_indices=[0])):
            with self.subTest(selection=selection):
                ready = self.manager.inspect(*self.paths, selection=selection)
                job_id = ready['job_id']
                with patch('svp_alignment.audio.alignment.align_words', side_effect=acoustic):
                    result = self.manager.run(job_id)
                self.assertEqual(result['status'], 'REVIEW_READY', result.get('error'))
                self.assertEqual([0, 1, 0, 1], [r['source_word_index'] for r in result['lyric_rows']])
                restored = JobManager(root=self.workspace)
                restored.recover(job_id)
                edited = restored.correct_lyrics(job_id, 1, 'CONFIRM', confirmed=True, expected_revision=0)
                self.assertEqual(edited['status'], 'REVIEW_READY', edited.get('error'))
                self.assertEqual(edited['draft_revision'], 1)
                final = restored.export(job_id)
                self.assertEqual(final['status'], 'COMPLETED', final.get('error'))
