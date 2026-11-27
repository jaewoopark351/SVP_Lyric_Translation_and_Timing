"""Propose editable source spelling while retaining recognized performance order."""

from collections import Counter
from difflib import SequenceMatcher
import math
import re
import unicodedata


RECONCILIATION_POLICY = 'recognized-order-reference-line-proposals-v1'
MAX_NORMALIZED_CHARACTERS = 30_000
MAX_COMPARISON_CELLS = 4_000_000
MAX_REFERENCE_EDIT_RATIO = .35


def _path(text):
    """Return normalized letters/numbers with their original character ranges."""
    characters, ranges = [], []
    start, cluster = 0, ''

    def emit(stop):
        for char in unicodedata.normalize('NFKC', cluster).casefold():
            if char.isalnum():
                characters.append(char)
                ranges.append((start, stop))

    for index, char in enumerate(text):
        if cluster and (unicodedata.combining(char)
                        or unicodedata.normalize('NFKC', cluster + char)
                        != unicodedata.normalize('NFKC', cluster) + unicodedata.normalize('NFKC', char)):
            cluster += char
        else:
            if cluster:
                emit(index)
            start, cluster = index, char
    if cluster:
        emit(len(text))
    return ''.join(characters), ranges


def _references(text):
    references = {}
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        normalized, _ = _path(line)
        if not normalized:
            continue
        item = references.setdefault(normalized, dict(normalized=normalized,
                                                      source_lines=[], variants=[]))
        item['source_lines'].append(number)
        if line not in item['variants']:
            item['variants'].append(line)
    return list(references.values())


