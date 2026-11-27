"""Trace exact Korean source ranges through Uroman and measured CTC chars."""

import math
import re
import unicodedata


MMS_KOREAN_UNITS = 'uroman-edges-exact-source-ctc-character-ranges-v1'
_QUOTES = str.maketrans({'’': "'", '‘': "'", 'ʼ': "'", '＇': "'"})


def normalization_units(source, normalized, romanizer, options):
    """Return source/ASCII ranges only for an exact complete Uroman edge path."""
    from uroman import RomFormat

    prepared = unicodedata.normalize('NFKC', source).translate(_QUOTES)
    if not normalized or not any('\uac00' <= char <= '\ud7a3' for char in prepared):
        return []
    boundaries = {0: 0}
    for offset in range(1, len(source) + 1):
        prefix = unicodedata.normalize('NFKC', source[:offset]).translate(_QUOTES)
        if prepared.startswith(prefix):
            boundaries[len(prefix)] = offset
    edges = romanizer.romanize_string(prepared, rom_format=RomFormat.EDGES, **options)
    units, cursor, normalized_cursor, source_cursor = [], 0, 0, 0
    for edge in edges:
        if (edge.start != cursor or edge.end <= edge.start or edge.end > len(prepared)
                or edge.start not in boundaries or edge.end not in boundaries):
            return []
        start, stop = boundaries[edge.start], boundaries[edge.end]
        text = re.sub("[^a-z']", '', edge.txt.lower())
        if text:
            units.append(dict(source_start=source_cursor, source_end=stop,
                              normalized_start=normalized_cursor,
                              normalized_end=normalized_cursor + len(text), normalized=text))
            normalized_cursor += len(text)
        elif units:
            units[-1]['source_end'] = stop
        source_cursor = stop if units else 0
        cursor = edge.end
    if (cursor != len(prepared) or not units or units[-1]['source_end'] != len(source)
            or ''.join(unit['normalized'] for unit in units) != normalized):
        return []
    return units


def observed_ctc_units(word, chars):
    """Aggregate exact existing char spans; never divide or interpolate a span."""
    units = word.get('normalization_units')
    if not isinstance(units, list) or not units or not chars:
        return []
    source, normalized = word['source'], word['normalized']
    if ''.join(char.get('char', '') for char in chars) != normalized:
        return []
    result, source_cursor, normalized_cursor = [], 0, 0
    for unit in units:
        if not isinstance(unit, dict):
            return []
        first, stop = unit.get('source_start'), unit.get('source_end')
        begin, end = unit.get('normalized_start'), unit.get('normalized_end')
        if (any(type(value) is not int for value in (first, stop, begin, end))
                or first != source_cursor or begin != normalized_cursor
                or not first < stop <= len(source) or not begin < end <= len(chars)
                or unit.get('normalized') != normalized[begin:end]):
            return []
        selected = chars[begin:end]
        if any(any(isinstance(char.get(key), bool) or not isinstance(char.get(key), (int, float))
                       or not math.isfinite(char[key]) for key in ('start', 'end', 'p'))
               or not 0 <= char['start'] < char['end'] or not 0 <= char['p'] <= 1
               for char in selected):
            return []
        if any(left['end'] > right['start'] for left, right in zip(selected, selected[1:])):
            return []
        result.append(dict(text=source[first:stop], start=selected[0]['start'], end=selected[-1]['end'],
                           p=round(sum(char['p'] for char in selected) / len(selected), 6),
                           char_start=begin, char_end=end, normalized=unit['normalized'],
                           observation_method='CTC'))
        source_cursor, normalized_cursor = stop, end
    if source_cursor != len(source) or normalized_cursor != len(normalized):
        return []
    return result
