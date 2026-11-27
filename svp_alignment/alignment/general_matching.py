"""Own contiguous word/note groups and jointly choose syllables and sustains."""

import math
from array import array
from statistics import median

from .general_lyrics import syllable_evidence
from .lyric_symbols import render_word_group, unassigned_note


PLACEMENT_POLICY = 'word_note_groups_v1'
OBSERVED_ATTACK_TOLERANCE_SECONDS = .55
PACKED_ATTACK_MARGIN_SECONDS = .18


def _head_cost(item, note):
    start, end = item['word_start'], item['word_end']
    if start is None or end is None:
        return math.inf
    distance = abs(float(note['start_s']) - start)
    gap = max(0., float(note['start_s']) - end, start - float(note['end_s']))
    # This is a search/uncertainty bound, never a correction to observed time.
    if distance > OBSERVED_ATTACK_TOLERANCE_SECONDS or gap > .35:
        return math.inf
    return distance / .18 + gap / .18


def _word_heads(by_word, syllables, notes):
    """Choose consecutive heads together with their owned syllable layouts.

    Open states own the preceding word's head; its layout is scored when the
    next head is chosen. Skipping a token closes that dependency at the raw
    observation barrier, so later words cannot extend through the skipped one.
    Closed prefix states allow unused score notes without retaining all paths.
    """
    closed = [(0., None)] * (len(notes) + 1)
    opened = {}

    def finish(word, lead, stop, consecutive):
        group, _ = _word_group(word, lead, stop, by_word, syllables, notes, consecutive)
        layout, cost = _syllable_layout(by_word[word], group, syllables, notes)
        if not layout or not math.isfinite(cost):
            return group[-1] + 1, math.inf
        # Continuation fees only break ties inside a chosen word layout. They
        # are not evidence against observing the word and must not make an
        # admissible head more expensive than skipping its whole source token.
        sustain_fee = .12 * sum(not selection for selection in layout)
        return group[-1] + 1, cost - sustain_fee

    for word, ids in enumerate(by_word):
        current = {}
        item = syllables[ids[0]]
        for lead, note in enumerate(notes):
            head_cost = _head_cost(item, note)
            if not math.isfinite(head_cost):
                continue
            best_cost, best_path = closed[lead]
            for previous_lead, (cost, path) in opened.items():
                if previous_lead >= lead:
                    continue
                _, layout_cost = finish(word - 1, previous_lead, lead, True)
                if cost + layout_cost < best_cost:
                    best_cost, best_path = cost + layout_cost, path
            current[lead] = (best_cost + head_cost, (word, lead, best_path))

        # A genuinely compressed word remains eligible even if its syllable
        # count exceeds the available notes. This allowance prevents unavoidable
        # compression alone from forcing a skip; layout differences still count.
        skip_cost = 3. + 1.4 * (len(ids) - 1)
        following_closed = [(cost + skip_cost, path) for cost, path in closed]
        for lead, (cost, path) in opened.items():
            stop, layout_cost = finish(word - 1, lead, len(notes), False)
            candidate = cost + layout_cost + skip_cost
            if candidate < following_closed[stop][0]:
                following_closed[stop] = candidate, path
        for stop in range(1, len(following_closed)):
            if following_closed[stop - 1][0] < following_closed[stop][0]:
                following_closed[stop] = following_closed[stop - 1]
        closed, opened = following_closed, current

    best_cost, path = closed[-1]
    for lead, (cost, candidate_path) in opened.items():
        _, layout_cost = finish(len(by_word) - 1, lead, len(notes), False)
        if cost + layout_cost < best_cost:
            best_cost, path = cost + layout_cost, candidate_path
    heads = {}
    while path is not None:
        word, lead, path = path
        heads[word] = lead
    return _extend_phrase_heads(by_word, syllables, notes, dict(sorted(heads.items())))