def _matches(reference, observed, ranges, boundaries):
    """Bounded semiglobal edit paths let a TXT line support several occurrences."""
    source = reference['normalized']
    size = len(source)
    if size < 3:
        return []  # Tiny fragments do not identify a sung line.
    allowance = int(size * MAX_REFERENCE_EDIT_RATIO) if size >= 5 else 0
    infinity = len(source) + len(observed) + 1
    costs = [0 if index in boundaries else infinity for index in range(len(observed) + 1)]
    starts = list(range(len(observed) + 1))
    for i, char in enumerate(source, 1):
        new_costs, new_starts = [i], [0]
        for j, actual in enumerate(observed, 1):
            options = ((costs[j] + 1, starts[j]),
                       (new_costs[j - 1] + 1, new_starts[j - 1]),
                       (costs[j - 1] + (char != actual), starts[j - 1]))
            cost, begin = min(options, key=lambda option: (option[0], abs(j - option[1] - i), option[1]))
            new_costs.append(cost)
            new_starts.append(begin)
        costs, starts = new_costs, new_starts
    matches = []
    for end, distance in enumerate(costs[1:], 1):
        begin = starts[end]
        if (distance > allowance or begin >= end or begin not in boundaries or end not in boundaries
                or abs(end - begin - size) > allowance
                or end - begin < size - max(1, allowance // 2)
                or (begin and ranges[begin] == ranges[begin - 1])
                or (end < len(ranges) and ranges[end] == ranges[end - 1])):
            continue
        matches.append(dict(first=begin, stop=end, distance=distance,
                            support=min(size, end - begin) - 2 * distance, reference=reference))
    return matches


def _select(matches, length):
    ends = {}
    for match in matches:
        ends.setdefault(match['stop'], []).append(match)
    scores, paths = [(0, 0, 0)] * (length + 1), [None] * (length + 1)
    for end in range(1, length + 1):
        scores[end], paths[end] = scores[end - 1], paths[end - 1]
        for match in ends.get(end, []):
            score = scores[match['first']]
            candidate = (score[0] + match['support'], score[1] - match['distance'], score[2] - 1)
            if candidate > scores[end]:
                scores[end], paths[end] = candidate, (match, paths[match['first']])
    selected, cursor = [], paths[-1]
    while cursor is not None:
        match, cursor = cursor
        selected.append(match)
    return list(reversed(selected))


def _asr_lines(text):
    pieces = re.split(r'[\r\n]+|(?<=[.!?。！？])\s*', text)
    return [part.strip(' \t\r\n.,!?;:，。！？；：') for part in pieces if _path(part)[0]]


def _units(units, normalized, duration):
    if units is None:
        return [], ['RECOGNIZED_UNITS_NOT_PROVIDED']
    if not isinstance(units, list) or any(not isinstance(unit, dict)
                                         or not isinstance(unit.get('text'), str) for unit in units):
        raise ValueError('인식 원시 단위는 text 문자열을 가진 목록이어야 합니다.')
    offset, result = 0, []
    for index, unit in enumerate(units):
        text, _ = _path(unit['text'])
        start, end = unit.get('start_time'), unit.get('end_time')
        valid = (all(isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(t)
                     for t in (start, end)) and 0 <= start < end
                 and (duration is None or end <= duration))
        result.append(dict(index=index, first=offset, stop=offset + len(text),
                           timing_valid=valid, start_time=start, end_time=end))
        offset += len(text)
    if ''.join(_path(unit['text'])[0] for unit in units) != normalized:
        return [], ['RECOGNIZED_TEXT_AND_UNIT_PATH_DIFFER']
    # Keep raw times; mark conflicting adjacent units instead of clipping them.
    while True:
        valid = [unit for unit in result if unit['timing_valid']]
        conflicts = [(a, b) for a, b in zip(valid, valid[1:]) if a['end_time'] > b['start_time']]
        if not conflicts:
            return result, []
        for a, b in conflicts:
            a['timing_valid'] = b['timing_valid'] = False


def reconcile_lyrics(original_text, recognized_text, *, recognized_units=None, duration=None):
    """Return an unaccepted lyric proposal with explicit source/ASR differences.

    Original TXT lines are reusable spelling references, not an occurrence list
    imposed on the recording. Unmatched recognized passages remain verbatim
    candidates. No reviewed full transcription, song name, note index or new
    timestamp is used. Even exact matches still require explicit source review.
    """
    if not isinstance(original_text, str) or not isinstance(recognized_text, str):
        raise ValueError('원본 가사와 인식문 문자열이 필요합니다.')
    if duration is not None and (isinstance(duration, bool) or not isinstance(duration, (int, float))
                                 or not math.isfinite(duration) or duration <= 0):
        raise ValueError('인식 WAV 길이는 양수인 유한한 초 단위여야 합니다.')
    recognized, ranges = _path(recognized_text)
    boundaries = {0, len(recognized)}
    for index in range(1, len(ranges)):
        gap = recognized_text[ranges[index - 1][1]:ranges[index][0]]
        if any(char.isspace() or char in '.!?。！？,;:，；：' for char in gap):
            boundaries.add(index)
    references = _references(original_text)
    original, _ = _path(original_text)
    if max(len(original), len(recognized)) > MAX_NORMALIZED_CHARACTERS:
        raise ValueError('가사 검토의 문자 수 제한을 넘었습니다.')
    if sum(len(item['normalized']) for item in references) * max(1, len(recognized)) > MAX_COMPARISON_CELLS:
        raise ValueError('가사 비교가 너무 큽니다. 가사와 오디오 범위를 확인하세요.')
    units, issues = _units(recognized_units, recognized, duration)
    if not recognized:
        issues.append('EMPTY_RECOGNITION')
    matches = [match for reference in references
               for match in _matches(reference, recognized, ranges, boundaries)]
    selected = _select(matches, len(recognized))
    segments, cursor, raw_cursor = [], 0, 0

    def add_segment(first, stop, source_start, source_end, reference=None, distance=None):
        source = recognized_text[source_start:source_end]
        if first == stop:
            return
        variants = reference['variants'] if reference else []
        candidate = variants[0] if len(variants) == 1 else '\n'.join(_asr_lines(source))
        overlapping = [unit for unit in units if unit['first'] < stop and first < unit['stop']]
        segments.append(dict(kind='REFERENCE_LINE' if reference else 'ASR_ONLY',
                             recognized_first=first, recognized_stop=stop,
                             recognized_source_start=source_start, recognized_source_end=source_end,
                             recognized_text=source, candidate_text=candidate,
                             reference_line_numbers=list(reference['source_lines']) if reference else [],
                             reference_variants=list(variants), edit_distance=distance,
                             recognized_unit_indices=[unit['index'] for unit in overlapping],
                             invalid_timing_unit_indices=[unit['index'] for unit in overlapping
                                                          if not unit['timing_valid']],
                             changed=candidate != source, review_required=True))

    for match in selected:
        first, stop = match['first'], match['stop']
        source_start, source_end = ranges[first][0], ranges[stop - 1][1]
        add_segment(cursor, first, raw_cursor, source_start)
        add_segment(first, stop, source_start, source_end, match['reference'], match['distance'])
        cursor, raw_cursor = stop, source_end
    add_segment(cursor, len(recognized), raw_cursor, len(recognized_text))
    candidate_text = '\n'.join(segment['candidate_text'] for segment in segments if segment['candidate_text'])
    usage = Counter(tuple(segment['reference_line_numbers']) for segment in segments
                    if segment['kind'] == 'REFERENCE_LINE')
    reference_usage = [dict(source_line_numbers=list(reference['source_lines']),
                            source_occurrences=len(reference['source_lines']),
                            recognized_occurrences=usage[tuple(reference['source_lines'])],
                            variants=list(reference['variants'])) for reference in references]
    original_lines, candidate_lines = original_text.splitlines(), candidate_text.splitlines()
    changes = [dict(kind=kind, original_first=a, original_stop=b,
                    candidate_first=c, candidate_stop=d,
                    original_lines=original_lines[a:b], candidate_lines=candidate_lines[c:d])
               for kind, a, b, c, d in SequenceMatcher(None, original_lines, candidate_lines,
                                                      autojunk=False).get_opcodes() if kind != 'equal']
    return dict(policy=RECONCILIATION_POLICY, status='REVIEW_REQUIRED',
                original_text=original_text, recognized_text=recognized_text,
                candidate_text=candidate_text, segments=segments, reference_usage=reference_usage,
                changes=changes, issues=issues,
                invalid_timing_unit_indices=[unit['index'] for unit in units if not unit['timing_valid']],
                normalized_recognized_character_count=len(recognized),
                listening='NOT_RUN', overall='NOT_VERIFIED')
