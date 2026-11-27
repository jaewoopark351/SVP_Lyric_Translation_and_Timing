"""Match official Qwen units to exact source lyric tokens without invented times."""

import math

from .transcript import clean_qwen_token


def map_observations(words, items, duration):
    """Never invent character times or split one observed unit across source words."""
    observed = []
    observed_text = ''
    for item in items:
        text = clean_qwen_token(item['text'] if isinstance(item, dict) else item.text)
        if not text:
            raise ValueError('Qwen 모델의 관측 문자가 올바르지 않습니다.')
        try:
            start = float(item['start_time'] if isinstance(item, dict) else item.start_time)
            end = float(item['end_time'] if isinstance(item, dict) else item.end_time)
        except (ValueError, TypeError):
            start = end = None
        issues = []
        if start is None or not all(math.isfinite(value) for value in (start, end)):
            issues.append('Qwen 관측 시각이 유한한 수가 아닙니다.')
        elif not 0 <= start < end <= duration:
            issues.append('Qwen 관측 시각이 WAV 범위를 벗어나거나 길이가 0 또는 음수입니다.')
        observed.append({'text': text, 'begin': len(observed_text), 'stop': len(observed_text) + len(text),
                         'start': start, 'end': end, 'issues': issues})
        observed_text += text
    expected_text = ''.join(word['normalized'] for word in words)
    if observed_text != expected_text:
        raise ValueError('Qwen 정렬 결과가 입력 가사의 문자·순서·반복을 보존하지 않습니다.')
    # Exclude both sides of a conflict; never move, trim, or choose a preferred
    # timestamp. Recheck survivors because dropping a conflicting pair can expose
    # a wider inversion across that pair. Unrelated monotonic observations remain.
    while True:
        candidates = [unit for unit in observed if not unit['issues']]
        conflicts = [(left, right) for left, right in zip(candidates, candidates[1:])
                     if right['start'] < left['end']]
        if not conflicts:
            break
        for left, right in conflicts:
            for unit in (left, right):
                issue = 'Qwen 관측 시각이 다른 가사 단위와 겹치거나 원문 순서와 반대입니다.'
                if issue not in unit['issues']:
                    unit['issues'].append(issue)
    results = []
    position = 0
    for word in words:
        begin, stop = position, position + len(word['normalized'])
        position = stop
        units = [unit for unit in observed if unit['stop'] > begin and unit['begin'] < stop]
        reason = word.get('reason', '')
        exact_boundary = bool(word['normalized'] and units and units[0]['begin'] == begin
                              and units[-1]['stop'] == stop)
        issues = list(dict.fromkeys(issue for unit in units for issue in unit['issues']))
        supported = exact_boundary and not issues
        if word['normalized']:
            if not exact_boundary:
                issues.append('Qwen 관측 단위가 원문 단어 경계를 가로질러 시각을 확정할 수 없습니다.')
            if issues:
                reason = ' '.join(issues)
        results.append({**word, 'start': units[0]['start'] if supported else None,
                        'end': units[-1]['end'] if supported else None,
                        'p': None, 'chars': [], 'alignment_unit': 'word',
                        'score_unavailable': True, 'status': 'AUTO' if supported else 'UNKNOWN',
                        'reason': reason, 'observation_issues': issues,
                        'observed_units': [{key: unit[key] for key in ('text', 'start', 'end')}
                                           for unit in units] if supported else []})
    return results
