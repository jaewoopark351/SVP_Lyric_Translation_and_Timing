"""Resolve overlapping sequence passages supported by a repeated score and lyric."""

from .general_matching import match_words_to_notes
from .lyric_symbols import unassigned_note
from .sequence_repetition import repeated_inserts


def _append_segment(combined, local, first_word, note_indices):
    """Lift one local match into the chronological lane without changing its evidence."""
    syllable_offset = len(combined['syllables'])
    combined['syllables'].extend(dict(item, word=item['word'] + first_word)
                                 for item in local['syllables'])
    for word, reason in local['unplaced'].items():
        combined['unplaced'][word + first_word] = reason
    for word, span in local['word_spans'].items():
        combined['word_spans'][word + first_word] = [note_indices[index] for index in span]
    for index, action in local['note_actions'].items():
        target = note_indices[index]
        owner, word = action['owner_note'], action['word_index']
        ids = [sid + syllable_offset for sid in action['syllable_ids']]
        combined['note_actions'][target] = dict(
            action, word_index=None if word is None else word + first_word,
            syllable_ids=ids, owner_note=None if owner is None else note_indices[owner])
        if index in local['assignments']:
            combined['assignments'][target] = ids
        if index in local['continuations']:
            combined['continuations'][target] = note_indices[local['continuations'][index]]
        if index in local['unknown']:
            combined['unknown'][target] = local['unknown'][index]
        if index in local['lyric_fields']:
            combined['lyric_fields'][target] = local['lyric_fields'][index]


def resolve_sequence_overlap(words, observations, notes, contexts, baseline, audio_offset):
    """Keep every source occurrence once, matching a supported insert on its own notes."""
    inserts = repeated_inserts(words, notes, contexts, baseline)
    if not inserts:
        return baseline
    combined = dict(words=words, placement_policy=baseline['placement_policy'], syllables=[],
                    assignments={}, continuations={}, unknown={}, unplaced={}, lyric_fields={},
                    note_actions={}, word_spans={})
    first_word = 0
    remaining = list(range(len(notes)))
    segments = []
    for first, stop, insert, heads in inserts:
        end = notes[insert[-1]]['end_s']
        reserved = set(insert)
        # An earlier voice can finish its line over the incoming refrain. Its
        # own score is available to that line until the end of the short insert.
        before = [i for i in remaining if i not in reserved and notes[i]['start_s'] < end - 1e-7]
        segments.append((first_word, first, before, None))
        segments.append((first, stop, insert, heads))
        remaining = [i for i in remaining if i not in reserved and notes[i]['start_s'] >= end - 1e-7]
        first_word = stop
    segments.append((first_word, len(words), remaining, None))
    for first, stop, indices, repeated_heads in segments:
        if first == stop:
            reason = '같은 시각의 반복 가사는 다른 성부에 대응하며 이 음표에 독립된 가사를 확인할 수 없습니다.'
            for index in indices:
                combined['note_actions'][index] = unassigned_note(notes[index], reason)
                combined['unknown'][index] = reason
            continue
        if not indices:
            return baseline
        local_spans = [dict(span, word_index=index)
                       for index, span in enumerate(observations[first:stop])]
        local = match_words_to_notes(words[first:stop], local_spans, [notes[i] for i in indices],
                                     audio_offset=audio_offset, repeated_heads=repeated_heads)
        if repeated_heads is not None and (len(local['lyric_fields']) != len(indices)
                or [span[0] for _, span in sorted(local['word_spans'].items())] != list(repeated_heads)):
            return baseline
        if repeated_heads is not None:
            detail = '다른 구간의 반복 음표와 이 구간 WAV의 단어 시각을 대조해 겹친 성부에 가사를 배정했습니다.'
            for index, action in local['note_actions'].items():
                reason = ' '.join(filter(None, (action.get('reason'), detail)))
                action.update(reason=reason, review_status='NEEDS_REVIEW')
                local['unknown'][index] = reason
        _append_segment(combined, local, first, indices)
    heads = [indices[0] for _, indices in sorted(combined['word_spans'].items())]
    return combined if heads == sorted(heads) else baseline
