"""Coordinate source-review sessions, candidate calculation and activation."""

from copy import deepcopy
from threading import RLock
from uuid import uuid4

from ..alignment.source_lyrics import parse_words, read_text
from ..alignment.lyrics_reconciliation import reconcile_lyrics
from .lyrics_preparation_artifacts import LyricsPreparationArtifacts


class LyricsPreparationStore:
    """Own the browser's current source selection and review operation ordering.

    Recognition and reconciliation are delegated. Original uploads never change;
    accepting an edited candidate creates a new source with an explicit lineage.
    """

    def __init__(self, root, recognizer=None):
        self._artifacts = LyricsPreparationArtifacts(root)
        self.root = self._artifacts.root
        self.storage = self._artifacts.storage
        self._recognizer = recognizer
        self._sessions = {}
        self._lock = RLock()

    @staticmethod
    def _inputs(paths):
        return LyricsPreparationArtifacts.input_fingerprints(paths)

    def reset(self, session_id, *, current=None):
        with self._lock:
            if current is not None and not current():
                return False
            self._sessions.pop(session_id, None)
            return True

    @staticmethod
    def _matches(state, token, browser_view, event_number=None):
        if not state or not isinstance(token, str):
            return False
        if browser_view and event_number is not None:
            # A newer keystroke may carry the pre-accept view if it was typed
            # before the click response arrived. The source ID survives acceptance.
            return (token.partition('.')[0] == state['id']
                    and event_number >= state.get('last_event', 0))
        return token == (state.get('view_token', state['id']) if browser_view else state['id'])

    def current_view(self, session_id, token, event_number=None):
        with self._lock:
            return self._matches(self._sessions.get(session_id), token, True, event_number)

    def edit(self, session_id, token, text=None, *, browser_view=False, event_number=None,
             commit_if_current=None):
        """Detach an accepted version when its displayed candidate is edited."""
        with self._lock:
            state = self._sessions.get(session_id)
            if not self._matches(state, token, browser_view, event_number):
                return False
            if event_number is not None:
                if event_number == state.get('last_event'):
                    return False
                state['last_event'] = event_number
            if text is not None and text == state.get('pending_text', state.get('accepted_text')):
                return False
            if commit_if_current is not None and not commit_if_current():
                return False
            state.pop('accepted_path', None)
            state.pop('accepted_text', None)
            state.pop('pending_text', None)
            state['generation'] = state.get('generation', 0) + 1
            return True

    def _current(self, session_id, token):
        with self._lock:
            return self._sessions.get(session_id, {}).get('id') == token

    def prepare(self, session_id, paths, *, language='auto', progress=None, cancelled=None,
                from_txt=False):
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError('브라우저 세션이 필요합니다.')
        token = str(uuid4())
        with self._lock:
            if cancelled and cancelled():
                raise InterruptedError('입력이 변경되어 가사 검토를 시작할 수 없습니다.')
            self._sessions[session_id] = {'id': token}

        def stopped():
            return not self._current(session_id, token) or bool(cancelled and cancelled())

        try:
            # Reserve this review before resolving the browser's uploads, which
            # may be replaced while their immutable copies are being checked.
            paths = paths() if callable(paths) else paths
            original = self._inputs(paths)
            if stopped():
                raise InterruptedError('입력이 변경되어 가사 검토를 중단합니다.')
            folder = self._artifacts.create_preparation(token)
            source = read_text(paths[1])
            if from_txt:
                preparation = {'source': 'uploaded_txt', 'original_text': source}
            else:
                preparation = self._audio_candidate(paths[2], source, folder, language, progress, stopped)
            if stopped():
                raise InterruptedError('입력이 변경되어 이전 가사 후보를 적용하지 않습니다.')
            if original != self._inputs(paths):
                raise ValueError('가사 후보를 만드는 동안 입력 파일이 변경됐습니다.')
            evidence = {'schema': 1, 'id': token, 'original_inputs': original,
                        **preparation,
                        'status': 'REVIEW_REQUIRED', 'overall': 'NOT_VERIFIED'}
            self._artifacts.write_preparation(folder, evidence)
            with self._lock:
                if stopped():
                    raise InterruptedError('다른 입력으로 변경된 가사 후보입니다.')
                self._sessions[session_id].update(original_inputs=original, evidence=evidence, folder=str(folder))
            return deepcopy(evidence)
        except BaseException:
            with self._lock:
                if self._current(session_id, token):
                    self._sessions.pop(session_id, None)
            raise

    def _audio_candidate(self, wav, source, folder, language, progress, stopped):
        recognize = self._recognizer
        if recognize is None:
            from ..audio.lyrics_recognition import recognize_lyrics as recognize
        recognition = recognize(wav, parse_words(source), folder / 'audio',
                                language=language, progress=progress, cancelled=stopped)
        if stopped():
            raise InterruptedError('입력이 변경되어 이전 가사 후보를 적용하지 않습니다.')
        candidate = reconcile_lyrics(source, recognition['recognized_text'],
                                     recognized_units=recognition.get('recognized_units'),
                                     duration=recognition.get('duration_s'))
        return {'recognition': recognition, 'reconciliation': candidate}

    def accept(self, session_id, token, paths, text, *, confirmed=False, cancelled=None,
               browser_view=False, event_number=None, commit_if_current=None):
        if confirmed is not True:
            raise ValueError('전곡 가사와 반복을 검토한 뒤 확인란을 선택하세요.')
        if not isinstance(text, str) or len(text.encode('utf-8')) > 1_000_000:
            raise ValueError('확정 가사는 1 MB 이하의 텍스트여야 합니다.')
        words = parse_words(text)
        with self._lock:
            state = self._sessions.get(session_id)
            if not self._matches(state, token, browser_view, event_number) or 'evidence' not in state:
                raise ValueError('입력 또는 가사 후보가 변경됐습니다. 후보를 다시 만드세요.')
            if event_number is not None:
                state['last_event'] = event_number
            generation = state['generation'] = state.get('generation', 0) + 1
            state['pending_text'] = text

        def check_generation():
            if self._sessions.get(session_id) is not state or state['generation'] != generation:
                raise ValueError('입력 또는 가사 편집 내용이 변경됐습니다. 현재 내용을 다시 확인하세요.')

        try:
            if callable(paths):
                paths = paths()  # Resolve GUI uploads after reserving this event.
            current = self._inputs(paths)
            with self._lock:
                check_generation()
                if current != state['original_inputs'] or bool(cancelled and cancelled()):
                    raise ValueError('입력 또는 가사 후보가 변경됐습니다. 후보를 다시 만드세요.')
            # The immutable output belongs only to this request. A concurrent edit
            # can invalidate the pending activation while hashing or writing it.
            accepted = self._artifacts.write_accepted(
                state['folder'], state['evidence'], paths, current, text, len(words))
            if current != self._inputs(paths):
                raise ValueError('가사 확정 중 원본 입력이 변경됐습니다.')
            with self._lock:
                check_generation()
                if (cancelled and cancelled()) or (commit_if_current and not commit_if_current()):
                    raise InterruptedError('입력이 변경되어 이전 가사 확정을 적용하지 않습니다.')
                view_token = f"{state['id']}.{uuid4()}"
                state.update(accepted_path=accepted['path'], accepted_text=text, view_token=view_token)
                return {**accepted, 'view_token': view_token}
        finally:
            with self._lock:
                if self._sessions.get(session_id) is state and state['generation'] == generation:
                    state.pop('pending_text', None)

    def resolve(self, session_id, paths):
        """Use an accepted source only while all three original selections match."""
        with self._lock:
            state = self._sessions.get(session_id)
            accepted = state.get('accepted_path') if state else None
            if not accepted:
                return tuple(paths)
        if state['original_inputs'] != self._inputs(paths):
            raise ValueError('확정한 가사와 현재 입력이 다릅니다. 가사 후보를 다시 확인하세요.')
        effective = (paths[0], accepted, paths[2])
        self._artifacts.validate_accepted(effective)
        with self._lock:
            if self._sessions.get(session_id) is not state or state.get('accepted_path') != accepted:
                raise ValueError('입력을 검사하는 동안 확정한 가사 선택이 변경됐습니다.')
            return effective
