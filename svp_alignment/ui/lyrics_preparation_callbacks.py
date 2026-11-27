"""Translate source-lyric review events into preparation-store operations."""

import gradio as gr

from .presentation import fenced
from .upload_callbacks import browser_session
from .lyrics_preparation_presentation import candidate_description


PREPARATION_OUTPUT_COUNT = 5


def empty_preparation_view():
    return None, '', '음원 후보 생성 대기', False, '현재 배치 기준: 업로드한 원본 TXT'


def make_lyrics_preparation_callbacks(manager, store, resolve_originals, reset_view, skip_view):
    def reset_selection(identity):
        store.reset(identity)
        return empty_preparation_view()

    def skipped():
        return (gr.skip(),) * PREPARATION_OUTPUT_COUNT + skip_view()

    def prepare(svp, txt, wav, language, request: gr.Request, progress=gr.Progress()):
        identity = browser_session(request)
        manager.invalidate_session(identity)
        revision = manager.session_revision(identity)
        try:
            paths = resolve_originals(svp, txt, wav, request)
            evidence = store.prepare(
                identity, paths, language=language,
                progress=lambda label, fraction: progress(fraction, desc=label),
                cancelled=lambda: manager.session_revision(identity) != revision)
            if manager.session_revision(identity) != revision:
                return skipped()
            candidate = evidence['reconciliation']
            information = candidate_description(candidate)
            return (evidence['id'], candidate['candidate_text'], information, False,
                    '후보 검토 중 · 배치 기준은 원본 TXT') + reset_view('전곡 후보를 검토하고 확정한 뒤 입력 검사를 실행하세요.')
        except Exception as error:
            if manager.session_revision(identity) != revision:
                return skipped()
            return empty_preparation_view()[:2] + (fenced(error), False, '후보 생성 실패 · 원본 TXT 유지') + reset_view(str(error))

    def accept(token, text, confirmed, svp, txt, wav, request: gr.Request):
        identity = browser_session(request)
        revision = manager.session_revision(identity)
        try:
            paths = resolve_originals(svp, txt, wav, request)
            result = store.accept(identity, token, paths, text, confirmed=confirmed,
                                  cancelled=lambda: manager.session_revision(identity) != revision)
            if manager.session_revision(identity) != revision:
                return skipped()
            manager.invalidate_session(identity)
            message = (f"**전곡 가사 확정:** {result['original_word_count']} → {result['accepted_word_count']}단어. "
                       '원본 TXT는 보존했습니다. 확정한 가사로 입력 검사를 다시 실행하세요. '
                       '이 확인은 가사 원문 검토이며 음표 대응·가창 확인과는 별개입니다.')
            return (token, text, message, False, '현재 배치 기준: 검토·확정한 전곡 가사') + reset_view(message)
        except Exception as error:
            if manager.session_revision(identity) != revision:
                return skipped()
            return (gr.skip(), gr.skip(), gr.skip(), gr.skip(), fenced(error)) + skip_view()

    def edit(token, request: gr.Request):
        identity = browser_session(request)
        if not store.edit(identity, token):
            return (False, '가사 후보를 먼저 만드세요.') + skip_view()
        manager.invalidate_session(identity)
        return (False, '가사 편집 중 · 검토 후 다시 확정하세요. 현재 배치 기준: 원본 TXT') + reset_view(
            '가사 후보를 편집했습니다. 검토·확정한 뒤 입력 검사를 실행하세요.')

    def original(request: gr.Request):
        identity = browser_session(request)
        store.reset(identity)
        manager.invalidate_session(identity)
        return empty_preparation_view() + reset_view('원본 TXT를 사용합니다. 입력 검사를 다시 실행하세요.')

    return {'prepare': prepare, 'accept': accept, 'edit': edit, 'original': original,
            'reset_selection': reset_selection, 'empty_view': empty_preparation_view}
