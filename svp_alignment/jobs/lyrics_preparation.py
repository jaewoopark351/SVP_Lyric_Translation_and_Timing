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

    def reset(self, session_id):
        with self._lock:
            self._sessions.pop(session_id, None)

    def edit(self, session_id, token):
        """Detach an accepted version when its displayed candidate is edited."""
        with self._lock:
            state = self._sessions.get(session_id)
            if not state or state['id'] != token:
                return False
            state.pop('accepted_path', None)
            state['generation'] = state.get('generation', 0) + 1
            return True

    def _current(self, session_id, token):
        with self._lock:
            return self._sessions.get(session_id, {}).get('id') == token

    def prepare(self, session_id, paths, *, language='auto', progress=None, cancelled=None):
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError('브라우저 세션이 필요합니다.')
        original = self._inputs(paths)
        token = str(uuid4())
        with self._lock:
            self._sessions[session_id] = {'id': token, 'original_inputs': original}

        def stopped():
            return not self._current(session_id, token) or bool(cancelled and cancelled())

        try:
            folder = self._artifacts.create_preparation(token)
            if self._recognizer is None:
                from ..audio.lyrics_recognition import recognize_lyrics
                recognize = recognize_lyrics
            else:
                recognize = self._recognizer
            source = read_text(paths[1])
            recognition = recognize(paths[2], parse_words(source), folder / 'audio',
                                    language=language, progress=progress, cancelled=stopped)
            if stopped():
                raise InterruptedError('입력이 변경되어 이전 가사 후보를 적용하지 않습니다.')
            candidate = reconcile_lyrics(
                source, recognition['recognized_text'],
                recognized_units=recognition.get('recognized_units'),
                duration=recognition.get('duration_s'))
            if original != self._inputs(paths):
                raise ValueError('가사 후보를 만드는 동안 입력 파일이 변경됐습니다.')
            evidence = {'schema': 1, 'id': token, 'original_inputs': original,
                        'recognition': recognition, 'reconciliation': candidate,
                        'status': 'REVIEW_REQUIRED', 'overall': 'NOT_VERIFIED'}
            self._artifacts.write_preparation(folder, evidence)
            with self._lock:
                if not self._current(session_id, token):
                    raise InterruptedError('다른 입력으로 변경된 가사 후보입니다.')
                self._sessions[session_id].update(evidence=evidence, folder=str(folder))
            return deepcopy(evidence)
        except BaseException:
            with self._lock:
                if self._current(session_id, token):
                    self._sessions.pop(session_id, None)
            raise

    def accept(self, session_id, token, paths, text, *, confirmed=False, cancelled=None):
        if confirmed is not True:
            raise ValueError('전곡 가사·반복과 인식 오류를 검토한 뒤 확인란을 선택하세요.')
        if not isinstance(text, str) or len(text.encode('utf-8')) > 1_000_000:
            raise ValueError('확정 가사는 1 MB 이하의 텍스트여야 합니다.')
        words = parse_words(text)
        with self._lock:
            initial = self._sessions.get(session_id, {})
            generation = initial.get('generation', 0)
        current = self._inputs(paths)
        with self._lock:
            state = self._sessions.get(session_id)
            if (not state or state['id'] != token or 'evidence' not in state
                    or state.get('generation', 0) != generation
                    or state['original_inputs'] != current or bool(cancelled and cancelled())):
                raise ValueError('입력 또는 가사 후보가 변경됐습니다. 후보를 다시 만드세요.')
            accepted = self._artifacts.write_accepted(
                state['folder'], state['evidence'], paths, current, text, len(words))
            if current != self._inputs(paths):
                raise ValueError('가사 확정 중 원본 입력이 변경됐습니다.')
            if cancelled and cancelled():
                raise InterruptedError('입력이 변경되어 이전 가사 확정을 적용하지 않습니다.')
            state['accepted_path'] = accepted['path']
            return accepted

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
            return effective
