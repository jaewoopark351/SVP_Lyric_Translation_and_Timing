"""Select complete, ordered TXT lines using an independent full-WAV transcription."""

from array import array
from difflib import SequenceMatcher
import re
from unicodedata import normalize

from .lyrics_reconciliation import MAX_COMPARISON_CELLS, MAX_NORMALIZED_CHARACTERS, _path

MAX_ORDERED_EDIT_RATIO = .25


def _line_edits(line, observed, costs, *, leading_insertions=False):
    starts = list(range(len(costs)))
    if leading_insertions:
        costs = costs.copy()
        for end in range(1, len(costs)):
            if costs[end - 1] + 1 < costs[end]:
                costs[end], starts[end] = costs[end - 1] + 1, starts[end - 1]
    for char in line:
        row, origins = [costs[0] + 1], [starts[0]]
        for end, actual in enumerate(observed, 1):
            cost, start = costs[end - 1] + (char != actual), starts[end - 1]
            if costs[end] + 1 < cost:
                cost, start = costs[end] + 1, starts[end]
            if row[-1] + 1 < cost:
                cost, start = row[-1] + 1, origins[-1]
            row.append(cost)
            origins.append(start)
        costs, starts = row, origins
    return costs, starts


def _align_lines(lines, observed):
    """Edit the recognition against the source in order, allowing free whole-line skips.

    Each row boundary records where its line began in the observed text. Equal
    paths keep the earlier occurrence of an identical source chorus. Every
    recognized character must belong to one of the returned line windows.
    """
    width = len(observed) + 1
    infinity = sum(len(line) for line in lines) + width
    previous = [0] + [infinity] * (width - 1)
    boundaries, prefix_costs = [], [array('i', previous)]
    for line in lines:
        costs, starts = _line_edits(line, observed, previous, leading_insertions=True)
        boundary = array('i', [-1]) * width
        for end in range(1, width):
            if starts[end] < end and costs[end] < previous[end]:
                boundary[end] = starts[end]
                previous[end] = costs[end]
        boundaries.append(boundary)
        prefix_costs.append(array('i', previous))
    spans, end = [], len(observed)
    for index in range(len(lines) - 1, -1, -1):
        start = boundaries[index][end]
        if start >= 0:
            spans.append((index, start, end))
            end = start
    return list(reversed(spans)), prefix_costs


def _distance(left, right):
    row = list(range(len(right) + 1))
    for index, char in enumerate(left, 1):
        next_row = [index]
        for end, actual in enumerate(right, 1):
            next_row.append(min(row[end - 1] + (char != actual),
                                row[end] + 1, next_row[-1] + 1))
        row = next_row
    return row[-1]


def _supported(line, heard):
    # A few homophones or endings may differ. An entire extra phrase, or
    # hearing only the first part of a line, cannot establish that whole line.
    blocks = SequenceMatcher(None, line, heard, autojunk=False).get_opcodes()
    matches = sum(end - start for kind, start, end, _, _ in blocks if kind == 'equal')
    if matches < .4 * max(len(line), len(heard)):
        # Korean ASR may confuse a final consonant or a vowel across several
        # neighboring blocks while still observing most of their jamo.
        jamo = SequenceMatcher(None, normalize('NFD', line), normalize('NFD', heard),
                               autojunk=False)
        if matches < 2 or jamo.ratio() < .70:
            return False
    for kind, start, end, first, stop in blocks:
        if kind == 'insert' and stop - first >= 3:
            return False
        if kind == 'delete' and (end - start >= max(3, len(line) * .3)
                                 or ((start == 0 or end == len(line)) and end - start >= 3)):
            return False
    return min(len(line), len(heard)) > 2 or line == heard


def _extra_words(selected, heard, recognition, ranges):
    """Check insertions across line boundaries, including separate short words."""
    blocks = SequenceMatcher(None, selected, heard, autojunk=False).get_opcodes()
    for pos, (kind, _, _, first, stop) in enumerate(blocks):
        if kind != 'insert':
            continue
        if stop - first >= 3:
            return True
        start_char, end_char = ranges[first][0], ranges[stop - 1][1]
        whole_word = ((not start_char or not recognition[start_char - 1].isalnum())
                      and (end_char == len(recognition) or not recognition[end_char].isalnum()))
        neighbors = blocks[max(0, pos - 1):pos] + blocks[pos + 1:pos + 2]
        if whole_word and all(tag == 'equal' and end - start >= 3
                              for tag, start, end, _, _ in neighbors):
            return True
    return False


