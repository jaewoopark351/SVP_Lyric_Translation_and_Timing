"""Plan and judge conservative source-preserving local acoustic recovery."""

import json
import math

from svp_alignment.verification.observation_consistency import assessment


RECOVERY_POLICY = 'score-bounded-suspect-ctc-recovery-v1'
WINDOW_MARGIN_S = .20
MAX_ATTEMPTS = 4
MAX_TOTAL_DURATION_S = 60.
_OWNERSHIP = ('action', 'word_index', 'syllable_ids', 'owner_note', 'representation',
              'source_start', 'source_end', 'source_text', 'text')
_SOURCE = ('source', 'word_index', 'line', 'column', 'normalized', 'normalization_units')


def _bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')


def _get(mapping, index, default=None):
    return mapping.get(index, mapping.get(str(index), default))


def _context(note):
    return (note.get('track_index'), tuple(note.get('reference_path', ())),
            tuple(note.get('locator', ())[:-2]))


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _coverage(alignment, note_count, word_count):
    placed = word_count - len(alignment.get('unplaced', {}))
    assigned = sum(action.get('action') != 'UNASSIGNED_ORIGINAL'
                   for action in alignment.get('note_actions', {}).values())
    return (word_count > 0 and note_count > 0 and placed * 100 >= word_count * 95
            and assigned * 100 >= note_count * 95)


def _anchor(index, observed, alignment, notes, audio_offset):
    span = _get(alignment.get('word_spans', {}), index)
    if not span or span != list(range(span[0], span[-1] + 1)):
        return None
    if any(type(i) is not int or not 0 <= i < len(notes) for i in span):
        return None
    action = _get(alignment.get('note_actions', {}), span[0], {})
    onset = observed[index].get('start')
    if (action.get('action') != 'WORD_START' or action.get('word_index') != index
            or not _number(onset) or not observed[index].get('chars')
            or abs(notes[span[0]]['start_s'] - onset - audio_offset) > .55):
        return None
    return span


def plan_recoveries(words, observed, alignment, notes, *, audio_offset=0.0, duration=None):
    """Use existing line identity and two neighboring heads, never add lyrics."""
    if (not _number(audio_offset) or len(words) != len(observed) or alignment.get('lanes')
            or not _coverage(alignment, len(notes), len(words))):
        return []
    triggers = {int(index) for index in alignment.get('unplaced', {})}
    for issue in assessment(alignment, notes)['blocking_issues']:
        if issue['code'] == 'WORD_HEADS_IN_SCORE_REST':
            triggers.update(issue['word_indices'])
    line_ids = {words[index].get('line') for index in triggers if 0 <= index < len(words)}
    plans = []
    for line_id in sorted(line_ids, key=lambda value: str(value)):
        indices = [i for i, word in enumerate(words) if word.get('line') == line_id]
        if not indices or indices != list(range(indices[0], indices[-1] + 1)):
            continue
        previous, following = indices[0] - 1, indices[-1] + 1
        if previous < 0 or following >= len(words):
            continue
        left = _anchor(previous, observed, alignment, notes, audio_offset)
        right = _anchor(following, observed, alignment, notes, audio_offset)
        supported = [_anchor(i, observed, alignment, notes, audio_offset) for i in indices]
        if not left or not right or not any(supported):
            continue
        first, stop = left[-1] + 1, right[0]
        if not 0 <= first < stop <= len(notes):
            continue
        selected = [notes[i] for i in [*left, *range(first, stop), *right]]
        if len({_context(note) for note in selected}) != 1:
            continue
        if any(notes[i]['start_s'] - notes[i - 1]['end_s'] >= 3.
               for i in range(first + 1, stop)):
            continue
        start = max(0., notes[first]['start_s'] - audio_offset - WINDOW_MARGIN_S)
        end = notes[stop - 1]['end_s'] - audio_offset + WINDOW_MARGIN_S
        if _number(duration):
            end = min(end, duration)
        if start >= end or end - start > MAX_TOTAL_DURATION_S:
            continue
        suspects = [i for i in indices if _get(alignment.get('unplaced', {}), i) is not None
                    or any(char['start'] < start or char['end'] > end
                           for char in observed[i].get('chars', []))]
        if not suspects or any(not observed[i].get('chars') for i in suspects):
            continue
        plans.append(dict(line=line_id, source_indices=indices, suspect_indices=suspects,
                          first_note=first, stop_note=stop, previous_anchor=previous,
                          following_anchor=following, previous_span=list(left), following_span=list(right),
                          window=dict(start_s=start, end_s=end), audio_offset=audio_offset,
                          audio_duration=duration))
    return plans


