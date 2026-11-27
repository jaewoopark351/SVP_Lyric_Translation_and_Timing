"""Read word observations from an English CTC lattice without supplying lyrics."""

from itertools import groupby

from .waveform import FRAME_CENTER, FRAME_SAMPLES, MODEL_RATE, RECEPTIVE_SAMPLES


def greedy_words(posterior, labels):
    """Collapse repeats before removing blank frames, retaining real token times."""
    if '|' not in labels or labels[0] != '-':
        return []
    observed = []
    letters = []
    start = end = 0
    last_sample = (len(posterior) - 1) * FRAME_SAMPLES + RECEPTIVE_SAMPLES - 1
    frames = enumerate(posterior.argmax(axis=1))
    for index, group in groupby(frames, key=lambda item: item[1]):
        first = last = next(group)[0]
        for last, _ in group:
            pass
        label = labels[index]
        if index == 0:
            continue
        if label == '|':
            if letters:
                observed.append(dict(text=''.join(letters).lower(), start_time=start, end_time=end))
                letters = []
            continue
        if not letters:
            start = (first * FRAME_SAMPLES + FRAME_CENTER) / MODEL_RATE
        end = min((last + 1) * FRAME_SAMPLES + FRAME_CENTER, last_sample) / MODEL_RATE
        letters.append(label)
    if letters:
        observed.append(dict(text=''.join(letters).lower(), start_time=start, end_time=end))
    return observed
