"""Read and publish immutable raw ASR evidence inside project work."""

import hashlib
import json
import math
from pathlib import Path

from .asr_cache import ASR_MODEL
from .model_catalog import QWEN_MODEL
from .transcript import QWEN_KOREAN_UNITS


def _field(item, name):
    return item.get(name) if isinstance(item, dict) else getattr(item, name, None)


def _raw_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None if value is None else str(value)
    return number if math.isfinite(number) else repr(number)


def _raw_items(items):
    return [{'text': str(_field(item, 'text') or ''),
             'start_time': _raw_number(_field(item, 'start_time')),
             'end_time': _raw_number(_field(item, 'end_time'))} for item in items]


def read_recognition_evidence(path, expected_sha256, workspace):
    """Read the verified bytes from a worker attempt belonging to this workspace."""
    path = Path(path)
    resolved = path.resolve(strict=True)
    if (path.absolute() != resolved or path.is_symlink()
            or resolved.name != 'asr-observations.json'
            or resolved.parent.parent != workspace / 'audio'
            or not resolved.parent.name.startswith('attempt-')
            or not resolved.is_file()):
        raise ValueError('전곡 인식 원시 자료는 해당 작업의 audio/attempt 폴더에 있어야 합니다.')
    content = resolved.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    if digest != expected_sha256:
        raise ValueError('전곡 인식 원시 자료의 해시가 관측 이력과 다릅니다.')
    return json.loads(content.decode('utf-8')), dict(path=str(resolved), sha256=digest)


def _write_observations(path, items, duration, language, recognized_text, recognized_language):
    path = Path(path)
    work_root = Path(__file__).resolve().parents[2] / 'work'
    if path.resolve() != path.absolute() or not path.resolve().is_relative_to(work_root.resolve()):
        raise ValueError('Qwen ASR 관측 원시 자료는 프로젝트 work 내부에 저장해야 합니다.')
    payload = {'source': 'official-qwen-asr-returned-items-before-reference-mapping',
               'asr_model_id': ASR_MODEL, 'aligner_model_id': QWEN_MODEL if language is not None else None,
               'duration': duration, 'language': language,
               'korean_units': QWEN_KOREAN_UNITS if language == 'Korean' else None,
               'recognized_text': recognized_text, 'recognized_language': recognized_language,
               'items': items}
    serialized = json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2).encode('utf-8')
    with path.open('xb') as output:
        output.write(serialized)
    return str(path), hashlib.sha256(serialized).hexdigest()