def _ambiguous_span(lines, numbers, raw, heard, spans, forward):
    # An alternate passage can differ on *several* consecutive lines. Prefix
    # and suffix costs test whether it fits the entire performance in order.
    _, backward = _align_lines([line[::-1] for line in reversed(lines)], heard[::-1])
    unused = set(range(len(lines))) - {index for index, _, _ in spans}
    for index, start, end in spans:
        sample = heard[start:end]
        tolerance = int(sample != lines[index])
        for other in unused:
            if raw[numbers[index] - 1] == raw[numbers[other] - 1]:
                continue
            outside = forward[other][start] + backward[len(lines) - other - 1][len(heard) - end]
            budget = forward[-1][-1] + tolerance - outside
            if abs(len(lines[other]) - len(sample)) > budget:
                continue
            if _distance(lines[other], sample) <= budget:
                return numbers[index]
    return None


def _review(reason):
    return dict(text='', source_lines=[], excluded_lines=[], status='REVIEW_REQUIRED', reason=reason)


def _full_source_windows(lines, heard, ranges):
    """Locate every printed line once, allowing recognized words *between* lines.

    English CTC can independently measure additional performances of a stanza.
    Keep gaps for that detector, and require a separate ordered word-bounded
    window for every printed occurrence, even identical short refrains.
    """
    width = len(heard) + 1
    edges = {0, len(heard)} | {i for i in range(1, len(ranges)) if ranges[i - 1][1] < ranges[i][0]}
    infinity = width + sum(map(len, lines))
    previous = [0] + [infinity] * (width - 1)
    trace = []
    for line in lines:
        best, best_end = infinity, 0
        costs = [infinity] * width
        preceding = array('i', [0]) * width
        for pos in range(width):
            if pos in edges:
                if previous[pos] < best:
                    best, best_end = previous[pos], pos
                costs[pos], preceding[pos] = best, best_end
        costs, starts = _line_edits(line, heard, costs)
        previous = [cost if end in edges and starts[end] < end else infinity
                    for end, cost in enumerate(costs)]
        trace.append((array('i', starts), preceding))
    end = min(edges, key=lambda pos: (previous[pos], pos))
    if previous[end] >= infinity:
        return []
    spans = []
    for starts, preceding in reversed(trace):
        start = starts[end]
        spans.append((start, end))
        end = preceding[start]
    return list(reversed(spans))


def _vocables(text):
    # A transcriber spells a breathed open-vowel interjection either way.
    # Keep each word separate so six vocal attacks cannot supply nine.
    return re.sub(r'\b(?:([ao])h|h([ao]))\b', lambda m: (m[1] or m[2]).lower() + 'h',
                  text, flags=re.IGNORECASE)


def _full_source_review(lines, numbers, heard, ranges):
    windows = _full_source_windows(lines, heard, ranges)
    if not windows or sum(map(len, lines)) < 7:
        return 'TXT 전체를 지지하는 순차적인 가창 구절을 찾지 못했습니다.'
    costs = [_distance(line, heard[start:end]) for line, (start, end) in zip(lines, windows)]
    for index, (line, (start, end), distance) in enumerate(zip(lines, windows, costs)):
        sample = heard[start:end]
        if not distance:
            continue
        matching = SequenceMatcher(None, line, sample, autojunk=False)
        reason = f'TXT {numbers[index]}행 전체와 반복 횟수를 지지하는 인식 근거가 부족합니다.'
        if min(len(line), len(sample)) <= 6 or matching.ratio() < .60:
            return reason
        if distance > .40 * max(len(line), len(sample)) or matching.ratio() < .65:
            # An error-bearing phrase can be bracketed by two independently
            # supported neighbors and contain two distinct shared fragments.
            if (distance > .50 * max(len(line), len(sample)) or not 0 < index < len(lines) - 1
                    or windows[index - 1][1] != start or windows[index + 1][0] != end
                    or any(costs[i] > .30 * len(lines[i]) for i in (index - 1, index + 1))
                    or sum(block.size >= 3 for block in matching.get_matching_blocks()) < 2):
                return reason
    if sum(costs) > .2 * sum(map(len, lines)):
        return 'TXT 전체의 인식 차이가 커서 모든 가사행의 가창을 확인하기 어렵습니다.'
    return None


