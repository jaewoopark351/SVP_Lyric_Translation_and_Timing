"""Restore immutable lane revisions and translate global user review decisions."""

from copy import deepcopy
import math

from .multitrack import MULTITRACK_POLICY, compose_tracks, note_context
from .review_edits import apply_review_edit, restore_alignment


def _integer(value, label):
    try:
        number = float(value)
        if isinstance(value, bool) or not math.isfinite(number) or int(number) != number:
            raise ValueError
        return int(number)
    except (ValueError, TypeError, OverflowError) as error:
        raise ValueError(f'{label}는 정수여야 합니다.') from error


def restore_tracks(value):
    """Restore JSON map keys, rejecting a stale or contradictory global ledger."""
    if not isinstance(value, dict) or value.get('placement_policy') != MULTITRACK_POLICY:
        raise ValueError('복수 트랙 가사 배치 정책이 다릅니다. 입력을 다시 검사하세요.')
    result = deepcopy(value)
    if not isinstance(result.get('lanes'), list) or not result['lanes']:
        raise ValueError('복수 트랙 교정 근거의 성부 목록이 없습니다.')
    for lane in result['lanes']:
        if not isinstance(lane, dict):
            raise ValueError('복수 트랙 교정 근거의 성부가 올바르지 않습니다.')
        for key in ('global_note_indices', 'source_word_indices'):
            indices = lane.get(key)
            if (not isinstance(indices, list) or not indices
                    or any(not isinstance(index, int) or isinstance(index, bool) or index < 0
                           for index in indices) or indices != sorted(set(indices))):
                raise ValueError('성부의 음표 또는 원문 인덱스가 올바르지 않습니다.')
        lane['alignment'] = restore_alignment(lane.get('alignment', {}))
    for name in ('lyric_fields', 'unknown', 'note_actions'):
        source = result.get(name)
        if not isinstance(source, dict):
            raise ValueError('복수 트랙 교정 근거의 적용 기록이 올바르지 않습니다.')
        converted = {}
        for key, item in source.items():
            index = _integer(key, name)
            if index < 0 or index in converted:
                raise ValueError('복수 트랙 적용 기록의 음표 인덱스가 중복됐습니다.')
            converted[index] = item
        result[name] = converted
    composed = compose_tracks(result['lanes'], result.get('selection_signature'))
    for name in ('lyric_fields', 'unknown', 'note_actions'):
        if result[name] != composed[name]:
            raise ValueError('성부별 교정 근거와 전체 가사 적용 기록이 다릅니다.')
    return composed


def apply_track_review(bundle, notes, *, note_number, action, word_index=None,
                       syllable_index=None, confirmed=False, end_note_number=None,
                       lane_id=None):
    """Translate displayed global note/token indices into one local lane edit."""
    result = restore_tracks(bundle)
    index = _integer(note_number, '음표 번호') - 1
    if not 0 <= index < len(notes):
        raise ValueError('교정할 음표 번호가 범위를 벗어났습니다.')
    candidates = [lane for lane in result['lanes'] if index in lane['global_note_indices']]
    if len(candidates) != 1:
        raise ValueError('교정할 음표의 성부를 하나로 식별할 수 없습니다.')
    lane = candidates[0]
    if lane_id is not None and lane_id != lane['lane_id']:
        raise ValueError('교정할 음표와 선택한 성부가 다릅니다.')
    indices = lane['global_note_indices']
    local_index = indices.index(index)
    local_end = None
    if end_note_number is not None:
        end = _integer(end_note_number, '끝 음표 번호') - 1
        if end not in indices:
            raise ValueError('끝 음표는 같은 가사 성부 안에서 선택하세요.')
        local_end = indices.index(end) + 1
    local_word = None
    if word_index is not None:
        global_word = _integer(word_index, 'TXT 단어 순번')
        if global_word not in lane['source_word_indices']:
            raise ValueError('선택한 TXT 단어가 해당 독립 성부의 원문 범위 밖입니다.')
        local_word = lane['source_word_indices'].index(global_word)
    local_notes = [notes[position] for position in indices]
    context = note_context(local_notes[local_index])
    physical_indices = [i for i, note in enumerate(local_notes) if note_context(note) == context]
    alignment = apply_review_edit(lane['alignment'], local_notes,
                                  note_number=local_index + 1, action=action,
                                  word_index=local_word, syllable_index=syllable_index,
                                  confirmed=confirmed, end_note_number=local_end,
                                  physical_indices=physical_indices)
    for span in alignment['word_spans'].values():
        if len({note_context(local_notes[position]) for position in span}) != 1:
            raise ValueError('가사 교정 범위가 다른 트랙 또는 그룹 참조를 넘습니다. 성부별로 교정하세요.')
    lane['alignment'] = alignment
    return compose_tracks(result['lanes'], result['selection_signature'])
