"""Own immutable source-review files, their layout and durable serialization."""

from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from uuid import UUID, uuid4

from ..alignment.source_lyrics import UPLOADED_TXT_REVIEW, parse_words, read_text
from ..verification.lyrics_review import SCHEMA, reviewed_lyrics
from ..verification.preservation import file_hash


def _textarea_text(text):
    return text.replace('\r\n', '\n').replace('\r', '\n')


class LyricsPreparationArtifacts:
    """Persist review evidence without selecting a browser's effective source.

    The service owns confirmation, generations and cancellation. File creation
    is immutable, so an interrupted operation may leave an unselected artifact;
    neither earlier versions nor original inputs are removed or overwritten.
    """

    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        self.storage = self.root / 'work' / 'lyrics-preparation'

    def _guard(self, path):
        path = Path(path)
        resolved = path.resolve()
        if not resolved.is_relative_to(self.root) or resolved != path.absolute():
            raise ValueError('가사 검토 파일은 프로젝트 내부의 일반 경로에만 보관합니다.')
        return resolved

    def _preparation_folder(self, folder):
        folder = self._guard(folder)
        if folder.parent != self.storage or UUID(folder.name).version != 4:
            raise ValueError('가사 후보 저장 경로가 다릅니다.')
        return folder

    @staticmethod
    def input_fingerprints(paths):
        """Read file identities; the service decides when comparisons commit."""
        paths = tuple(Path(value).resolve(strict=True) for value in paths)
        if (len(paths) != 3 or any(not path.is_file() for path in paths)
                or tuple(path.suffix.lower() for path in paths) != ('.svp', '.txt', '.wav')):
            raise ValueError('원본 SVP·TXT·WAV 세 파일이 필요합니다.')
        return [{'path': str(path), 'sha256': file_hash(path)} for path in paths]

    def _write_json(self, path, value):
        path = self._guard(path)
        with path.open('x', encoding='utf-8', newline='\n') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())

    def create_preparation(self, token):
        folder = self._preparation_folder(self.storage / token)
        self._guard(self.storage).mkdir(parents=True, exist_ok=True)
        folder.mkdir(exist_ok=False)
        return folder

    def write_preparation(self, folder, evidence):
        folder = self._preparation_folder(folder)
        self._write_json(folder / 'preparation.json', evidence)

    def write_accepted(self, folder, evidence, paths, original_inputs, text, word_count):
        """Write a reviewed version; activation remains a service commit."""
        folder = self._preparation_folder(folder)
        preparation_path = self._guard(folder / 'preparation.json')
        if json.loads(preparation_path.read_text(encoding='utf-8')) != evidence:
            raise ValueError('가사 후보의 증거 파일이 변경됐습니다.')
        accepted_folder = self._guard(folder / ('accepted-' + str(uuid4())))
        accepted_folder.mkdir(exist_ok=False)
        accepted = accepted_folder / 'lyrics.txt'
        with accepted.open('x', encoding='utf-8', newline='') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        original_text = read_text(paths[1])
        from_txt = evidence.get('source') == 'uploaded_txt'
        initial_text = original_text if from_txt else evidence['reconciliation']['candidate_text']
        metadata = {
            'schema': SCHEMA, 'preparation_id': evidence['id'],
            'original_inputs': original_inputs,
            'original_word_count': len(parse_words(original_text, allow_empty=from_txt)),
            'accepted_word_count': word_count, 'accepted_sha256': file_hash(accepted),
            'candidate_edited': _textarea_text(text) != _textarea_text(initial_text),
            'confirmation': 'explicit-text-review', 'confirmed': True,
            'confirmed_at': datetime.now(timezone.utc).isoformat(),
            'source': (UPLOADED_TXT_REVIEW if from_txt
                       else 'ASR candidate + explicit text review'),
            'preparation_evidence': {'path': str(preparation_path),
                                     'sha256': file_hash(preparation_path)},
            'overall': 'NOT_VERIFIED',
        }
        self._write_json(accepted_folder / 'review.json', metadata)
        self.validate_accepted((paths[0], accepted, paths[2]))
        return {**deepcopy(metadata), 'path': str(accepted)}

    def validate_accepted(self, paths):
        """A selected stored source must remain within this owner's layout."""
        txt = self._guard(paths[1])
        self._preparation_folder(txt.parent.parent)
        result = reviewed_lyrics(paths)
        if result is None:
            raise ValueError('확정 가사 저장 경로와 출처를 확인할 수 없습니다.')
        return result