def _score_rest(notes, index):
    previous, note = notes[index - 1], notes[index]
    gap = max(0., float(note['start_s']) - float(previous['end_s']))
    threshold = max(.18, min(.45, (float(previous['end_s']) - float(previous['start_s'])) * .6))
    return gap > threshold


def _rest_attack_candidate(ids, syllables, previous, note):
    observed = [syllables[index] for index in ids[1:]
                if syllables[index].get('boundary_basis') in
                ('MODEL_CHARACTER_OBSERVATION', 'MODEL_SYLLABLE_OBSERVATION')]
    if not observed:
        # Word-only evidence can suggest score-order attacks, always for review.
        return True
    return any(item['onset'] >= float(previous['end_s'])
               and abs(item['onset'] - float(note['start_s'])) <= .55
               for item in observed)


def _note_context(note):
    return (note.get('track_index'), tuple(note.get('reference_path', ())),
            tuple(note.get('locator', ())[:-2]))


def _word_group(word, lead, stop, by_word, syllables, notes, consecutive):
    """Reserve one contiguous score run using the same bounds as head scoring."""
    item = syllables[by_word[word][0]]
    start, end = item['word_start'], item['word_end']
    following = syllables[by_word[word + 1][0]] if word + 1 < len(by_word) else None
    next_start = following['word_start'] if following else None
    # Only the chosen head of the immediately following observed source token
    # can replace its noisy model onset as score ownership boundary.
    has_next = next_start is not None and next_start > start
    boundary = (float(notes[stop]['start_s']) if consecutive and has_next and stop < len(notes)
                else next_start if has_next else end)
    duration_scale = median(max(.02, float(note['end_s']) - float(note['start_s']))
                            for note in notes[lead:min(stop, lead + 8)])
    tail_budget = max(.5, min(1.5, 3 * duration_scale))
    group, rejected, attacks_required = [lead], {}, 1
    for index in range(lead + 1, stop):
        onset = float(notes[index]['start_s'])
        if onset >= boundary:
            rejected[index] = '다음 원문 토큰 시작 또는 미확인 토큰 경계를 넘어 지속음을 제안하지 않습니다.'
            break
        if (consecutive and has_next and onset >= next_start
                and _note_context(notes[index]) != _note_context(notes[lead])):
            rejected[index] = '모델 단어 경계를 넘어 제안하는 음표 구간을 다른 트랙·그룹 참조로 확장하지 않습니다.'
            break
        if _score_rest(notes, index):
            attacks_required += 1
            if (onset > end or attacks_required > len(by_word[word])
                    or not _rest_attack_candidate(by_word[word], syllables, notes[index - 1], notes[index])):
                rejected[index] = '악보의 공백 이후에는 앞 발음이 계속된다는 관측이 없어 원문을 유지합니다.'
                break
        if onset > end and (not has_next or onset - end > tail_budget):
            rejected[index] = '문자 관측 종료는 발음 종료가 아니지만, 추가 발음 근거가 없는 긴 꼬리 구간은 보류합니다.'
            break
        group.append(index)
    return group, rejected


def _word_groups(by_word, syllables, notes, heads):
    """Reserve contiguous groups, retaining skipped-token observation barriers."""
    groups, rejected = {}, {}
    ordered = list(heads)
    for position, word in enumerate(ordered):
        following = ordered[position + 1] if position + 1 < len(ordered) else None
        stop = heads[following] if following is not None else len(notes)
        group, excluded = _word_group(word, heads[word], stop, by_word, syllables, notes,
                                      following == word + 1)
        groups[word] = group
        rejected.update(excluded)
    return groups, rejected


