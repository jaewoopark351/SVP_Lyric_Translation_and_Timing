"""Identify an overlapping group from a complete, independently scored lyric repeat."""

from collections import Counter, defaultdict
from statistics import median

from .general_matching import OBSERVED_ATTACK_TOLERANCE_SECONDS


def _same_score(notes, insert, template):
    """A copied phrase may be transposed or contain an occasional changed pitch."""
    shift = notes[insert[0]]['start_s'] - notes[template[0]]['start_s']
    intervals = Counter()
    for index, reference_index in zip(insert, template):
        note, reference = notes[index], notes[reference_index]
        if (abs(note['start_s'] - reference['start_s'] - shift) > .035
                or abs(note['end_s'] - reference['end_s'] - shift) > .035):
            return False
        intervals[note['pitch'] - reference['pitch']] += 1
    return max(intervals.values()) >= .8 * len(insert)


def _competing_score(notes, insert, other_contexts):
    for other in other_contexts:
        for position in range(len(other) - len(insert) + 1):
            if abs(notes[other[position]]['start_s'] - notes[insert[0]]['start_s']) <= .035:
                if _same_score(notes, insert, other[position:position + len(insert)]):
                    return True
    return False


def _voices_overlap(notes, contexts, insert):
    target = contexts[insert[0]]
    ends = {True: float('-inf'), False: float('-inf')}
    for index in range(insert[0], insert[-1] + 1):
        own_voice = contexts[index] == target
        if notes[index]['start_s'] < ends[not own_voice] - 1e-7:
            return True
        ends[own_voice] = max(ends[own_voice], notes[index]['end_s'])
    return False


def _token_window(notes, insert, reference, alignment, tokens, onsets):
    owners = [alignment['note_actions'][index]['word_index'] for index in reference]
    if None in owners:
        return
    first, last = owners[0], owners[-1]
    if list(dict.fromkeys(owners)) != list(range(first, last + 1)) or last - first < 2:
        return
    # A reference must contain whole words. Never transfer half a melisma.
    spans = alignment['word_spans']
    if spans[first][0] != reference.start or spans[last][-1] != reference.stop - 1:
        return
    sample = tokens[first:last + 1]
    positions = tuple(spans[word][0] - reference.start for word in range(first, last + 1))
    heads = [notes[insert[position]]['start_s'] for position in positions]
    for word, onset in enumerate(onsets):
        if (onset is None or abs(onset - heads[0]) > .35
                or tokens[word:word + len(sample)] != sample):
            continue
        attacks = onsets[word:word + len(sample)]
        if any(attack is None for attack in attacks):
            continue
        offsets = [abs(attack - head) for attack, head in zip(attacks, heads)]
        if max(offsets) <= OBSERVED_ATTACK_TOLERANCE_SECONDS and median(offsets) <= .18:
            yield word, word + len(sample), positions


def repeated_inserts(words, notes, contexts, alignment):
    physical = defaultdict(list)
    for index, context in enumerate(contexts):
        physical[context].append(index)
    tokens = [word['source'].casefold() for word in words]
    onsets = [item['word_start'] for item in alignment['syllables'] if item['part'] == 0]
    reference_heads = [span[0] for span in alignment['word_spans'].values()]
    proposals = []
    for context, insert in physical.items():
        # A separate referenced group can carry just the pickup to a repeated
        # phrase. The rest of the score is an independent source of evidence.
        if (len(insert) < 4 or len(insert) > len(notes) // 2
                or insert[-1] - insert[0] + 1 == len(insert)):
            continue
        others = [indices for key, indices in physical.items() if key != context]
        if not _voices_overlap(notes, contexts, insert) or _competing_score(notes, insert, others):
            continue
        candidates = set()
        for start in reference_heads:
            reference = range(start, start + len(insert))
            if reference.stop > len(notes):
                continue
            if not (reference.stop <= insert[0] or reference.start > insert[-1]):
                continue
            if not _same_score(notes, insert, reference):
                continue
            if any(contexts[index] != contexts[start] for index in reference):
                continue
            candidates.update(_token_window(notes, insert, reference, alignment, tokens, onsets))
        if len(candidates) == 1:
            first, stop, heads = candidates.pop()
            proposals.append((first, stop, insert, heads))
    proposals.sort()
    for left, right in zip(proposals, proposals[1:]):
        if left[1] > right[0] or left[2][-1] >= right[2][0]:
            return []  # Competing physical repeats cannot own the same passage.
    return proposals
