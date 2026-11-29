"""Server-owned upload selections; file storage remains the upload store's responsibility."""

from threading import RLock
from uuid import uuid4


INPUT_KINDS = ('svp', 'txt', 'wav')
_LABELS = {'svp': 'SVP', 'txt': 'TXT', 'wav': 'WAV'}


class InputSelectionRegistry:
    """Bind each current browser file selection to one immutable stored path.

    Tokens belong to one session and one input kind. Replacing or clearing a
    selection makes an in-flight save unable to restore the previous selection.
    Manually uploaded files are independent. A recovered job binds all three
    saved files together until the user clears or chooses a file.
    """

    def __init__(self):
        self._sessions = {}
        self._lock = RLock()

    @staticmethod
    def _session(session_id):
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError('브라우저 세션 정보가 필요합니다.')
        return session_id

    @staticmethod
    def _kind(kind):
        if kind not in INPUT_KINDS:
            raise ValueError('입력 종류는 svp, txt, wav 중 하나여야 합니다.')
        return kind

    @staticmethod
    def _source(value):
        return str(value or '').strip() or None

    @staticmethod
    def _detach_restored(selections):
        # Recovered files have empty browser controls. A new manual upload
        # starts a visible selection instead of mixing it with invisible files.
        if any(item['token'] is None for item in selections.values()):
            selections.clear()

    def begin(self, session_id, kind, source):
        """Record a pending selection and return a unique token for its save."""
        session_id, kind = self._session(session_id), self._kind(kind)
        source = self._source(source)
        token = uuid4().hex
        with self._lock:
            selections = self._sessions.setdefault(session_id, {})
            self._detach_restored(selections)
            selections[kind] = {
                'token': token, 'source': source, 'stored_path': None,
            }
        return token

    def bind(self, session_id, kind, token, stored_path):
        """Finish the current selection only; stale saves have no side effects."""
        session_id, kind = self._session(session_id), self._kind(kind)
        with self._lock:
            selection = self._sessions.get(session_id, {}).get(kind)
            if selection is None or selection['token'] != token or selection['source'] is None:
                return False
            stored_path = self._source(stored_path)
            if stored_path is None:
                raise ValueError('업로드한 파일의 저장 경로가 필요합니다.')
            if selection['stored_path'] is not None:
                return selection['stored_path'] == stored_path
            selection['stored_path'] = stored_path
            return True

    def restore(self, session_id, stored_paths, *, current):
        """Bind a recovered job's checked copies to its three empty file controls."""
        session_id = self._session(session_id)
        if len(stored_paths) != len(INPUT_KINDS) or not all(stored_paths):
            raise ValueError('복원할 SVP, TXT, WAV 보관 경로가 필요합니다.')
        with self._lock:
            if not current():
                raise InterruptedError('입력이 변경되어 이전 작업의 파일 복원을 중단했습니다.')
            self._sessions[session_id] = {
                kind: {'token': None, 'source': None, 'stored_path': str(path)}
                for kind, path in zip(INPUT_KINDS, stored_paths)
            }

    def _resolve(self, session_id, kind, source):
        selection = self._sessions.get(session_id, {}).get(kind)
        label = _LABELS[kind]
        if selection is not None and selection['source'] == source and selection['stored_path']:
            return selection['stored_path']
        if source is None or selection is None or selection['source'] is None:
            raise ValueError(f'{label} 파일을 업로드하세요.')
        if selection['source'] != source:
            raise ValueError(f'{label} 파일 선택이 변경됐습니다. 업로드 완료 후 입력 검사를 다시 실행하세요.')
        raise ValueError(f'{label} 파일을 저장하고 있습니다. 업로드 완료 후 입력 검사를 실행하세요.')

    def resolve(self, session_id, sources):
        """Return SVP, TXT, WAV stored paths only for three current ready files."""
        session_id = self._session(session_id)
        if isinstance(sources, (str, bytes)):
            raise ValueError('SVP, TXT, WAV 파일을 순서대로 세 개 지정해야 합니다.')
        try:
            sources = tuple(self._source(value) for value in sources)
        except TypeError as error:
            raise ValueError('SVP, TXT, WAV 파일을 순서대로 세 개 지정해야 합니다.') from error
        if len(sources) != len(INPUT_KINDS):
            raise ValueError('SVP, TXT, WAV 파일을 순서대로 세 개 지정해야 합니다.')
        with self._lock:
            return tuple(self._resolve(session_id, kind, source)
                         for kind, source in zip(INPUT_KINDS, sources))

    def resolve_one(self, session_id, kind, source):
        """Resolve one current ready upload for read-only SVP track discovery."""
        session_id, kind = self._session(session_id), self._kind(kind)
        source = self._source(source)
        with self._lock:
            return self._resolve(session_id, kind, source)

    def clear(self, session_id, kind):
        """Clear a manual selection or detach the set restored with a job."""
        session_id, kind = self._session(session_id), self._kind(kind)
        with self._lock:
            selections = self._sessions.get(session_id)
            if selections is not None:
                self._detach_restored(selections)
                selections.pop(kind, None)
                if not selections:
                    self._sessions.pop(session_id, None)

    def reset(self, session_id, *, current=None):
        """Detach all previous selections before loading another job."""
        session_id = self._session(session_id)
        with self._lock:
            if current is None or current():
                self._sessions.pop(session_id, None)