def _scores(observed, indices):
    values = [char.get('p') for i in sorted(indices) for char in observed[i].get('chars', [])]
    if not values or any(not _number(value) or not 0 <= value <= 1 for value in values):
        return None
    return sum(values) / len(values)


def evaluate_recovery(plan, before_words, candidate_words, before_alignment,
                      candidate_alignment, notes):
    """Accept actual new measurements only when unaffected evidence stays exact."""
    reasons = []
    suspects = set(plan['suspect_indices'])
    if len(before_words) != len(candidate_words):
        return dict(accepted=False, reasons=['source_count_changed'])
    previous_end = 0.
    for i, (before, after) in enumerate(zip(before_words, candidate_words)):
        if any(before.get(key) != after.get(key) for key in _SOURCE):
            reasons.append('source_identity_changed')
        if i not in suspects and _bytes(before) != _bytes(after):
            reasons.append('outside_observation_changed')
        chars = after.get('chars', [])
        before_chars = before.get('chars', [])
        if (''.join(c.get('char', '') for c in before_chars) != before.get('normalized', '')
                or ''.join(c.get('char', '') for c in chars) != after.get('normalized', '')
                or [c.get('char') for c in before_chars] != [c.get('char') for c in chars]):
            reasons.append('normalized_character_path_changed')
        for char in chars:
            start, end = char.get('start'), char.get('end')
            if (not _number(start) or not _number(end) or not previous_end <= start < end
                    or (_number(plan.get('audio_duration')) and end > plan['audio_duration'])):
                reasons.append('character_order_or_range_changed')
                break
            previous_end = end
        if i in suspects and any(not plan['window']['start_s'] <= c['start'] < c['end']
                                 <= plan['window']['end_s'] for c in chars):
            reasons.append('local_observation_outside_window')
    first, stop = plan['first_note'], plan['stop_note']
    for index in range(len(notes)):
        old = _get(before_alignment.get('note_actions', {}), index, {})
        new = _get(candidate_alignment.get('note_actions', {}), index, {})
        preserved_owner = any(action.get('word_index') is not None
                              and action.get('word_index') not in suspects for action in (old, new))
        if first <= index < stop and not preserved_owner:
            continue
        if any(old.get(key) != new.get(key) for key in _OWNERSHIP):
            reasons.append('outside_note_ownership_changed')
            break
    for key, span_key in (('previous_anchor', 'previous_span'), ('following_anchor', 'following_span')):
        if _get(candidate_alignment.get('word_spans', {}), plan[key]) != plan[span_key]:
            reasons.append('anchor_span_changed')
    before_missing = {int(i) for i in before_alignment.get('unplaced', {})}
    after_missing = {int(i) for i in candidate_alignment.get('unplaced', {})}
    if len(after_missing) > len(before_missing) or suspects & after_missing:
        reasons.append('source_placement_not_recovered')
    before_assigned = sum(len(ids) for ids in before_alignment.get('assignments', {}).values())
    after_assigned = sum(len(ids) for ids in candidate_alignment.get('assignments', {}).values())
    if after_assigned < before_assigned:
        reasons.append('syllable_coverage_decreased')
    before_issues = assessment(before_alignment, notes)['blocking_issues']
    after_issues = assessment(candidate_alignment, notes)['blocking_issues']
    if len(after_missing) >= len(before_missing) and len(after_issues) >= len(before_issues):
        reasons.append('structural_placement_not_improved')
    if any(_bytes(issue) not in {_bytes(old) for old in before_issues} for issue in after_issues):
        reasons.append('new_observation_contradiction')
    if any(suspects & set(issue.get('word_indices', [issue.get('word_index')])) for issue in after_issues):
        reasons.append('target_observation_contradiction_remains')
    old_score, new_score = _scores(before_words, suspects), _scores(candidate_words, suspects)
    if old_score is None or new_score is None or new_score <= old_score + 1e-12:
        reasons.append('character_score_not_improved')
    return dict(accepted=not reasons, reasons=list(dict.fromkeys(reasons)),
                old_character_mean=old_score, new_character_mean=new_score,
                score_meaning='CTC character model scores, not pronunciation probabilities',
                assigned_syllables_before=before_assigned, assigned_syllables_after=after_assigned)
