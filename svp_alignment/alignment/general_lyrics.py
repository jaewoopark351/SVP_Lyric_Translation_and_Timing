"""Observe source syllables without inventing acoustic boundaries."""

import math
import unicodedata

# Compatibility exports retain existing source-reader and pronunciation APIs.
# Canonical spelling policy has no dependency on acoustic/model observations.
from .source_lyrics import parse_words, read_words
from .pronunciation import (
    VOWELS, _HANGUL_BLOCK, _LETTER_NAME_INITIALISMS,
    _latin_letters, _parts, _source_cuts, _hangul_parts, source_syllable_parts,
)


def _normalized_unit_text(text):
    return ''.join(char for char in unicodedata.normalize('NFKC', text).casefold()
                   if char.isalnum())


def _observed_part_windows(source, cuts, span):
    """Use whole model units only; never subdivide a word unit into timestamps."""
    units = span.get('observed_units')
    if not isinstance(units, list) or not units:
        return {}
    boundaries, normalized, previous_end = {}, '', span['start']
    unit_ranges = []
    for unit in units:
        if not isinstance(unit, dict) or not isinstance(unit.get('text'), str):
            return {}
        text = _normalized_unit_text(unit['text'])
        start, end = unit.get('start'), unit.get('end')
        if (not text or any(isinstance(value, bool) or not isinstance(value, (int, float))
                            or not math.isfinite(value) for value in (start, end))
                or not span['start'] <= start < end <= span['end'] or start < previous_end):
            return {}
        boundaries[len(normalized)] = (start, boundaries.get(len(normalized), (None, None))[1])
        unit_begin = len(normalized)
        normalized += text
        boundaries[len(normalized)] = (None, end)
        unit_ranges.append((unit_begin, len(normalized), unit))
        previous_end = end
    if normalized != _normalized_unit_text(source):
        return {}
    windows, offset = {}, 0
    for part, (first, last) in enumerate(zip(cuts, cuts[1:])):
        stop = offset + len(_normalized_unit_text(source[first:last]))
        if (offset not in boundaries or stop not in boundaries
                or boundaries[offset][0] is None or boundaries[stop][1] is None):
            return {}
        onset, release = boundaries[offset][0], boundaries[stop][1]
        method, probability = 'QWEN', None
        if span.get('observation_method') == 'CTC':
            selected_units = [unit for begin, end, unit in unit_ranges if offset <= begin < end <= stop]
            if not selected_units:
                return {}
            first, last = selected_units[0].get('char_start'), selected_units[-1].get('char_end')
            chars = span.get('chars', [])
            if (type(first) is not int or type(last) is not int or not 0 <= first < last <= len(chars)):
                return {}
            selected = chars[first:last]
            expected = ''.join(unit.get('normalized', '') for unit in selected_units)
            if (''.join(char.get('char', '') for char in selected) != expected
                    or selected[0].get('start') != onset or selected[-1].get('end') != release
                    or any(isinstance(char.get('p'), bool) or not isinstance(char.get('p'), (int, float))
                           or not math.isfinite(char['p']) or not 0 <= char['p'] <= 1 for char in selected)):
                return {}
            method = 'CTC'
            probability = round(sum(char['p'] for char in selected) / len(selected), 6)
        windows[part] = (onset, release, probability, method)
        offset = stop
    return windows


def _original_count(source, span, notes, offset):
    start, end = span.get('start'), span.get('end')
    if start is None or end is None:
        return None
    for index, note in enumerate(notes):
        if str(note.get('lyrics', '')).strip().casefold() != source.casefold():
            continue
        if note['end_s'] < start + offset - .15 or note['start_s'] > end + offset + .15:
            continue
        count = 1
        context = (note.get('track_index'), tuple(note.get('reference_path', ())),
                   tuple(note.get('locator', ())[:-2]))
        for following in notes[index + 1:]:
            following_context = (following.get('track_index'), tuple(following.get('reference_path', ())),
                                 tuple(following.get('locator', ())[:-2]))
            if following_context != context:
                break
            if following['start_s'] > end + offset + .15:
                break
            text = str(following.get('lyrics', '')).strip()
            if text == '+':
                count += 1
            elif text != '-':
                break
        return count if count > 1 else None
    return None


