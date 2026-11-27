"""Compare vocal spectra with independently recognized performances of a stanza."""

from statistics import median

from .waveform import MODEL_RATE

HOP = 320
WINDOW = 1024
STEP = HOP / MODEL_RATE


def vocal_spectrum(audio):
    """Measure log-energy contours of the vocal stem in logarithmic frequency bands."""
    import numpy as np

    if len(audio) < WINDOW:
        return np.empty((0, 0))
    frames = np.lib.stride_tricks.sliding_window_view(audio, WINDOW)[::HOP]
    frequencies = np.fft.rfftfreq(WINDOW, 1 / MODEL_RATE)
    edges = np.geomspace(80, 7600, 26)
    bands = [np.flatnonzero((low <= frequencies) & (frequencies < high))
             for low, high in zip(edges, edges[1:])]
    output = np.empty((len(bands), len(frames)), dtype=np.float32)
    window = np.hanning(WINDOW)
    for first in range(0, len(frames), 512):
        power = np.abs(np.fft.rfft(frames[first:first + 512] * window)) ** 2
        for index, band in enumerate(bands):
            output[index, first:first + len(power)] = np.log(power[:, band].sum(axis=1) + 1e-4)
    return output


def _score(parts, candidate):
    import numpy as np

    x = parts - parts.mean(axis=1, keepdims=True)
    y = candidate - candidate.mean(axis=1, keepdims=True)
    denominator = np.sqrt((x * x).sum(axis=1) * (y * y).sum(axis=1))
    return float(np.mean((x * y).sum(axis=1) / np.maximum(1e-6, denominator)))


def find_acoustic_repeats(spectrum, recognized):
    """Accept new intervals only with two independent whole-phrase matches.

    A shared hook or downbeat cannot support a whole stanza. Each of its thirds
    must also match both templates. Only lexical observations become templates.
    """
    import numpy as np
    from scipy.signal import correlate, find_peaks

    if len(recognized) < 2 or not spectrum.size:
        return []
    duration = median(item['end_s'] - item['start_s'] for item in recognized)
    # Use the whole median performance so that a shared opening cannot supply
    # lyrics for a missing or different ending.
    width = round(duration / STEP)
    if not 3.0 <= width * STEP <= 45.0 or width >= spectrum.shape[1]:
        return []
    valid = spectrum.shape[1] - width + 1
    scale = []
    for band in spectrum:
        cumulative = np.r_[0., band.cumsum(dtype=np.float64)]
        squared = np.r_[0., np.cumsum(band.astype(np.float64) ** 2)]
        mean = (cumulative[width:] - cumulative[:-width]) / width
        variance = (squared[width:] - squared[:-width]) / width - mean ** 2
        scale.append(np.sqrt(np.maximum(1e-8, variance)))
    templates, profiles = [], []
    for item in recognized:
        start = round(item['start_s'] / STEP)
        if (start < 0 or start + width > spectrum.shape[1]
                or item['end_s'] - item['start_s'] < .90 * duration):
            continue
        template = spectrum[:, start:start + width]
        profile = np.zeros(valid)
        for band, sample, local_std in zip(spectrum, template, scale):
            profile += correlate(band, sample - sample.mean(), mode='valid', method='fft') / (
                width * max(1e-6, float(sample.std())) * local_std)
        templates.append((item, template))
        profiles.append(profile / len(spectrum))
    if len(profiles) < 2:
        return []
    # The second best template must also reproduce this occurrence.
    scores = np.array(profiles)
    consensus = np.partition(scores, -2, axis=0)[-2]
    peaks, _ = find_peaks(np.r_[-1., consensus, -1.], height=.58, distance=width)
    matches = []
    for peak in peaks - 1:
        t = round(float(peak) * STEP, 4)
        if any(t < item['end_s'] and item['start_s'] < t + duration for item in recognized):
            continue
        candidate = spectrum[:, peak:peak + width]
        supports = []
        for idx in np.flatnonzero(scores[:, peak] >= .58):
            item, template = templates[idx]
            thirds = [_score(template[:, a:b], candidate[:, a:b])
                      for a, b in zip((0, width // 3, 2 * width // 3),
                                      (width // 3, 2 * width // 3, width))]
            tail = _score(template[:, 4 * width // 5:], candidate[:, 4 * width // 5:])
            if min(thirds) >= .46 and tail >= .40:
                supports.append(dict(start_s=item['start_s'], correlation=round(float(scores[idx, peak]), 4),
                                     thirds=[round(value, 4) for value in thirds], tail=round(tail, 4)))
        if len(supports) >= 2:
            matches.append(dict(start_s=t, end_s=round(min(t + duration, spectrum.shape[1] * STEP), 4),
                                evidence='VOCAL_SPECTRAL_RECURRENCE', template_matches=supports))
    return matches
