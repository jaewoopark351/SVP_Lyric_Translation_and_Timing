"""Verify lane source ledgers and physical lyric contexts independently."""

from collections import Counter
import unicodedata

from ..alignment.general_lyrics import source_syllable_parts
from ..alignment.multitrack import MULTITRACK_POLICY, compose_tracks, note_context
from .general_lyrics import verify_placement


def _source_contract(word, items):
    """Read exact historical source metadata without recomputing ownership."""
    parts, cuts, _ = source_syllable_parts(word['source'], len(items))
    source = unicodedata.normalize('NFC', word['source']).casefold()
    basis = items[0].get('basis')
    if not isinstance(basis, str) or any(item.get('basis') != basis for item in items):
        return parts, cuts
    # Only the two repeated tokens in the supplied DNA lyrics have historical
    # contracts here. Their saved spelling, exact source ranges and all note
    # ownership checks below still apply; current lexical bases get no fallback.
    if source == 'i-i' and len(items) == 1 and basis == 'ORTHOGRAPHIC_ESTIMATE':
        return [(0, 2, 'ii')], [0, 3]
    if (source == 'la-la-la-la-la' and len(items) == 5
            and basis in ('ORTHOGRAPHIC_ESTIMATE', 'ORIGINAL_SVP_PLUS_COUNT')):
        return [(0, 3, 'lal'), (3, 5, 'al'), (5, 7, 'al'), (7, 9, 'al'), (9, 10, 'a')], [0, 4, 7, 10, 13, 14]
    if len(parts) == len(items):
        return parts, cuts
    if source == 'dna':
        if len(items) == 1 and basis == 'ORTHOGRAPHIC_ESTIMATE':
            return [(0, 3, 'dna')], [0, len(word['source'])]
        if len(items) == 2 and basis == 'ORIGINAL_SVP_PLUS_COUNT':
            return [(0, 2, 'dn'), (2, 3, 'a')], [0, 2, len(word['source'])]
    if (source == 'dna가' and len(items) == 2
            and basis == 'HANGUL_MIXED_SCRIPT_ORTHOGRAPHY'):
        return [(0, 3, 'dna'), (3, 4, '가')], [0, 3, len(word['source'])]
    return parts, cuts


def _source_syllables(words, syllables):
    """Verify saved metadata against exact TXT positions and shared spelling rules."""
    if not isinstance(syllables, list) or not syllables:
        raise ValueError('성부의 원문 음절 근거 목록이 없습니다.')
    by_word = [[] for _ in words]
    previous = -1
    for syllable in syllables:
        word_index = syllable.get('word') if isinstance(syllable, dict) else None
        if (not isinstance(word_index, int) or isinstance(word_index, bool)
                or not 0 <= word_index < len(words) or word_index < previous):
            raise ValueError('음절 근거의 TXT 단어 인덱스 또는 순서가 올바르지 않습니다.')
        previous = word_index
        by_word[word_index].append(syllable)
    for word, items in zip(words, by_word):
        if not items:
            raise ValueError('성부의 TXT 원문 단어에 음절 근거가 없습니다.')
        parts, cuts = _source_contract(word, items)
        if len(parts) != len(items):
            raise ValueError('음절 근거의 분할 수가 원문 표기와 맞지 않습니다.')
        for part, (item, (_, _, spelling)) in enumerate(zip(items, parts)):
            exact_integers = {'part': part, 'line': word['line'], 'column': word['column'],
                              'source_start': cuts[part], 'source_end': cuts[part + 1]}
            if any(type(item.get(key)) is not int or item[key] != value
                   for key, value in exact_integers.items()):
                raise ValueError('음절 근거의 원문 위치·부분 문자열 범위가 실제 TXT와 다릅니다.')
            if (item.get('source') != word['source'] or item.get('spelling') != spelling
                    or item.get('source_text') != word['source'][cuts[part]:cuts[part + 1]]):
                raise ValueError('음절 근거의 원문·부분 문자열·발음 표기 후보가 실제 TXT와 다릅니다.')


