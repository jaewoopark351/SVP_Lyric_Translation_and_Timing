"""Derive a conservative WAV search prior from the complete original vocal score."""

import math


SCORE_WINDOW_MARGIN_SECONDS = .75


def _finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def score_observation_window(target_groups, audio_offset, duration):
    """Use all vocal groups; incomplete inventory cannot justify a narrower search.

    Group extents are absolute project seconds from SvpDocument.inspect().
    Returned bounds are WAV-local seconds, without changing any score timing.
    """
    if (not isinstance(target_groups, (list, tuple)) or not target_groups
            or not _finite_number(audio_offset) or not _finite_number(duration) or duration <= 0):
        return None
    for group in target_groups:
        if (not isinstance(group, dict) or not _finite_number(group.get('start_s'))
                or not _finite_number(group.get('end_s')) or group['start_s'] >= group['end_s']):
            return None
    start = max(0.0, min(group['start_s'] for group in target_groups)
                - audio_offset - SCORE_WINDOW_MARGIN_SECONDS)
    end = min(float(duration), max(group['end_s'] for group in target_groups)
              - audio_offset + SCORE_WINDOW_MARGIN_SECONDS)
    if start >= end:
        raise ValueError('원본 보컬 음표의 검색 구간이 WAV와 겹치지 않습니다. 오디오 기준 위치를 확인하세요.')
    return {'start_s': float(start), 'end_s': float(end)}