def syllable_evidence(words, aligned_words, notes=(), audio_offset=0.0):
    """Keep token identity exact; heuristic internal boundaries remain UNKNOWN."""
    if len(words) != len(aligned_words):
        raise ValueError('CTC 단어 수와 TXT 단어 수가 다릅니다.')
    result = []
    for index, (word, span) in enumerate(zip(words, aligned_words)):
        if span.get('word_index', index) != index or span.get('source', word['source']) != word['source']:
            raise ValueError('CTC 단어 순서 또는 원문이 TXT와 다릅니다.')
        start, end = span.get('start'), span.get('end')
        valid = (span.get('status') != 'UNKNOWN' and
                 isinstance(start, (int, float)) and isinstance(end, (int, float)) and
                 math.isfinite(start) and math.isfinite(end) and 0 <= start < end)
        original_count = _original_count(word['source'], span, notes, audio_offset) if valid else None
        parts, source_cuts, basis = source_syllable_parts(word['source'], original_count)
        observed_windows = (_observed_part_windows(word['source'], source_cuts, span)
                            if valid and basis.startswith('HANGUL_') else {})
        chars = span.get('chars', [])
        # Apostrophes and other normalizer labels may be present in CTC output.
        # Only use exact Latin character correspondence for internal boundaries.
        letters = [char for char in chars
                   if str(char.get('char', char.get('label', ''))).lower() in 'abcdefghijklmnopqrstuvwxyz'
                   and len(str(char.get('char', char.get('label', '')))) == 1]
        corresponding = ''.join(str(char.get('char', char.get('label', ''))).lower()
                                for char in letters) == _latin_letters(word['source'])
        probability = span.get('p')
        word_only = span.get('alignment_unit') == 'word'
        probability = (float(probability) if isinstance(probability, (int, float))
                       and math.isfinite(probability) else None)
        for part, (first, last, spelling) in enumerate(parts):
            selected = letters[first:last] if corresponding else []
            # A word-only model supplies one observed window, not individual
            # syllable boundaries. Share that window as a matching constraint;
            # never interpolate unobserved character/phoneme timestamps.
            character_window = bool(selected) and not word_only
            observed_window = observed_windows.get(part)
            onset = (observed_window[0] if observed_window else
                     selected[0]['start'] if character_window else start) if valid else None
            release = (observed_window[1] if observed_window else
                       selected[-1]['end'] if character_window else end) if valid else None
            reason = ''
            if not valid:
                reason = span.get('reason') or 'CTC에서 유효한 발음 구간을 얻지 못했습니다.'
            elif basis in ('UNSUPPORTED_SYLLABIFICATION', 'NO_VOWEL_ORTHOGRAPHY'):
                reason = '이 토큰의 실제 음절 수·발음을 자동으로 확인할 수 없습니다.'
            elif basis == 'LEXICAL_INITIALISM':
                reason = '영문 약어의 글자명 음절 후보입니다. 실제 가창 발음·글자명 경계 확인이 필요합니다.'
            elif basis == 'LEXICAL_REPEAT_ORTHOGRAPHY':
                reason = '하이픈으로 반복된 원문 조각의 발음 후보입니다. 실제 가창 발음·반복 경계 확인이 필요합니다.'
            elif basis.startswith('HANGUL_MIXED_SCRIPT_'):
                reason = '한글과 다른 문자로 된 토큰의 실제 가창 음절·발음 확인이 필요합니다.'
            elif basis == 'HANGUL_SYLLABLE_BLOCKS' and len(parts) > 1 and not observed_window:
                reason = '한글 표기상 음절은 확인했지만 개별 음절의 발음 시각은 관측하지 못했습니다.'
            elif len(parts) > 1 and not observed_window:
                reason = '여러 음절의 내부 경계는 철자/기존 SVP 추정이며 실제 가창 확인이 필요합니다.'
            if valid and observed_window:
                detail = ('실제 CTC 문자 관측을 원문 음절의 정규화 범위로 묶은 시각입니다.'
                          if observed_window[3] == 'CTC' else '모델이 관측한 원문 음절 단위의 시각을 사용합니다.')
                reason = (reason + ' ' + detail + ' '
                          '발음 정확도·실제 지속음 종료는 확인되지 않았습니다.').strip()
            elif valid and word_only:
                reason = (reason + ' 이 모델은 단어 범위만 제공하며 개별 음절·문자 시각과 '
                          '신뢰도 점수를 제공하지 않습니다. 단어 범위 안의 가사 대응은 UNKNOWN입니다.').strip()
            elif valid and not character_window and len(parts) > 1:
                reason = (reason + ' 문자 대응이 없어 단어 관측 범위만 사용합니다. '
                          '개별 음절 시각을 보간하지 않습니다.').strip()
            result.append(dict(word=index, line=word['line'], column=word['column'], source=word['source'],
                               part=part, spelling=spelling, onset=onset + audio_offset if valid else None,
                               end=release + audio_offset if valid else None,
                               p=observed_window[2] if observed_window else probability,
                               observation_method=observed_window[3] if observed_window else '',
                               alignment_unit=('syllable' if observed_window else
                                               'character' if character_window else 'word'),
                               boundary_basis=('MODEL_SYLLABLE_OBSERVATION' if observed_window else
                                               'MODEL_CHARACTER_OBSERVATION' if character_window
                                               else 'MODEL_WORD_WINDOW'),
                               source_start=source_cuts[part], source_end=source_cuts[part + 1],
                               source_text=word['source'][source_cuts[part]:source_cuts[part + 1]],
                               basis=basis, reason=reason, word_start=start + audio_offset if valid else None,
                               word_end=end + audio_offset if valid else None))
    return result