def verify_tracks(words, bundle, notes, selection):
    """Reject missing/duplicate physical notes, stale lanes and boundary symbols."""
    if (bundle.get('placement_policy') != MULTITRACK_POLICY
            or bundle.get('selection_signature') != selection.get('signature')):
        raise ValueError('복수 트랙 배치의 정책 또는 선택 서명이 다릅니다.')
    contracts = selection.get('lanes', [])
    lanes = bundle.get('lanes', [])
    if not contracts or len(contracts) != len(lanes):
        raise ValueError('선택한 성부와 복수 트랙 대응표 개수가 다릅니다.')
    if len({lane['lane_id'] for lane in lanes}) != len(lanes):
        raise ValueError('복수 트랙 대응표의 성부 식별자가 중복됐습니다.')
    if (len({tuple(note['locator']) for note in notes}) != len(notes)
            or {note['track_index'] for note in notes} != set(selection['track_indices'])):
        raise ValueError('선택 계약과 실제 물리 음표·트랙이 다릅니다.')
    checks, source_counts, seen_notes = [], Counter(), set()
    for contract, lane in zip(contracts, lanes):
        for key in ('lane_id', 'flow_id', 'mode', 'track_indices', 'source_word_indices'):
            if lane.get(key) != contract.get(key):
                raise ValueError('저장된 성부·원문 범위가 선택 계약과 다릅니다.')
        indices = lane.get('global_note_indices')
        expected = [index for index, note in enumerate(notes)
                    if note['track_index'] in contract['track_indices']]
        if not expected or indices != expected or seen_notes.intersection(indices):
            raise ValueError('선택한 성부의 음표가 누락·중복됐거나 순서가 바뀌었습니다.')
        seen_notes.update(indices)
        sources = lane['source_word_indices']
        if contract['mode'] in ('sequence', 'parallel') and sources != list(range(len(words))):
            raise ValueError('공통 가사 성부의 원문 범위에 전체 가창 단어가 포함되어야 합니다.')
        if (not sources or any(not isinstance(index, int) or isinstance(index, bool)
                               or not 0 <= index < len(words) for index in sources)
                or sources != sorted(set(sources))):
            raise ValueError('성부의 원문 토큰 범위가 유효하지 않습니다.')
        local_words = [words[index] for index in sources]
        alignment = lane.get('alignment', {})
        if alignment.get('words') != local_words:
            raise ValueError('성부의 대응 원문과 실제 TXT의 위치·반복이 다릅니다.')
        _source_syllables(local_words, alignment.get('syllables'))
        local_notes = [notes[index] for index in indices]
        checked = verify_placement(local_words, alignment, local_notes,
                                   contexts=[note_context(note) for note in local_notes])
        for span in alignment.get('word_spans', {}).values():
            if len({note_context(local_notes[index]) for index in span}) != 1:
                raise ValueError('한 단어의 가사·기호 연결이 다른 트랙 또는 그룹 참조를 넘습니다.')
        for index, action in alignment['note_actions'].items():
            owner = action.get('owner_note')
            if owner is not None and note_context(local_notes[index]) != note_context(local_notes[owner]):
                raise ValueError('가사 기호가 다른 트랙 또는 그룹 참조의 음표를 소유자로 사용합니다.')
        source_counts.update(sources)
        checks.append(dict(lane_id=lane['lane_id'], flow_id=lane['flow_id'], **checked))
    if seen_notes != set(range(len(notes))):
        raise ValueError('복수 트랙 배치에서 계수되지 않은 기존 음표가 있습니다.')
    recomposed = compose_tracks(lanes, selection['signature'])
    for key in ('lyric_fields', 'unknown', 'note_actions'):
        if bundle.get(key) != recomposed[key]:
            raise ValueError('성부별 대응표와 전체 가사 적용 기록이 다릅니다.')
    if selection['mode'] == 'sequence' and any(count != 1 for count in source_counts.values()):
        raise ValueError('순차 분할에서 원문 토큰을 중복 소비했습니다.')
    return dict(placed_words=sum(check['placed_words'] for check in checks),
                unplaced_words=sum(check['unplaced_words'] for check in checks),
                source_tokens=len(words), lane_source_tokens=sum(source_counts.values()),
                intentional_reuses=sum(count - 1 for count in source_counts.values()),
                outside_source_words=[index for index in range(len(words)) if index not in source_counts],
                source_order='PASS', source_accounting='PASS', symbol_chains='PASS',
                pronunciation='NOT_VERIFIED', placement_policy=MULTITRACK_POLICY, lanes=checks)
