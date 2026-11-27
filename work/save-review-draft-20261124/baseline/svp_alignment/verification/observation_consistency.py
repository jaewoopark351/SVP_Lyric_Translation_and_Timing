"""Assess observed attacks against their unchanged score and source context."""

import math


OBSERVATION_POLICY = 'observed-note-consistency-v1'
ATTACK_MARGIN_S = .55
INTERIOR_REST_S = 3.
_OBSERVED_BASES = frozenset({'MODEL_CHARACTER_OBSERVATION', 'MODEL_SYLLABLE_OBSERVATION'})


def _number(value):
    return (float(value) if isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) else None)


def _index(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.isdecimal():
        return int(value)
    return None


def _contexts(alignment, notes):
    lanes = alignment.get('lanes')
    if isinstance(lanes, list):
        for lane in lanes:
            indices = lane['global_note_indices']
            yield (lane['alignment'], [notes[index] for index in indices], indices,
                   lane.get('source_word_indices'),
                   {'lane_id': lane['lane_id'], 'flow_id': lane['flow_id']}, lane.get('mode'))
    else:
        yield alignment, notes, list(range(len(notes))), None, {}, None


def _source_index(word, sources):
    return sources[word] if sources is not None else word


def _attack_issues(alignment, notes, indices, sources, context, diagnostics):
    issues = []
    syllables = alignment.get('syllables', [])
    actions = {_index(key): value for key, value in alignment.get('note_actions', {}).items()}
    continuations = {_index(key) for key in alignment.get('continuations', {})}
    for key, ids in alignment.get('assignments', {}).items():
        note_index = _index(key)
        if note_index is None or note_index >= len(notes):
            continue  # Structural validation owns malformed correspondence maps.
        action = actions.get(note_index, {})
        if note_index in continuations or action.get('action') == 'CONTINUE':
            continue
        note = notes[note_index]
        start, end = _number(note.get('start_s')), _number(note.get('end_s'))
        if start is None or end is None:
            continue
        for sid in ids:
            if type(sid) is not int or not 0 <= sid < len(syllables):
                continue
            item = syllables[sid]
            # Shared word windows never establish an internal syllable attack.
            if (item.get('alignment_unit') == 'word'
                    or item.get('boundary_basis') not in _OBSERVED_BASES):
                continue
            onset = _number(item.get('onset'))
            if onset is None:
                continue
            diagnostics['assessed_syllables'] += 1
            gap = max(0., start - onset, onset - end)
            diagnostics['max_outside_note_gap_s'] = max(diagnostics['max_outside_note_gap_s'], gap)
            if gap <= ATTACK_MARGIN_S + 1e-9:
                continue
            diagnostics['outside_note_count'] += 1
            if action.get('review_status') == 'USER_CONFIRMED':
                diagnostics['confirmed_outside_note_count'] += 1
                continue
            diagnostics['unconfirmed_outside_note_count'] += 1
            word = item['word']
            issues.append(dict(code='SYLLABLE_OUTSIDE_NOTE', **context,
                               word_index=_source_index(word, sources), source=item.get('source', ''),
                               syllable_id=sid, source_text=item.get('source_text', ''),
                               note_index=indices[note_index], onset_s=onset,
                               interval_start_s=start, interval_end_s=end, gap_s=round(gap, 6),
                               margin_s=ATTACK_MARGIN_S))
    return issues


def _interior_rests(notes):
    spans = [(start, end, index) for index, note in enumerate(notes)
             if (start := _number(note.get('start_s'))) is not None
             and (end := _number(note.get('end_s'))) is not None and start < end]
    spans.sort()
    if not spans:
        return
    previous_end, previous_index = spans[0][1:]
    for start, end, index in spans[1:]:
        # Use the union of overlapping notes: a second simultaneous voice is
        # score support, not an internal rest in the selected flow.
        if start - previous_end >= INTERIOR_REST_S - 1e-9:
            yield previous_end, start, previous_index, index
        if end > previous_end:
            previous_end, previous_index = end, index


def _rest_issues(alignment, notes, indices, sources, context, diagnostics):
    heads = {}
    for item in alignment.get('syllables', []):
        word = _index(item.get('word'))
        if word is None or item.get('part') != 0:
            continue
        onset = _number(item.get('word_start'))
        if onset is not None:
            heads[word] = (onset, item.get('source', ''))
    diagnostics['assessed_word_heads'] += len(heads)
    issues = []
    for start, end, before, after in _interior_rests(notes):
        inside = [(word, onset, source) for word, (onset, source) in sorted(heads.items())
                  if start + ATTACK_MARGIN_S + 1e-9 < onset < end - ATTACK_MARGIN_S - 1e-9]
        diagnostics['word_heads_inside_rests'] += len(inside)
        runs = []
        for item in inside:
            if (not runs or _source_index(item[0], sources)
                    != _source_index(runs[-1][-1][0], sources) + 1):
                runs.append([])
            runs[-1].append(item)
        for run in runs:
            if len(run) < 2:
                continue
            diagnostics['interior_rest_run_count'] += 1
            issues.append(dict(code='WORD_HEADS_IN_SCORE_REST', **context,
                               word_indices=[_source_index(word, sources) for word, _, _ in run],
                               sources=[source for _, _, source in run],
                               onsets_s=[onset for _, onset, _ in run],
                               interval_start_s=start, interval_end_s=end,
                               score_rest_duration_s=round(end - start, 6),
                               note_before_index=indices[before], note_after_index=indices[after],
                               margin_s=ATTACK_MARGIN_S))
    return issues


def _parallel_rest_issues(contexts, notes, diagnostics):
    """Inspect shared observations once against all score support in a flow."""
    indices = sorted({index for _, _, selected, _, _, _ in contexts for index in selected})
    heads = {}
    lane_ids = []
    for local, _, _, sources, context, _ in contexts:
        lane_ids.append(context['lane_id'])
        for item in local.get('syllables', []):
            word = _index(item.get('word'))
            onset = _number(item.get('word_start'))
            if word is None or item.get('part') != 0 or onset is None:
                continue
            source = _source_index(word, sources)
            # Parallel lanes reuse the same source/WAV observations. Project
            # their identity once; do not count the common heads per voice.
            heads.setdefault(source, dict(word=source, part=0, word_start=onset,
                                          source=item.get('source', '')))
    context = dict(flow_id=contexts[0][4]['flow_id'], lane_ids=lane_ids)
    return _rest_issues(dict(syllables=list(heads.values())), [notes[index] for index in indices],
                        indices, None, context, diagnostics)


def assessment(alignment, notes):
    """Return review blockers without changing text, observations or note timing.

    This detects contradictions with the selected score, not actual phonetic
    correctness. Long words, sparse CTC endings and melisma duration alone never
    block publication. Lane-local attacks retain global source identities.
    Shared parallel word heads are checked once against their combined score.
    """
    diagnostics = dict(assessed_syllables=0, outside_note_count=0,
                       unconfirmed_outside_note_count=0, confirmed_outside_note_count=0,
                       max_outside_note_gap_s=0., assessed_word_heads=0,
                       word_heads_inside_rests=0, interior_rest_run_count=0)
    issues = []
    parallel = {}
    for entry in _contexts(alignment, notes):
        local, selected, indices, sources, context, mode = entry
        issues.extend(_attack_issues(local, selected, indices, sources, context, diagnostics))
        if mode == 'parallel':
            parallel.setdefault(context['flow_id'], []).append(entry)
        else:
            issues.extend(_rest_issues(local, selected, indices, sources, context, diagnostics))
    for contexts in parallel.values():
        issues.extend(_parallel_rest_issues(contexts, notes, diagnostics))
    diagnostics['max_outside_note_gap_s'] = round(diagnostics['max_outside_note_gap_s'], 6)
    observed = diagnostics['assessed_syllables'] or diagnostics['assessed_word_heads']
    status = 'BLOCKING' if issues else 'PASS' if observed else 'NOT_ASSESSED'
    return dict(policy=OBSERVATION_POLICY, status=status,
                blocking_issues=issues, diagnostics=diagnostics)
