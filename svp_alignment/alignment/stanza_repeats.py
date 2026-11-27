"""Recover extra sung occurrences using only complete stanzas from the supplied TXT."""

from collections import defaultdict
from difflib import SequenceMatcher
from itertools import groupby
import math
import re

from .lyrics_reconciliation import MAX_COMPARISON_CELLS, _matches, _path, _select
from .source_lyrics import _token_spans


def _paragraphs(text):
    if not isinstance(text, str) or any(c.isalpha() and not c.isascii() for c in text):
        return []
    result, next_word = [], 0
    lines = enumerate(text.splitlines(), 1)
    for has_text, group in groupby(lines, key=lambda item: bool(item[1].strip())):
        block = list(group)
        if not has_text:
            continue
        contents = '\n'.join(line for _, line in block)
        words = [token.casefold() for _, token in _token_spans(contents)]
        # A single hook or a few common words cannot identify a whole stanza.
        key = _path(contents)[0] if len(block) >= 2 and len(words) >= 8 and len(set(words)) >= 4 else ''
        lines_in_block = [_path(line)[0] for _, line in block]
        if not lines_in_block[0] or not lines_in_block[-1]:
            key = ''
        result.append(dict(key=key, line_keys=[line for line in lines_in_block if line],
                           first_line=block[0][0], last_line=block[-1][0],
                           first_word=next_word, word_count=len(words)))
        next_word += len(words)
    return result


def has_repeatable_stanza(original_text):
    return any(item['key'] for item in _paragraphs(original_text))


def _observations(units):
    """Keep only chronological, genuinely timed text with observable boundaries."""
    characters, mapping, times = [], [], []
    boundaries = {0}
    for unit in units:
        if not isinstance(unit, dict) or not isinstance(unit.get('text'), str):
            return '', [], [], set()
        start, end = unit.get('start_time'), unit.get('end_time')
        if not all(isinstance(t, (int, float)) and not isinstance(t, bool) and math.isfinite(t)
                   for t in (start, end)) or not 0 <= start < end or (times and start < times[-1][1]):
            return '', [], [], set()
        word = _path(unit['text'])[0]
        if not word:
            continue
        mapping.extend([(len(times), len(times))] * len(word))
        characters.append(word)
        times.append((start, end))
        boundaries.add(len(mapping))
    return ''.join(characters), mapping, times, boundaries


def _lexical_occurrences(key, observed, mapping, times, boundaries, line_keys):
    matches = _matches({'normalized': key}, observed, mapping, boundaries)
    result = []
    for match in _select(matches, len(observed)):
        first, last = mapping[match['first']][0], mapping[match['stop'] - 1][0]
        if last - first < 3:
            continue
        spans = times[first:last + 1]
        if any(b[0] - a[1] > 5 for a, b in zip(spans, spans[1:])):
            continue
        sample = observed[match['first']:match['stop']]
        blocks = SequenceMatcher(None, key, sample, autojunk=False).get_matching_blocks()
        matched = {i for start, _, size in blocks for i in range(start, start + size)}
        pos, coverage = 0, []
        for line in line_keys:
            coverage.append(sum(i in matched for i in range(pos, pos + len(line))) / len(line))
            pos += len(line)
        if min(coverage) < .38 or min(coverage[0], coverage[-1]) < .5:
            continue
        result.append(dict(start_s=spans[0][0], end_s=spans[-1][1], evidence='UNPROMPTED_WORDS',
                           edit_distance=match['distance'], first_unit=first, last_unit=last))
    return result


def _performance_runs(occurrences):
    runs = []
    for item in sorted(occurrences, key=lambda x: x['start_s']):
        if runs:
            last = runs[-1][-1]
            duration = min(last['end_s'] - last['start_s'], item['end_s'] - item['start_s'])
            if item['start_s'] - last['end_s'] <= .45 * duration:
                runs[-1].append(item)
                continue
        runs.append([item])
    return runs


def _pair_runs(source_runs, observed_runs, aligned):
    if aligned is None:
        # A missing intervening section would make the insertion position ambiguous.
        return list(zip(source_runs, observed_runs)) if len(source_runs) == len(observed_runs) else []
    pairs, used = [], set()
    for source in source_runs:
        pos = source[0]['first_word']
        if pos >= len(aligned):
            continue
        anchor = aligned[pos].get('start')
        if not isinstance(anchor, (float, int)) or not math.isfinite(anchor):
            continue
        candidates = []
        for i, run in enumerate(observed_runs):
            interval = run[0], run[-1]
            margin = min(2., .2 * (interval[0]['end_s'] - interval[0]['start_s']))
            if interval[0]['start_s'] - margin <= anchor <= interval[1]['end_s'] + margin:
                candidates.append(i)
        if len(candidates) == 1:
            pairs.append((source, candidates[0]))
            if candidates[0] in used:
                return []
            used.add(candidates[0])
    if [index for _, index in pairs] != sorted(used):
        return []
    return [(source, observed_runs[index]) for source, index in pairs]


