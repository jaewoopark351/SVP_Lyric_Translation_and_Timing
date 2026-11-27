"""Canonical spelling candidates and lossless source-fragment boundaries."""

import re
import unicodedata


VOWELS = re.compile(r'[aeiouy]+')
_HANGUL_BLOCK = re.compile(r'(?:[\uac00-\ud7a3]|[\u1100-\u1112][\u1161-\u1175][\u11a8-\u11c2]?)')
# Explicit spelling policy only: capitalized words are not generally initialisms.
_LETTER_NAME_INITIALISMS = frozenset({'dna'})


def _latin_letters(source):
    return ''.join(char for char in unicodedata.normalize('NFKD', source).casefold()
                   if 'a' <= char <= 'z')


def _parts(source, original_count=None):
    spelling = _latin_letters(source)
    non_latin = any(char.isalpha() and not ('a' <= char.casefold() <= 'z')
                    for char in source if not unicodedata.combining(char))
    if not spelling or non_latin:
        return [(0, max(1, len(spelling)), source)], 'UNSUPPORTED_SYLLABIFICATION'
    if spelling in _LETTER_NAME_INITIALISMS:
        # Keep one source fragment per letter even when an existing '+' count
        # disagrees. CTC letter labels are candidate boundaries, not observed
        # letter-name phones or proof of the singer's pronunciation.
        return [(index, index + 1, letter) for index, letter in enumerate(spelling)], 'LEXICAL_INITIALISM'
    segments = re.split(r'[-\u2010\u2011]', source)
    if (len(segments) > 1 and all(segment.isascii() and segment.isalpha()
                                  and segment.casefold() == segments[0].casefold()
                                  for segment in segments)):
        # An explicit repeated fragment is one pronunciation candidate per
        # source segment, not a vowel-run cut across its separating hyphen.
        width = len(segments[0])
        return [(index * width, (index + 1) * width, segment.casefold())
                for index, segment in enumerate(segments)], 'LEXICAL_REPEAT_ORTHOGRAPHY'
    groups = list(VOWELS.finditer(spelling))
    if len(groups) > 1 and groups[-1].group() == 'e' and groups[-1].end() == len(spelling):
        # Orthographic fallback, never a pronunciation dictionary. The common
        # consonant+le ending retains its last vowel candidate.
        consonant_le = (len(spelling) >= 3 and spelling[-2] == 'l'
                        and spelling[-3] not in 'aeiouy')
        if not consonant_le:
            groups.pop()
    elif (len(groups) > 1 and groups[-1].group() == 'e'
          and groups[-1].end() == len(spelling) - 1 and spelling[-1] in 'sd'):
        e_index = groups[-1].start()
        preceding = spelling[e_index - 1] if e_index else ''
        consonant_le = (e_index >= 2 and preceding == 'l' and spelling[e_index - 2] not in 'aeiouy')
        syllabic_suffix = (preceding in 'sxzcg' or spelling[max(0, e_index - 2):e_index] in ('sh', 'ch')) if spelling[-1] == 's' else preceding in 'td'
        if not consonant_le and not syllabic_suffix:
            groups.pop()
    count = original_count if original_count and original_count > 1 else max(1, len(groups))
    count = min(count, len(spelling))
    if count == len(groups) and groups:
        cuts = [0] + [left.end() + (right.start() - left.end() + 1) // 2
                      for left, right in zip(groups, groups[1:])] + [len(spelling)]
    else:
        cuts = [round(index * len(spelling) / count) for index in range(count + 1)]
    parts = [(start, stop, spelling[start:stop]) for start, stop in zip(cuts, cuts[1:])]
    basis = ('ORIGINAL_SVP_PLUS_COUNT' if original_count and original_count > 1 else
             'ORTHOGRAPHIC_ESTIMATE' if groups else 'NO_VOWEL_ORTHOGRAPHY')
    return parts, basis


def _source_cuts(source, parts):
    """Map spelling candidates back to exact Python source-string offsets."""
    positions = []
    for offset, char in enumerate(source):
        positions.extend(offset for letter in unicodedata.normalize('NFKD', char).casefold()
                         if 'a' <= letter <= 'z')
    cuts = [0]
    for first, _, _ in parts[1:]:
        cuts.append(positions[first] if first < len(positions) else len(source))
    return cuts + [len(source)]


def _hangul_parts(source):
    """Keep Korean syllable blocks and surrounding Latin spelling lossless."""
    blocks = list(_HANGUL_BLOCK.finditer(source))
    if not blocks:
        return None
    candidates, cursor, mixed, initialism = [], 0, False, False
    for block in blocks:
        if block.start() > cursor:
            gap = source[cursor:block.start()]
            if any(char.isalnum() for char in gap):
                parts, basis = _parts(gap)
                initialism |= basis == 'LEXICAL_INITIALISM'
                cuts = _source_cuts(gap, parts)
                candidates.extend((cursor + cuts[index], spelling)
                                  for index, (_, _, spelling) in enumerate(parts))
                mixed = True
        candidates.append((block.start(), unicodedata.normalize('NFC', block.group())))
        cursor = block.end()
    if cursor < len(source) and any(char.isalnum() for char in source[cursor:]):
        parts, basis = _parts(source[cursor:])
        initialism |= basis == 'LEXICAL_INITIALISM'
        cuts = _source_cuts(source[cursor:], parts)
        candidates.extend((cursor + cuts[index], spelling)
                          for index, (_, _, spelling) in enumerate(parts))
        mixed = True
    # Separators and combining marks stay with the preceding source fragment;
    # normalization affects candidate spelling only, never original TXT offsets.
    cuts = [0] + [start for start, _ in candidates[1:]] + [len(source)]
    parts, normalized_offset = [], 0
    for _, spelling in candidates:
        stop = normalized_offset + len(spelling)
        parts.append((normalized_offset, stop, spelling))
        normalized_offset = stop
    basis = ('HANGUL_MIXED_SCRIPT_INITIALISM' if initialism else
             'HANGUL_MIXED_SCRIPT_ORTHOGRAPHY' if mixed else 'HANGUL_SYLLABLE_BLOCKS')
    return parts, cuts, basis


def source_syllable_parts(source, original_count=None):
    """Return canonical spelling candidates and their exact source boundaries."""
    korean = _hangul_parts(source)
    if korean is not None:
        return korean
    parts, basis = _parts(source, original_count)
    return parts, _source_cuts(source, parts), basis


