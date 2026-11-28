"""Reconstruct the performed lyric sequence with its original TXT positions."""

from itertools import groupby
import math

from .source_lyrics import UPLOADED_TXT_REVIEW

REPEAT_POLICY = 'observed-english-stanza-copies-v1'
SECTION_POLICY = 'wav-txt-source-lines-v1'


def section_words(original, sections):
    """Select original TXT lines, retaining their exact columns and token identities."""
    if sections is None:
        return original
    lines = {word['line'] for word in original}
    if not isinstance(sections, dict):
        raise ValueError('가창 구간의 대조 기록이 올바르지 않습니다.')
    kept, omitted = sections.get('source_lines'), sections.get('excluded_lines')
    if (sections.get('policy') != SECTION_POLICY or sections.get('status') != 'MATCHED'
            or not isinstance(kept, list) or not isinstance(omitted, list) or not kept
            or any(type(i) is not int for i in kept + omitted)
            or sorted(set(kept)) != kept or sorted(lines - set(kept)) != omitted or not set(kept) <= lines):
        raise ValueError('가창 구간의 TXT 원문 행과 제외 행 기록이 일치하지 않습니다.')
    keep = set(kept)
    selected = [w for w in original if w['line'] in keep]
    if (sections.get('original_word_count') != len(original)
            or sections.get('selected_word_count') != len(selected)
            or sections.get('excluded_word_count') != len(original) - len(selected)):
        raise ValueError('가창 구간의 원문 단어 수가 대조 기록과 다릅니다.')
    if not omitted:
        return original
    return [dict(w, word_index=i, txt_word_index=w['word_index']) for i, w in enumerate(selected)]


def replay_performance(original, summary, provenance):
    """Reconstruct the effective source for review, restoration and publication."""
    sections = provenance.get('performed_sections')
    if bool(summary.get('compare_performance')) != (sections is not None):
        raise ValueError('WAV·TXT 가창 구간 대조 기록이 입력 검사와 다릅니다.')
    selected = section_words(original, sections)
    if sections is not None and sections.get('wav_sha256') != summary['input_hashes'][2]:
        raise ValueError('가창 구간을 선택한 WAV와 입력 검사 기록이 다릅니다.')
    return performed_words(selected, provenance.get('stanza_repeats'), summary['duration'])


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
    return [dict(word, word_index=index, txt_word_index=word.get('txt_word_index', word['word_index']))
            for index, word in enumerate(sequence)]