def apply_stanza_insertions(original_text, insertions):
    """Replay physical 1-based line spans, including the source's final newline convention."""
    if not insertions:
        return original_text
    lines = original_text.splitlines(keepends=True)
    by_line = defaultdict(list)
    for item in insertions:
        first, last, after = (item[key] for key in ('first_line', 'last_line', 'after_line'))
        if not 1 <= first <= last <= after <= len(lines):
            raise ValueError('반복 구절의 원본 TXT 줄 범위가 올바르지 않습니다.')
        by_line[after].append(''.join(lines[first - 1:last]).rstrip('\r\n'))
    fallback = re.search(r'\r\n|\n|\r', original_text)
    newline = fallback.group() if fallback else '\n'
    output = []
    for number, line in enumerate(lines, 1):
        output.append(line)
        end = line[len(line.rstrip('\r\n')):]
        for body in by_line.get(number, ()):
            output.append(end + body + end if end else newline + newline + body)
    return ''.join(output)


def expand_recognized_repeats(original_text, recognized_units, *, aligned_words=None,
                              wav_path=None, waveform=None):
    """Copy full supplied English stanzas only where their performance count exceeds the TXT."""
    unchanged = dict(candidate_text=original_text, insertions=[], occurrences=[])
    paragraphs = _paragraphs(original_text)
    keys = {paragraph['key'] for paragraph in paragraphs if paragraph['key']}
    if not keys or not recognized_units:
        return unchanged
    observed, mapping, times, boundaries = _observations(recognized_units)
    if not observed or sum(map(len, keys)) * len(observed) > MAX_COMPARISON_CELLS:
        return unchanged
    # A sung variation of a printed stanza can resemble a second performance
    # of its neighbour. Leave both versions to the original source alignment.
    ordered = sorted(keys)
    ambiguous = set()
    for i, key in enumerate(ordered):
        for other in ordered[i + 1:]:
            if SequenceMatcher(None, key, other, autojunk=False).ratio() >= .8:
                ambiguous.update((key, other))
    spectrum, paired_runs = None, []
    for key in sorted(keys - ambiguous):
        stanza = next(p for p in paragraphs if p['key'] == key)
        known = _lexical_occurrences(key, observed, mapping, times, boundaries, stanza['line_keys'])
        if len(known) < 2:
            continue
        if waveform is not None or wav_path is not None:
            from ..audio.acoustic_repeats import find_acoustic_repeats, vocal_spectrum
            if spectrum is None:
                if waveform is None:
                    from ..audio.waveform import load_waveform
                    waveform, _ = load_waveform(wav_path)
                spectrum = vocal_spectrum(waveform)
            known = known + find_acoustic_repeats(spectrum, known)
        source_runs = [list(group) for value, group in groupby(paragraphs, key=lambda p: p['key'])
                       if value == key]
        runs = _performance_runs(known)
        for source, performed in _pair_runs(source_runs, runs, aligned_words):
            if len(performed) >= len(source):
                paired_runs.append((key, source, performed))
    # If two different printed sections claim the same audio, the TXT insertion
    # site and the word sequence for local re-alignment are both ambiguous.
    paired_runs.sort(key=lambda entry: entry[1][0]['first_line'])
    conflicts = set()
    for i, (_, _, run) in enumerate(paired_runs):
        if any(a['end_s'] > b['start_s'] for a, b in zip(run, run[1:])):
            conflicts.add(i)
        for j in range(i + 1, len(paired_runs)):
            following = paired_runs[j][2]
            if run[-1]['end_s'] > following[0]['start_s']:
                conflicts.update((i, j))
    occurrences, insertions = [], []
    for i, (_, source, performed) in enumerate(paired_runs):
        if i in conflicts:
            continue
        for index, item in enumerate(performed):
            block = source[min(index, len(source) - 1)]
            evidence = dict(first_line=block['first_line'], last_line=block['last_line'], **item)
            occurrences.append(evidence)
            if index >= len(source):
                insertions.append(dict(after_line=block['last_line'], **evidence))
    insertions.sort(key=lambda item: (item['after_line'], item['start_s']))
    occurrences.sort(key=lambda item: item['start_s'])
    return dict(candidate_text=apply_stanza_insertions(original_text, insertions),
                insertions=insertions, occurrences=occurrences)