def _extend_phrase_heads(by_word, syllables, notes, heads):
    """Recover one unowned phrase note containing a measured line-first onset.

    This only selects ownership. Source observations and note dictionaries are
    read-only; existing costs, other word heads and groups remain unchanged.
    """
    heads = dict(heads)
    groups, _ = _word_groups(by_word, syllables, notes, heads)
    for word in sorted(heads):
        lead = heads[word]
        previous = lead - 1
        if previous <= 0 or word not in groups:
            continue
        item = syllables[by_word[word][0]]
        if (item.get('column') != 1 or item.get('alignment_unit') == 'word'
                or item.get('boundary_basis') not in
                ('MODEL_CHARACTER_OBSERVATION', 'MODEL_SYLLABLE_OBSERVATION')):
            continue
        if previous in heads.values() or any(previous in group for group in groups.values()):
            continue
        earlier, current = notes[previous], notes[lead]
        onset = item['word_start']
        if (onset is None or not math.isfinite(onset)
                or not float(earlier['start_s']) <= onset < float(earlier['end_s'])
                or not _score_rest(notes, previous)
                or _note_context(earlier) != _note_context(current)
                or float(earlier['end_s']) > float(current['start_s']) + 1e-9):
            continue
        candidate = dict(heads)
        candidate[word] = previous
        changed_groups, _ = _word_groups(by_word, syllables, notes, candidate)
        if (changed_groups[word] != [previous] + groups[word]
                or any(changed_groups[other] != group for other, group in groups.items()
                       if other != word)):
            continue
        old_layout, _ = _syllable_layout(by_word[word], groups[word], syllables, notes)
        layout, cost = _syllable_layout(by_word[word], changed_groups[word], syllables, notes)
        if old_layout and layout and math.isfinite(cost):
            heads, groups = candidate, changed_groups
    return heads


def _attack_cost(item, note, part, count, position, note_count, *, packed=False,
                 packed_position=0, packed_count=1):
    if item.get('boundary_basis') in ('MODEL_CHARACTER_OBSERVATION', 'MODEL_SYLLABLE_OBSERVATION'):
        start, end = float(note['start_s']), float(note['end_s'])
        if packed:
            # A measured later syllable may share a pitched note. Test its
            # actual note interval. Evenly spaced positions are a layout cost
            # prior only; they never replace measured onsets or note fields.
            gap = max(0., start - item['onset'], item['onset'] - end)
            tolerance = (OBSERVED_ATTACK_TOLERANCE_SECONDS if part == 0
                         else PACKED_ATTACK_MARGIN_SECONDS)
            if gap > tolerance:
                return math.inf
            candidate = start + (end - start) * packed_position / packed_count
            distance = abs(candidate - item['onset'])
        else:
            distance = abs(start - item['onset'])
            tolerance = OBSERVED_ATTACK_TOLERANCE_SECONDS
        if not packed and distance > tolerance:
            return math.inf
        return 0. if part == 0 else distance / .18
    if part == 0:
        return 0.
    # Without character boundaries, use score order only as a candidate prior.
    # No estimated timestamp or probability is manufactured or returned.
    rank = part * note_count / count
    return abs(position - rank) * .3


