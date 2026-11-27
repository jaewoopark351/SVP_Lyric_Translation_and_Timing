"""Match explicitly related vocal lanes without merging their physical notes."""

from copy import deepcopy

from .general_matching import match_words_to_notes
from .lyric_symbols import unassigned_note
from .sequence_overlap import resolve_sequence_overlap


MULTITRACK_POLICY = 'multi_track_flows_v1'


def note_context(note):
    """Symbols are local to one track and one resolved group occurrence."""
    return (note['track_index'], tuple(note['reference_path']),
            tuple(note['locator'][:-2]))


def _isolate_contexts(alignment, notes):
    """A whole ambiguous token remains unplaced, never a cross-track symbol."""
    for word, indices in list(alignment['word_spans'].items()):
        contexts = {note_context(notes[index]) for index in indices}
        if len(contexts) == 1:
            continue
        reason = ('단어 후보가 보컬 트랙 또는 그룹 참조 경계를 넘습니다. 새 성부에서의 '
                  '발음 조각을 확인할 근거가 없어 단어 전체를 UNKNOWN으로 보류하고 원래 가사를 유지합니다.')
        alignment['word_spans'].pop(word)
        alignment['unplaced'][word] = reason
        for index in indices:
            for name in ('assignments', 'continuations', 'lyric_fields'):
                alignment[name].pop(index, None)
            alignment['note_actions'][index] = unassigned_note(notes[index], reason)
            alignment['unknown'][index] = reason


def _shared_observation_review(alignment, mode):
    if mode == 'sequence':
        return
    reason = ('같은 WAV의 공통 단어 관측을 이 성부에 재사용했습니다. 성부별 발음 시작은 '
              '독립적으로 확인하지 않았으므로 실제 가창 대응은 UNKNOWN입니다.' if mode == 'parallel' else
              '공통 WAV에서 지정한 TXT 범위의 관측을 사용했습니다. 서로 다른 가사가 겹치는 '
              '성부별 발음 근거는 분리되지 않았으므로 실제 가창 대응은 UNKNOWN입니다.')
    for index, action in alignment['note_actions'].items():
        if action['action'] == 'UNASSIGNED_ORIGINAL':
            continue
        details = ' '.join(dict.fromkeys(value for value in (action.get('reason'), reason) if value))
        action.update(reason=details, review_status='NEEDS_REVIEW')
        alignment['unknown'][index] = details


def compose_tracks(lanes, selection_signature):
    """Build the global application ledger from disjoint local correspondences."""
    fields, unknown, actions = {}, {}, {}
    for lane in lanes:
        indices = lane['global_note_indices']
        source = lane['source_word_indices']
        alignment = lane['alignment']
        if len(indices) != len(set(indices)):
            raise ValueError('하나의 성부에 같은 음표가 중복됐습니다.')
        for local, action in alignment['note_actions'].items():
            if not isinstance(local, int) or isinstance(local, bool) or not 0 <= local < len(indices):
                raise ValueError('성부의 음표 대응 인덱스가 범위를 벗어났습니다.')
            global_index = indices[local]
            if global_index in actions:
                raise ValueError('여러 가사 성부가 같은 물리 음표를 소유할 수 없습니다.')
            global_action = deepcopy(action)
            word = action.get('word_index')
            if word is not None:
                if not isinstance(word, int) or isinstance(word, bool) or not 0 <= word < len(source):
                    raise ValueError('성부의 원문 대응 인덱스가 범위를 벗어났습니다.')
                global_action['word_index'] = source[word]
            owner = action.get('owner_note')
            if owner is not None:
                if not isinstance(owner, int) or isinstance(owner, bool) or not 0 <= owner < len(indices):
                    raise ValueError('성부의 기호 소유자가 음표 범위를 벗어났습니다.')
                global_action['owner_note'] = indices[owner]
            global_action.update(lane_id=lane['lane_id'], flow_id=lane['flow_id'],
                                 local_note_index=local)
            actions[global_index] = global_action
        for local, value in alignment['lyric_fields'].items():
            if local not in alignment['note_actions']:
                raise ValueError('성부의 가사 필드에 음표 행동이 없습니다.')
            fields[indices[local]] = value
        for local, value in alignment['unknown'].items():
            if local not in alignment['note_actions']:
                raise ValueError('성부의 UNKNOWN 기록에 음표 행동이 없습니다.')
            unknown[indices[local]] = value
    return dict(placement_policy=MULTITRACK_POLICY, selection_signature=selection_signature,
                lanes=deepcopy(lanes), lyric_fields=dict(sorted(fields.items())),
                unknown=dict(sorted(unknown.items())), note_actions=dict(sorted(actions.items())))


