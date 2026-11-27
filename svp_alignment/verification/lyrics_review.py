"""Validate the lineage of an explicitly reviewed, immutable lyric source."""

import json
from pathlib import Path
from uuid import UUID

from .preservation import file_hash
from ..alignment.source_lyrics import read_words


SCHEMA = 'reviewed-lyrics-v1'


def reviewed_lyrics(paths):
    """Return verified lineage, or None for an ordinary uploaded TXT.

    Only the preparation store's dedicated path layout is interpreted as a
    reviewed source. A missing/corrupt sidecar there must fail closed.
    """
    paths = tuple(Path(value).resolve(strict=True) for value in paths)
    txt = paths[1]
    if (len(txt.parents) < 5 or txt.parents[2].name != 'lyrics-preparation'
            or txt.parents[3].name != 'work'):
        return None
    parent = txt.parent
    try:
        if (txt.name != 'lyrics.txt' or not parent.name.startswith('accepted-')
                or UUID(parent.name[9:]).version != 4
                or UUID(parent.parent.name).version != 4):
            raise ValueError('확정 가사 저장 경로가 다릅니다.')
        manifest = parent / 'review.json'
        if (manifest.is_symlink() or manifest.resolve() != manifest.absolute()
                or manifest.stat().st_size > 256_000):
            raise ValueError('확정 가사 출처 파일이 올바르지 않습니다.')
        data = json.loads(manifest.read_text(encoding='utf-8'))
        if (data.get('schema') != SCHEMA or data.get('confirmed') is not True
                or data.get('confirmation') != 'explicit-text-review'
                or data.get('accepted_sha256') != file_hash(txt)
                or data.get('accepted_word_count') != len(read_words(txt))):
            raise ValueError('확정 가사와 검토 기록이 일치하지 않습니다.')
        original = data.get('original_inputs')
        if not isinstance(original, list) or len(original) != 3:
            raise ValueError('검토 전 원본 세 파일 기록이 없습니다.')
        for index, entry in enumerate(original):
            original_path = Path(entry['path']).resolve(strict=True)
            if (original_path.suffix.lower() != ('.svp', '.txt', '.wav')[index]
                    or file_hash(original_path) != entry['sha256']):
                raise ValueError('검토 전 원본 파일이 변경됐습니다.')
            if index != 1 and file_hash(paths[index]) != entry['sha256']:
                raise ValueError('확정 가사와 SVP·WAV의 출처가 다릅니다.')
        evidence = data.get('preparation_evidence')
        if not isinstance(evidence, dict):
            raise ValueError('가사 후보의 출처가 없습니다.')
        evidence_path = Path(evidence['path'])
        expected = parent.parent / 'preparation.json'
        if (evidence_path != expected or expected.is_symlink()
                or expected.resolve() != expected.absolute()
                or file_hash(expected) != evidence.get('sha256')):
            raise ValueError('가사 후보의 증거가 변경됐습니다.')
        return {**data, 'manifest_path': str(manifest),
                'manifest_sha256': file_hash(manifest)}
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ValueError('확정 가사 출처 검증 실패: ' + str(error)) from error