def select_performed_sections(original_text, recognized_text, *, allow_extra_recognition=False):
    """Return original lyric lines only when the recognition supports their full sequence."""
    if not isinstance(original_text, str) or not isinstance(recognized_text, str):
        raise ValueError('원본 가사와 인식문 문자열이 필요합니다.')
    raw = original_text.splitlines()
    numbers, lines = [], []
    for number, line in enumerate(raw, 1):
        normalized, _ = _path(line)
        if normalized:
            numbers.append(number)
            lines.append(normalized)
    heard, ranges = _path(recognized_text)
    if not lines or not heard:
        return _review('원본 가사나 WAV 인식문에서 비교할 가사를 찾지 못했습니다.')
    length = sum(map(len, lines))
    if ''.join(lines) == heard:
        return dict(text=original_text, source_lines=numbers, excluded_lines=[], status='MATCHED',
                    reason='WAV 인식문이 TXT 전체 가사의 순서와 일치합니다.')
    if max(length, len(heard)) > MAX_NORMALIZED_CHARACTERS or length * len(heard) > MAX_COMPARISON_CELLS:
        return _review('가사가 자동 대조 범위를 넘습니다. 실제 가창 구간을 확인해 주세요.')
    full_review = None
    if allow_extra_recognition:
        extra_lines = [_path(_vocables(raw[n - 1]))[0] for n in numbers]
        extra_heard, extra_ranges = _path(_vocables(recognized_text))
        full_review = _full_source_review(extra_lines, numbers, extra_heard, extra_ranges)
        if full_review is None:
            return dict(text=original_text, source_lines=numbers, excluded_lines=[], status='MATCHED',
                        reason='WAV 인식문에서 TXT 모든 가사행을 순서대로 찾았습니다. 추가 인식 구간의 후렴 반복은 음향 관측으로 확인합니다.')
    result = _select_ordered_lines(original_text, raw, lines, numbers, recognized_text, heard, ranges)
    if full_review and result['status'] == 'REVIEW_REQUIRED':
        result['reason'] += ' ' + full_review
    return result


def _select_ordered_lines(original_text, raw, lines, numbers, recognized_text, heard, ranges):
    spans, forward = _align_lines(lines, heard)
    cost = forward[-1][-1]
    if cost > MAX_ORDERED_EDIT_RATIO * len(heard):
        return _review(f'WAV 인식문 {len(heard)}자와 TXT를 순서대로 대조한 편집 비용은 {cost}입니다. '
                       f'문자 차이 비율 {cost / len(heard):.1%}가 자동 대조 기준 '
                       f'{MAX_ORDERED_EDIT_RATIO:.0%}를 넘었습니다.')
    if not spans:
        return _review('WAV 인식문과 TXT의 가사 순서나 내용 차이가 커서 부른 구간을 확정하기 어렵습니다.')
    if (len(spans) == 1 and len(lines) > 1 and len(heard) < 7
            and not (all(line == heard for line in lines) and len(heard) >= 3)):
        return _review('짧은 구절 하나만 대응합니다. WAV에서 실제로 부른 줄을 확인해 주세요.')
    if _extra_words(''.join(lines[index] for index, _, _ in spans), heard, recognized_text, ranges):
        return _review('TXT에서 설명할 수 없는 추가 가창이 인식되었습니다. 해당 구간을 확인해 주세요.')
    for index, start, end in spans:
        sample = heard[start:end]
        if not _supported(lines[index], sample):
            return _review(f'TXT {numbers[index]}행과 WAV 인식 구절의 일부만 대응합니다. 가사를 확인해 주세요.')
    if len(spans) < len(lines):
        ambiguous = _ambiguous_span(lines, numbers, raw, heard, spans, forward)
        if ambiguous is not None:
            return _review(f'TXT {ambiguous}행과 다른 가사행이 비슷하게 대응합니다. 가사를 확인해 주세요.')

    included = [numbers[index] for index, _, _ in spans]
    included_set = set(included)
    excluded = [number for number in numbers if number not in included_set]
    selected = []
    for position, number in enumerate(included):
        if position:
            gap = raw[included[position - 1]:number - 1]
            if any(line.strip() for line in gap):
                if any(not line.strip() for line in gap):
                    selected.append('')
            else:
                selected.extend(gap)
        selected.append(raw[number - 1])
    return dict(text='\n'.join(selected) if excluded else original_text, source_lines=included,
                excluded_lines=excluded, status='MATCHED',
                reason=f'WAV 인식 순서에 대응하는 TXT 가사 {len(included)}행을 선택했습니다.')
