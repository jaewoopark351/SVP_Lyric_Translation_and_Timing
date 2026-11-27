"""Replay observed copies of source lines while retaining their original TXT positions."""

from itertools import groupby
import math

from .source_lyrics import UPLOADED_TXT_REVIEW

REPEAT_POLICY = 'observed-english-stanza-copies-v1'


def allows_observed_repeats(review):
    """An edited upload follows TXT placement. Reviewed ASR already describes the performance."""
    return not review or (isinstance(review, dict) and review.get('source') == UPLOADED_TXT_REVIEW)


def performed_words(original, plan, duration):
    """Rebuild the sung token sequence from the original, including repeated indices."""
    if plan is None:
        return original
    if (not isinstance(plan, dict) or plan.get('policy') != REPEAT_POLICY
            or not isinstance(plan.get('insertions'), list) or not plan['insertions']):
        raise ValueError('후렴 반복의 정책 또는 원본 행 기록이 올바르지 않습니다.')
    lines = {line: list(items) for line, items in groupby(original, key=lambda word: word['line'])}
    copies = {}
    previous_line, previous_end = 0, 0.0
    for item in plan['insertions']:
        if not isinstance(item, dict):
            raise ValueError('후렴 반복의 근거가 없습니다.')
        first, last, after = (item.get(key) for key in ('first_line', 'last_line', 'after_line'))
        start, end = item.get('start_s'), item.get('end_s')
        if (any(type(value) is not int for value in (first, last, after))
                or not 1 <= first <= last == after or first not in lines or last not in lines
                or after < previous_line or not item.get('evidence')
                or any(type(value) not in (int, float) or not math.isfinite(value) for value in (start, end))
                or not previous_end <= start < end <= duration):
            raise ValueError('후렴 반복의 TXT 행 또는 WAV 시간 범위가 다릅니다.')
        copies.setdefault(after, []).append(first)
        previous_line, previous_end = after, end

    sequence = []
    for line, tokens in lines.items():
        sequence.extend(tokens)
        for first in copies.get(line, []):
            for repeated in range(first, line + 1):
                sequence.extend(lines.get(repeated, ()))
    return [dict(word, word_index=index, txt_word_index=word['word_index'])
            for index, word in enumerate(sequence)]
