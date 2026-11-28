"""Normalize explicit vocal relationships and bind them to immutable inputs."""

from copy import deepcopy
import hashlib
import json
import math

from .performed_lyrics import allows_observed_repeats


SELECTION_SCHEMA = 1
_MODES = frozenset({'sequence', 'parallel', 'independent'})


def _canonical_json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False,
                      sort_keys=True, separators=(',', ':')).encode('utf-8')


def _signature(value):
    return hashlib.sha256(_canonical_json(value)).hexdigest()


def _integer(value, label):
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f'{label}는 정수여야 합니다.')
    return value


def _indices(value, available):
    if value is None:
        if len(available) != 1:
            raise ValueError('가사를 적용할 보컬 트랙을 하나 이상 직접 선택하세요.')
        return sorted(available)
    if not isinstance(value, (list, tuple)) or not value:
        raise ValueError('가사를 적용할 보컬 트랙을 하나 이상 선택하세요.')
    result = [_integer(index, '보컬 트랙 인덱스') for index in value]
    if len(result) != len(set(result)):
        raise ValueError('같은 보컬 트랙을 중복 선택할 수 없습니다.')
    if any(index not in available for index in result):
        raise ValueError('선택한 트랙에 참조된 보컬 음표가 없습니다.')
    return sorted(result)


def _ranges(value, tracks, words, mode):
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ValueError('독립 성부의 TXT 행 범위는 트랙별 목록이어야 합니다.')
    if mode != 'independent':
        if value:
            raise ValueError('TXT 행 범위는 독립 성부 방식에서만 지정하세요.')
        return {}, {index: list(range(len(words))) for index in tracks}
    if set(value) != {str(index) for index in tracks}:
        raise ValueError('독립 성부마다 선택한 트랙의 TXT 시작·끝 행을 지정하세요.')
    maximum = max(word['line'] for word in words)
    canonical, sources = {}, {}
    for index in tracks:
        bounds = value[str(index)]
        if not isinstance(bounds, (list, tuple)) or len(bounds) != 2:
            raise ValueError('TXT 행 범위는 [시작 행, 끝 행] 형식이어야 합니다.')
        first, stop = (_integer(number, 'TXT 행 번호') for number in bounds)
        if not 1 <= first <= stop <= maximum:
            raise ValueError('독립 성부의 TXT 행 범위가 원문 범위를 벗어났습니다.')
        selected = [position for position, word in enumerate(words)
                    if first <= word['line'] <= stop]
        if not selected:
            raise ValueError('독립 성부의 TXT 행 범위에 가사 단어가 없습니다.')
        canonical[str(index)] = [first, stop]
        sources[index] = selected
    return canonical, sources


