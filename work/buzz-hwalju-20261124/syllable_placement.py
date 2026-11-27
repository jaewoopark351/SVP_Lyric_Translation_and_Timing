"""Choose monotone syllable attacks among existing notes of one reviewed phrase."""

import numpy as np


def assign_syllables(notes, syllables):
    """Return one distinct note for every written syllable; extra notes sustain."""
    count, note_count = len(syllables), len(notes)
    if not 0 < count <= note_count:
        raise ValueError('A reviewed phrase must have enough existing notes.')
    costs = np.full((count, note_count), np.inf)
    parents = np.full((count, note_count), -1, dtype=int)
    for syllable_index, syllable in enumerate(syllables):
        for note_index in range(syllable_index, note_count - count + syllable_index + 1):
            note = notes[note_index]
            distance = abs(note['start_s'] - syllable['onset'])
            local_cost = (distance / .12) ** 2
            if syllable_index == 0:
                if note_index == 0:
                    costs[0, 0] = local_cost
                continue
            candidates = costs[syllable_index - 1, :note_index]
            previous = int(np.argmin(candidates))
            if not np.isfinite(candidates[previous]):
                continue
            # A separate articulation following a substantial score rest must
            # own its own attack rather than silently extend an earlier word.
            crossed_rests = sum(
                notes[k]['start_s'] - notes[k - 1]['end_s'] > .45
                for k in range(previous + 1, note_index))
            costs[syllable_index, note_index] = candidates[previous] + local_cost + 400 * crossed_rests
            parents[syllable_index, note_index] = previous
    final_costs = costs[-1].copy()
    for index in range(note_count):
        final_costs[index] += 400 * sum(
            notes[k]['start_s'] - notes[k - 1]['end_s'] > .45
            for k in range(index + 1, note_count))
    cursor = int(np.argmin(final_costs))
    if not np.isfinite(final_costs[cursor]):
        raise ValueError('No monotone syllable placement is possible.')
    attacks = []
    for row in range(count - 1, -1, -1):
        attacks.append(cursor)
        cursor = int(parents[row, cursor])
    return list(reversed(attacks))


def assign_line(notes, syllables):
    """Permit supported in-note syllables while preserving reviewed line edges."""
    count, note_count = len(syllables), len(notes)
    costs = np.full((note_count + 1, count + 1), np.inf)
    parents = np.full((note_count + 1, count + 1), -1, dtype=int)
    costs[0, 0] = 0
    for note_index, note in enumerate(notes):
        for used in range(count + 1):
            if not np.isfinite(costs[note_index, used]):
                continue
            for take in range(0 if used else 1, min(3, count - used) + 1):
                if not take:
                    local = .02
                    if note_index and note['start_s'] - notes[note_index - 1]['end_s'] > .45:
                        local += 400
                else:
                    if len({s['word'] for s in syllables[used:used + take]}) > 1:
                        continue
                    local = 16.0 * (take - 1)
                    for within in range(take):
                        expected = note['start_s'] + (note['end_s'] - note['start_s']) * within / take
                        anchor = syllables[used + within].get('placement_anchor', syllables[used + within]['onset'])
                        local += ((expected - anchor) / .12) ** 2
                candidate = costs[note_index, used] + local
                if candidate < costs[note_index + 1, used + take]:
                    costs[note_index + 1, used + take] = candidate
                    parents[note_index + 1, used + take] = take
    if not np.isfinite(costs[-1, -1]):
        raise ValueError('No complete line placement is possible.')
    attacks, used = [], count
    for row in range(note_count, 0, -1):
        take = int(parents[row, used])
        attacks.extend([row - 1] * take)
        used -= take
    assert used == 0
    return list(reversed(attacks))