def _syllable_layout(ids, group, syllables, notes):
    """A note can start 1+ syllables or continue the previous syllable."""
    count = len(ids)
    if (count + 1) ** 2 * (len(group) + 1) > 10_000_000:
        raise ValueError('한 단어의 음절·음표 구간 후보가 너무 많습니다. 입력 가사 토큰을 확인하세요.')
    width = count + 1
    trace = array('i', [-1]) * ((len(group) + 1) * width)
    previous = [0.] + [math.inf] * count
    for position, note_index in enumerate(group):
        current = [math.inf] * width
        for consumed, cost in enumerate(previous):
            if not math.isfinite(cost):
                continue
            # A broad CTC word window is not evidence that a vowel survives a
            # score rest. A post-rest note needs a new syllable attack candidate.
            rest = position > 0 and _score_rest(notes, note_index)
            choices = [(consumed, cost + .12)] if consumed and not rest else []
            for amount in range(1, count - consumed + 1):
                selection = tuple(ids[consumed:consumed + amount])
                # A compressed fragment still owns every observed syllable.
                # Ignoring its later onsets lets compression hide genuine
                # boundary disagreements. Word-only windows remain one shared
                # constraint and never become invented internal timestamps.
                attack = sum(_attack_cost(syllables[syllable], notes[note_index],
                                          consumed + offset, count, position, len(group),
                                          packed=amount > 1, packed_position=offset,
                                          packed_count=amount)
                             for offset, syllable in enumerate(selection)
                             if offset == 0 or syllables[syllable].get('boundary_basis') in
                             ('MODEL_CHARACTER_OBSERVATION', 'MODEL_SYLLABLE_OBSERVATION'))
                choices.append((consumed + amount, cost + attack + 1.4 * (amount - 1)))
            for target, candidate in choices:
                if candidate < current[target]:
                    current[target] = candidate
                    trace[(position + 1) * width + target] = consumed
        previous = current
    if not math.isfinite(previous[count]):
        return [], math.inf
    layout = [()] * len(group)
    consumed = count
    for position in range(len(group), 0, -1):
        before = trace[position * width + consumed]
        layout[position - 1] = tuple(ids[before:consumed])
        consumed = before
    return layout, previous[count]


def _review_reason(item, note, compressed=False):
    reasons = [item['reason']] if item['reason'] else []
    if item['p'] is not None and item['p'] < .55:
        reasons.append('CTC 평균 점수가 0.55 미만입니다. 점수는 발음 정확도의 확률이 아닙니다.')
    if abs(item['word_start'] - float(note['start_s'])) > .5 and item['part'] == 0:
        reasons.append('모델 후보와 기존 음표 시작의 차이가 0.5초를 넘습니다.')
    if compressed:
        reasons.append('추정한 여러 음절을 기존 음표에 압축했습니다. 원문 조각의 실제 가창·발음을 확인해야 합니다.')
    return ' '.join(dict.fromkeys(reasons))


