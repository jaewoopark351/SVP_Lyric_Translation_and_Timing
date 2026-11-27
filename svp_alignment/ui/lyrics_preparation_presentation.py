"""Explain lyric source changes without exposing model/storage internals."""

from ..alignment.source_lyrics import parse_words


def _excerpt(lines):
    text = ' / '.join(lines).replace('|', '\\|').replace('\n', ' ')
    return text[:180] + ('…' if len(text) > 180 else '') or '—'


def candidate_description(candidate):
    original_count = len(parse_words(candidate['original_text']))
    try:
        candidate_count = len(parse_words(candidate['candidate_text']))
    except ValueError:
        candidate_count = 0
    unsupported = sum(segment['kind'] == 'ASR_ONLY' for segment in candidate.get('segments', []))
    text = (
        '**검토가 필요한 전곡 후보입니다.** 인식한 순서와 반복을 따르고 원본 TXT의 철자를 참고했습니다. '
        '잘못 들린 단어·누락·반복·줄바꿈을 위에서 수정하세요. 확정 전에는 배치 기준이 바뀌지 않습니다.\n\n'
        f'원본 {original_count}단어 → 후보 {candidate_count}단어. '
        f'원본 행과 대응하지 못한 인식 구간 {unsupported}개는 특히 확인하세요. '
        '후보가 더 길거나 단어가 모두 있어도 정확성을 보장하지 않습니다.\n\n'
        '| 변경 | 원본 TXT | 음원 기준 후보 |\n| --- | --- | --- |\n')
    labels = {'insert': '추가 후보', 'delete': '원본에만 있음', 'replace': '교체 후보'}
    for change in candidate.get('changes', [])[:20]:
        text += f"| {labels.get(change['kind'], '대조')} | {_excerpt(change['original_lines'])} | {_excerpt(change['candidate_lines'])} |\n"
    if len(candidate.get('changes', [])) > 20:
        text += '\n변경이 많아 앞 20개만 표시했습니다. 전곡 후보 전체를 검토하세요.\n'
    return text