def normalize_selection(document, words, selection=None, *, audio_offset=0.0,
                        input_hashes=()):
    """Return a canonical contract; persisted contracts are strictly revalidated.

    User input is ``track_indices``, ``mode`` and optional ``ranges``. Independent
    ranges use one-based inclusive TXT lines. All lane source indices are global,
    zero-based TXT token identities; ordering never depends on click order.
    """
    if not words:
        raise ValueError('선택 계약에 연결할 TXT 원문 단어가 없습니다.')
    if (not isinstance(audio_offset, (int, float)) or isinstance(audio_offset, bool)
            or not math.isfinite(audio_offset)):
        raise ValueError('WAV 원점은 유한한 초 단위 숫자여야 합니다.')
    if selection is not None and not isinstance(selection, dict):
        raise ValueError('보컬 트랙 선택 기록이 올바르지 않습니다.')
    raw = selection or {}
    saved = 'schema' in raw or 'signature' in raw
    if saved and (type(raw.get('schema')) is not int or raw['schema'] != SELECTION_SCHEMA):
        raise ValueError('지원하지 않는 보컬 트랙 선택 버전입니다. 입력을 다시 검사하세요.')
    allowed = {'track_indices', 'mode', 'ranges'}
    if not saved and not set(raw).issubset(allowed):
        raise ValueError('알 수 없는 보컬 트랙 선택 항목입니다.')
    mode = raw.get('mode', 'sequence')
    if not isinstance(mode, str) or mode not in _MODES:
        raise ValueError('지원하지 않는 보컬 트랙 처리 방식입니다.')
    inventory = document.inspect()
    available = {item['track_index'] for item in inventory['vocal_tracks']}
    tracks = _indices(raw.get('track_indices'), available)
    ranges, source_indices = _ranges(raw.get('ranges'), tracks, words, mode)
    # Resolve the actual references before starting acoustic work. This also
    # rejects shared physical groups, clipping and unsupported note ordering.
    records = document.target_notes(track_indices=tracks)
    if len({tuple(note['locator']) for note in records}) != len(records):
        raise ValueError('선택한 트랙에 같은 물리 음표가 중복 참조됩니다.')
    references = []
    for group in inventory['target_groups']:
        if group['track_index'] not in tracks:
            continue
        references.append({key: deepcopy(group.get(key)) for key in
                           ('track_index', 'group_id', 'ref_id', 'group_kind',
                            'group_path', 'reference_path', 'note_count')})
    # Paths are JSON arrays in both live and restored contracts.
    references = json.loads(json.dumps(references, ensure_ascii=False))
    groups, lanes = [], []
    all_words = list(range(len(words)))
    if mode in ('sequence', 'parallel'):
        groups.append(dict(flow_id='flow-1', mode=mode, track_indices=tracks,
                           source_word_indices=all_words, audio_offset=float(audio_offset)))
        lane_tracks = [tracks] if mode == 'sequence' else [[index] for index in tracks]
        for indices in lane_tracks:
            lane_id = 'flow-1:sequence' if mode == 'sequence' else f'flow-1:track-{indices[0]}'
            lanes.append(dict(lane_id=lane_id, flow_id='flow-1', mode=mode,
                              track_indices=indices, source_word_indices=all_words,
                              audio_offset=float(audio_offset)))
    else:
        for index in tracks:
            flow_id = f'flow-track-{index}'
            group = dict(flow_id=flow_id, mode=mode, track_indices=[index],
                         source_word_indices=source_indices[index],
                         audio_offset=float(audio_offset))
            groups.append(group)
            lanes.append(dict(group, lane_id=f'{flow_id}:track-{index}'))
    result = dict(schema=SELECTION_SCHEMA, mode=mode, track_indices=tracks, ranges=ranges,
                  alignment_groups=groups, lanes=lanes, references=references,
                  input_hashes=list(input_hashes), source_signature=_signature(words))
    result['signature'] = _signature(result)
    if saved and _canonical_json(raw) != _canonical_json(result):
        raise ValueError('보컬 트랙 선택의 입력·참조·가사 범위 또는 서명이 다릅니다. 입력을 다시 검사하세요.')
    return result


def performance_selection(document, summary, words, repeat_plan, sections=None):
    """Keep the inspected source contract and derive a lane for its sung occurrences."""
    selection = summary['selection']
    if repeat_plan is None and not (sections and sections['excluded_lines']):
        return selection
    if repeat_plan and (selection['mode'] != 'sequence' or not allows_observed_repeats(summary.get('lyrics_review'))):
        raise ValueError('확정 가사 또는 별도 성부 범위에 후렴 반복을 추가할 수 없습니다.')
    ranges = {}
    if selection['mode'] == 'independent':
        for track, (first, last) in selection['ranges'].items():
            selected = [word['line'] for word in words if first <= word['line'] <= last]
            if not selected:
                raise ValueError('선택한 독립 성부의 TXT 범위에 WAV에서 확인된 가사가 없습니다. 성부 범위를 확인하세요.')
            ranges[track] = [selected[0], selected[-1]]
    return normalize_selection(
        document, words, dict(mode=selection['mode'], track_indices=selection['track_indices'], ranges=ranges),
        audio_offset=summary['audio_offset'], input_hashes=summary['input_hashes'])