def match_words_to_notes(words, aligned_words, notes, audio_offset=0.0, *, repeated_heads=None):
    """Return lyrics-only proposals with explicit token and syllable ownership."""
    if not notes:
        raise ValueError('선택한 보컬 그룹에 음표가 없습니다.')
    if any(note['start_s'] > note['end_s'] or not math.isfinite(note['start_s'])
           or not math.isfinite(note['end_s']) for note in notes):
        raise ValueError('SVP 음표 시각이 유효하지 않습니다.')
    if any(left['start_s'] > right['start_s'] for left, right in zip(notes, notes[1:])):
        raise ValueError('보컬 음표는 시간 순서로 전달해야 합니다.')
    syllables = syllable_evidence(words, aligned_words, notes, audio_offset)
    if (len(syllables) + 1) * (len(notes) + 1) > 10_000_000:
        raise ValueError('가사·음표 대응 후보가 너무 많습니다. 처리할 보컬 트랙이나 곡 구간을 나누세요.')
    by_word = [[] for _ in words]
    for index, item in enumerate(syllables):
        by_word[item['word']].append(index)
    if repeated_heads is None:
        heads = _word_heads(by_word, syllables, notes)
    else:
        if (len(repeated_heads) != len(words) or list(repeated_heads) != sorted(set(repeated_heads))
                or any(type(note) is not int or not 0 <= note < len(notes) for note in repeated_heads)):
            raise ValueError('반복 구절의 단어 시작과 실제 음표 순서가 다릅니다.')
        heads = {word: note for word, note in enumerate(repeated_heads)
                 if math.isfinite(_head_cost(syllables[by_word[word][0]], notes[note]))}
    groups, rejected = _word_groups(by_word, syllables, notes, heads)
    layouts, infeasible = {}, {}
    for word, group in list(groups.items()):
        layout, cost = _syllable_layout(by_word[word], group, syllables, notes)
        if not layout or not math.isfinite(cost):
            reason = '관측된 내부 음절을 기존 음표 구간에 안전하게 배치할 수 없어 단어 전체를 보류합니다.'
            infeasible[word] = reason
            groups.pop(word)
            rejected.update({index: reason for index in group})
        else:
            layouts[word] = layout
    assignments, continuations, unknown, unplaced, lyric_fields, actions = {}, {}, {}, {}, {}, {}
    for word, ids in enumerate(by_word):
        if word in groups:
            continue
        item = syllables[ids[0]]
        if item['word_start'] is not None and (item['word_start'] > notes[-1]['end_s'] + .55
                                              or item['word_end'] < notes[0]['start_s'] - .55):
            reason = '모델 단어 관측이 선택한 보컬 음표 범위 밖입니다. 입력 적용 범위·모델 오정렬을 확인해야 합니다.'
        elif item['word_start'] is not None:
            reason = infeasible.get(word, '단어 시작 또는 관측된 내부 음절과 안전하게 대응하는 기존 음표가 없거나 다른 원문 토큰과 충돌합니다.')
            reason = ' '.join(value for value in (item['reason'], reason) if value)
        else:
            reason = item['reason'] or '단어 시작과 안전하게 대응하는 기존 음표가 없거나 다른 원문 토큰과 충돌합니다.'
        unplaced[word] = reason
    for word, group in groups.items():
        layout = layouts[word]
        compressed = any(len(selection) > 1 for selection in layout)
        attacks = {note: list(selection) for note, selection in zip(group, layout) if selection}
        reasons = {note: _review_reason(syllables[ids[0]], notes[note], compressed)
                   for note, ids in attacks.items()}
        item = syllables[by_word[word][0]]
        chosen_cost = _head_cost(item, notes[group[0]])
        ambiguous = any(index != group[0] and _head_cost(item, note) <= chosen_cost + .25
                        for index, note in enumerate(notes))
        ambiguity_reason = ('단어 시작과 비슷한 비용의 다른 음표 후보가 있습니다. '
                            '원문 순서를 유지해 제안했으며 실제 발음 확인이 필요합니다.') if ambiguous else ''
        following = groups.get(word + 1)
        if following:
            observed = syllables[by_word[word + 1][0]]['word_start']
            if observed is not None and any(float(notes[index]['start_s']) >= observed for index in group):
                ambiguity_reason += (' 모델의 다음 단어 시작과 선택한 음표 경계가 다릅니다. '
                                     '음절 압축 비용과 원문 순서로 음표 소유 범위를 제안했으며 실제 발음 확인이 필요합니다.')
        if any(_score_rest(notes, index) for index in group[1:]):
            ambiguity_reason += (' 악보의 공백 다음에는 지속음 대신 새 음절 후보를 배치했습니다. '
                                 '공백 전후의 실제 발음 대응은 확인이 필요합니다.')
        rendered = render_word_group(words, syllables, word, group, attacks,
                                     reason=ambiguity_reason, reasons=reasons)
        assignments.update(rendered['assignments'])
        continuations.update(rendered['continuations'])
        lyric_fields.update(rendered['lyric_fields'])
        actions.update(rendered['note_actions'])
        unknown.update(rendered['unknown'])
    for index, note in enumerate(notes):
        if index in actions:
            # A lead may have gained a sustain reason after its action was built.
            if index in unknown:
                actions[index].update(reason=unknown[index], review_status='NEEDS_REVIEW')
            continue
        reason = rejected.get(index, 'TXT와 안전하게 대응하지 못해 원래 가사·시각을 유지합니다.')
        unknown[index] = reason
        actions[index] = unassigned_note(note, reason)
    return dict(words=words, syllables=syllables, assignments=dict(sorted(assignments.items())),
                continuations=dict(sorted(continuations.items())), unknown=unknown, unplaced=unplaced,
                lyric_fields=lyric_fields, placement_policy=PLACEMENT_POLICY,
                note_actions=actions, word_spans=groups)
