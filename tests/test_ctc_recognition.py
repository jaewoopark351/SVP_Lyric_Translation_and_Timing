"""English CTC evidence retains real frame times and validates vocal repetition."""

import unittest

import numpy as np

from svp_alignment.audio.acoustic_repeats import find_acoustic_repeats, vocal_spectrum
from svp_alignment.audio.ctc_recognition import greedy_words


class CtcRecognitionTests(unittest.TestCase):
    def test_blanks_separate_identical_letters_and_gap_is_not_word_duration(self):
        labels = ['-', '|', 'F', 'O', 'G']
        frames = [0, 2, 2, 3, 0, 3, 1, 1, 0, 4, 0]
        result = greedy_words(np.eye(len(labels))[frames], labels)
        self.assertEqual(['foo', 'g'], [word['text'] for word in result])
        self.assertAlmostEqual(.0325, result[0]['start_time'])
        self.assertAlmostEqual(.1325, result[0]['end_time'])
        self.assertAlmostEqual(.1925, result[1]['start_time'])
        self.assertEqual([], greedy_words(np.eye(2), ['-', 'a']))

    def test_whole_template_requires_two_independent_matches_including_ending(self):
        rng = np.random.default_rng(91)
        data = rng.normal(size=(12, 1200))
        template = rng.normal(size=(12, 175))
        for start in (25, 250, 630):
            data[:, start:start + 175] = template + .09 * rng.normal(size=template.shape)
        # A different sung ending invalidates this candidate despite the shared opening.
        data[:, 900:1025] = template[:, :125]
        known = [dict(start_s=start * .02, end_s=(start + 175) * .02)
                 for start in (25, 250)]
        result = find_acoustic_repeats(data, known)
        self.assertEqual([12.6], [row['start_s'] for row in result])
        self.assertGreaterEqual(len(result[0]['template_matches']), 2)
        self.assertEqual([], find_acoustic_repeats(data, known[:1]))
        self.assertEqual(0, vocal_spectrum(np.zeros(100)).size)
