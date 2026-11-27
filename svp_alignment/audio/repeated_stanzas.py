"""Use one English CTC inference to compare the written and sung stanza counts."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from math import ceil, floor

from ..alignment.performed_lyrics import REPEAT_POLICY, allows_observed_repeats, performed_words
from ..alignment.source_lyrics import read_text
from .ctc_decoding import decode_words
from .model_catalog import ENGLISH_MODELS
from .observation_window import rebase_ctc_observations
from .waveform import FRAME_CENTER, FRAME_SAMPLES, MODEL_RATE


def repeat_request(summary):
    if (summary['model_id'] not in ENGLISH_MODELS or not allows_observed_repeats(summary.get('lyrics_review'))
            or summary.get('language', 'auto') not in ('eng', 'auto')
            or summary.get('selection', {}).get('mode', 'sequence') != 'sequence'):
        return {}
    from ..alignment.stanza_repeats import has_repeatable_stanza
    text = read_text(summary['paths'][1])
    return {'repeat_text': text} if has_repeatable_stanza(text) else {}


def _refine_intervals(request, posterior, labels, words, aligned, occurrences, duration):
    """Decode a stanza locally if the whole-song path strays beyond its observed performance."""
    original_lines = [w['line'] for w in request['words']]
    by_source = defaultdict(list)
    for item in occurrences:
        by_source[item['first_line'], item['last_line']].append(item)
    starts = defaultdict(list)
    for i, word in enumerate(words):
        starts[word['txt_word_index']].append(i)
    spans = []
    for (first, last), observed in by_source.items():
        head = bisect_left(original_lines, first)
        size = bisect_right(original_lines, last) - head
        if size and len(starts[head]) == len(observed):
            spans.extend((i, i + size, item) for i, item in zip(starts[head], observed))

    step = FRAME_SAMPLES / MODEL_RATE
    center = FRAME_CENTER / MODEL_RATE
    refined = []
    for start, stop, item in sorted(spans, key=lambda span: span[0]):
        attack, last_attack = aligned[start]['start'], aligned[stop - 1]['start']
        if attack is None or last_attack is None:
            continue
        begin, end = item['start_s'], item['end_s']
        # A greedy lexical match can finish at the start of a long final vowel.
        # A later release alone is no reason to truncate its measured sustain.
        if abs(attack - begin) <= .55 and last_attack <= end + .55:
            continue
        previous = next((w['end'] for w in reversed(aligned[:start]) if w['end'] is not None), 0.)
        following = next((w['start'] for w in aligned[stop:] if w['start'] is not None), duration)
        if previous > begin + .18 or following < end - .18:
            continue
        left = max(0, ceil((max(previous, begin - .18) - center) / step))
        right = min(len(posterior), floor((min(following, end + .18) - center) / step))
        tokens = words[start:stop]
        target = '|'.join(w['normalized'] for w in tokens if w['normalized'])
        if not target or right - left < len(target) + sum(a == b for a, b in zip(target, target[1:])):
            continue
        offset = left * step
        length = (right - left) * step + center
        local = decode_words(posterior[left:right], labels, tokens, request['model_id'], length)
        local = rebase_ctc_observations(local, dict(applied_offset_s=offset, duration_s=length), duration)
        first_word, last_word = local[0], local[-1]
        if (first_word['start'] is None or last_word['end'] is None
                or first_word['start'] < previous or last_word['end'] > following):
            continue
        aligned[start:stop] = local
        refined.append(dict(first_word=start, word_stop=stop, start_s=begin, end_s=end))
    return refined


def decode_repeated_stanzas(request, audio, posterior, labels, baseline, duration):
    """Re-align the same measured frames when another full source stanza was observed."""
    from ..alignment.stanza_repeats import expand_recognized_repeats
    from .ctc_recognition import greedy_words

    if request.get('repeat_policy') != REPEAT_POLICY or request['model_id'] not in ENGLISH_MODELS:
        raise ValueError('후렴 반복 관측 요청과 모델이 다릅니다.')
    candidate = expand_recognized_repeats(
        request['repeat_text'], greedy_words(posterior, labels),
        aligned_words=baseline, waveform=audio)
    if not candidate['insertions']:
        return None, None
    plan = dict(policy=REPEAT_POLICY, insertions=candidate['insertions'])
    words = performed_words(request['words'], plan, duration)
    aligned = decode_words(posterior, labels, words, request['model_id'], duration)
    plan['refined_intervals'] = _refine_intervals(
        request, posterior, labels, words, aligned, candidate['occurrences'], duration)
    return plan, aligned
