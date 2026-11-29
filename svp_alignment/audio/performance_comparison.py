"""Compare an independent vocal transcription with the uploaded lyric source."""

from pathlib import Path

from ..alignment.lyrics_review_required import LyricsReviewRequired
from ..alignment.performed_lyrics import SECTION_POLICY
from ..alignment.performed_sections import select_performed_sections
from ..alignment.source_lyrics import read_text
from .model_catalog import HEAVY_MODEL


def compare_performance(paths, words, summary, workspace, *, allow_extra_stanzas, progress, cancelled):
    from .lyrics_recognition import recognize_lyrics

    language = summary.get('language', 'auto')
    review = '1번의 전곡 가사 검토에서 실제 부른 가사를 확인·확정한 뒤 입력 검사를 다시 실행하세요.'
    recognition = recognize_lyrics(paths[2], words, Path(workspace) / 'performance-comparison',
                                   language=language, progress=progress, cancelled=cancelled,
                                   performance_comparison=True)
    provenance = recognition['provenance']
    if provenance['model_id'] != HEAVY_MODEL or provenance['wav_sha256'] != summary['input_hashes'][2]:
        raise ValueError('가창 구간 대조에 사용한 음원 또는 모델이 다릅니다.')
    text = read_text(paths[1])
    recognized = recognition['recognized_text']
    decision = select_performed_sections(text, recognized, allow_extra_recognition=allow_extra_stanzas)
    if decision['status'] == 'REVIEW_REQUIRED':
        raise LyricsReviewRequired(decision['reason'] + ' ' + review)
    if decision['status'] != 'MATCHED':
        raise ValueError('가창 구간 대조 결과의 상태를 확인할 수 없습니다.')
    kept = set(decision['source_lines'])
    count = sum(w['line'] in kept for w in words)
    return dict(policy=SECTION_POLICY, status='MATCHED', reason=decision['reason'],
                source_lines=decision['source_lines'], excluded_lines=decision['excluded_lines'],
                original_word_count=len(words), selected_word_count=count, excluded_word_count=len(words) - count,
                model_id=provenance['model_id'], wav_sha256=provenance['wav_sha256'],
                raw_evidence=recognition['raw_evidence'], recognized_text=recognized)
