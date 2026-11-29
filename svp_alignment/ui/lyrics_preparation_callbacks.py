"""Translate source-lyric review events into preparation-store operations."""

import gradio as gr

from .presentation import fenced
from .upload_callbacks import browser_session
from .lyrics_preparation_presentation import candidate_description


PREPARATION_OUTPUT_COUNT = 5
REVIEW_PANEL_OUTPUT_COUNT = 3 + PREPARATION_OUTPUT_COUNT
# Number the two browser actions at dispatch. Both can be in flight while
# copying/validating the reviewed text; arrival order does not express intent.
EDITOR_EVENT_JS = """(...args) => {
    const number = (window.svpLyricsEditorEvent || 0) + 1;
    window.svpLyricsEditorEvent = number;
    if (args[0]) args[0] = args[0] + "@" + number;
    return args;
}"""


def _editor_event(token):
    if isinstance(token, str):
        view, separator, number = token.rpartition('@')
        if separator and number.isascii() and number.isdecimal() and 0 < len(number) <= 16:
            return view, int(number)
    return token, None  # Direct transport callers may submit an unnumbered view.


def empty_preparation_view():
    return None, '', '원본 TXT 또는 음원 후보를 선택하세요.', False, '현재 배치 기준: 업로드한 원본 TXT'


def original_preparation_view(evidence):
    return (evidence['id'], evidence['original_text'],
            '원본 TXT를 불러왔습니다. 보컬과 대조해 가사와 반복을 확인하고 필요한 부분을 수정하세요.',
            False, '가사 검토 중 · 배치 기준은 원본 TXT')


def job_lyrics_review_panel(store, resolve_originals, restore_inputs, snapshot, paths, request, current,
                           *, recovering=False):
    """Open the existing editor for an undecided performance while keeping its job bound."""
    if snapshot.get('status') != 'LYRICS_REVIEW_REQUIRED':
        if recovering:
            return (gr.skip(), gr.update(open=False)) + empty_preparation_view() + (None,)
        return (gr.skip(),) * REVIEW_PANEL_OUTPUT_COUNT
    identity = browser_session(request)
    waiting_job = None
    try:
        if not any(paths):
            restore_inputs(identity, snapshot, current=current)
        evidence = store.prepare(identity, lambda: resolve_originals(*paths, request), from_txt=True,
                                 cancelled=lambda: not current())
        editor = original_preparation_view(evidence)
        waiting_job = snapshot['job_id']
    except Exception as error:
        editor = (None, '', fenced(error), False,
                  '가사를 불러오지 못했습니다. 입력 파일을 확인한 뒤 원본 TXT를 다시 불러오세요.')
    return (gr.update(open=True), gr.update(open=True)) + editor + (waiting_job,)


def make_lyrics_preparation_callbacks(manager, store, resolve_originals, reset_view, skip_view):
    def reset_selection(identity):
        store.reset(identity)
        return empty_preparation_view()

    def skipped():
        return (gr.skip(),) * PREPARATION_OUTPUT_COUNT + skip_view()

    def start_review(svp, txt, wav, language, request, progress, *, from_txt):
        identity = browser_session(request)
        revision = manager.session_revision(identity)
        if not manager.invalidate_session(identity, expected_revision=revision):
            return skipped()
        revision += 1
        try:
            evidence = store.prepare(
                identity, lambda: resolve_originals(svp, txt, wav, request),
                from_txt=from_txt, language=language, progress=progress,
                cancelled=lambda: manager.session_revision(identity) != revision)
            if manager.session_revision(identity) != revision:
                return skipped()
            if from_txt:
                editor = original_preparation_view(evidence)
            else:
                candidate = evidence['reconciliation']
                editor = (evidence['id'], candidate['candidate_text'], candidate_description(candidate), False,
                          '가사 검토 중 · 배치 기준은 원본 TXT')
            return editor + reset_view('가사를 검토하고 확정한 뒤 입력 검사를 실행하세요.')
        except Exception as error:
            if manager.session_revision(identity) != revision:
                return skipped()
            return empty_preparation_view()[:2] + (fenced(error), False, '가사 불러오기 실패 · 원본 TXT 유지') + reset_view(str(error))

    def load_original(svp, txt, wav, request: gr.Request):
        return start_review(svp, txt, wav, 'auto', request, None, from_txt=True)

    def prepare(svp, txt, wav, language, request: gr.Request, progress=gr.Progress()):
        return start_review(svp, txt, wav, language, request,
                            lambda label, fraction: progress(fraction, desc=label), from_txt=False)

    def accept(token, text, confirmed, svp, txt, wav, request: gr.Request):
        identity = browser_session(request)
        revision = manager.session_revision(identity)
        token, event_number = _editor_event(token)
        try:
            if token and not store.current_view(identity, token, event_number):
                return skipped()
            result = store.accept(identity, token, lambda: resolve_originals(svp, txt, wav, request),
                                  text, confirmed=confirmed, browser_view=True, event_number=event_number,
                                  cancelled=lambda: manager.session_revision(identity) != revision,
                                  commit_if_current=lambda: manager.invalidate_session(identity, expected_revision=revision))
            if manager.session_revision(identity) != revision + 1:
                return skipped()
            message = (f"**전곡 가사 확정:** {result['original_word_count']} → {result['accepted_word_count']}단어. "
                       '원본 TXT는 보존했습니다. 확정한 가사로 입력 검사를 다시 실행하세요. '
                       '이 확인은 가사 원문 검토이며 음표 대응·가창 확인과는 별개입니다.')
            return (result['view_token'], gr.skip(), message, False, '현재 배치 기준: 검토·확정한 전곡 가사') + reset_view(message)
        except Exception as error:
            if manager.session_revision(identity) != revision or (token and not store.current_view(identity, token, event_number)):
                return skipped()
            return (gr.skip(), gr.skip(), gr.skip(), gr.skip(), fenced(error)) + skip_view()

    def edit(token, text, request: gr.Request, waiting_job=None):
        identity = browser_session(request)
        token, event_number = _editor_event(token)
        revision = manager.session_revision(identity)

        def preview_is_current():
            return (bool(waiting_job) and manager.session_revision(identity) == revision
                    and manager.current_session_job(identity) == waiting_job)

        keep_preview = preview_is_current()
        changed = store.edit(identity, token, text, browser_view=True, event_number=event_number,
                             commit_if_current=(preview_is_current if keep_preview else
                                                lambda: manager.invalidate_session(identity, expected_revision=revision)))
        if (not changed or not store.current_view(identity, token, event_number)
                or (keep_preview and not preview_is_current())):
            return (gr.skip(), gr.skip()) + skip_view()
        view = skip_view() if keep_preview else reset_view('가사 후보를 편집했습니다. 검토·확정한 뒤 입력 검사를 실행하세요.')
        return (False, '가사 편집 중 · 검토 후 다시 확정하세요. 현재 배치 기준: 원본 TXT') + view

    def original(request: gr.Request):
        identity = browser_session(request)
        store.reset(identity)
        manager.invalidate_session(identity)
        return empty_preparation_view() + reset_view('원본 TXT를 사용합니다. 입력 검사를 다시 실행하세요.')

    return {'prepare': prepare, 'load_original': load_original,
            'accept': accept, 'edit': edit, 'original': original,
            'reset_selection': reset_selection, 'empty_view': empty_preparation_view}