def match_tracks(words, aligned_words, notes, selection):
    """Return one source ledger per declared flow/lane and original note indices."""
    if len(words) != len(aligned_words):
        raise ValueError('음성 관측과 TXT 원문 단어 수가 다릅니다.')
    for index, (word, span) in enumerate(zip(words, aligned_words)):
        if span.get('word_index', index) != index or span.get('source', word['source']) != word['source']:
            raise ValueError('음성 관측의 원문 순서·반복이 TXT와 다릅니다.')
    if (not isinstance(selection, dict) or selection.get('schema') != 1
            or not selection.get('signature') or not selection.get('lanes')):
        raise ValueError('정규화한 보컬 트랙 선택이 필요합니다.')
    locators = [tuple(note['locator']) for note in notes]
    if len(locators) != len(set(locators)):
        raise ValueError('선택한 음표에 같은 물리 위치가 중복됐습니다.')
    expected_tracks = set(selection['track_indices'])
    if {note['track_index'] for note in notes} != expected_tracks:
        raise ValueError('선택 계약과 실제 보컬 음표의 트랙이 다릅니다.')
    lanes = []
    for contract in selection['lanes']:
        indices = [index for index, note in enumerate(notes)
                   if note['track_index'] in contract['track_indices']]
        if not indices:
            raise ValueError('선택한 보컬 성부에 음표가 없습니다.')
        source_indices = contract['source_word_indices']
        if contract['mode'] in ('sequence', 'parallel') and source_indices != list(range(len(words))):
            raise ValueError('공통 가사 성부의 원문 범위에 전체 가창 단어가 포함되어야 합니다.')
        if (not source_indices or source_indices != sorted(set(source_indices))
                or any(not isinstance(index, int) or isinstance(index, bool)
                       or not 0 <= index < len(words) for index in source_indices)):
            raise ValueError('선택한 성부의 원문 토큰 범위가 올바르지 않습니다.')
        local_words = [deepcopy(words[index]) for index in source_indices]
        local_spans = [dict(deepcopy(aligned_words[index]), word_index=local)
                       for local, index in enumerate(source_indices)]
        local_notes = [notes[index] for index in indices]
        alignment = match_words_to_notes(local_words, local_spans, local_notes,
                                         audio_offset=contract['audio_offset'])
        if contract['mode'] == 'sequence' and len(contract['track_indices']) > 1:
            alignment = resolve_sequence_overlap(local_words, local_spans, local_notes,
                                                 [note_context(note) for note in local_notes],
                                                 alignment, contract['audio_offset'])
        _isolate_contexts(alignment, local_notes)
        _shared_observation_review(alignment, contract['mode'])
        lanes.append(dict(lane_id=contract['lane_id'], flow_id=contract['flow_id'],
                          mode=contract['mode'], track_indices=list(contract['track_indices']),
                          global_note_indices=indices, source_word_indices=list(source_indices),
                          alignment=alignment))
    result = compose_tracks(lanes, selection['signature'])
    if set(result['note_actions']) != set(range(len(notes))):
        raise ValueError('선택한 모든 보컬 음표를 한 번씩 계수할 수 없습니다.')
    return result
