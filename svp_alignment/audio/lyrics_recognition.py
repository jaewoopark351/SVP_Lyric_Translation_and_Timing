"""Prepare editable full-WAV recognition evidence using the existing worker."""

from copy import deepcopy
import json
import math
from pathlib import Path

from .alignment import align_words
from .asr_reference import _observations
from .model_catalog import HEAVY_MODEL, qwen_language
from .models import ROOT, digest_file
from .transcript import clean_qwen_token, copy_words


RECOGNITION_PREPARATION_POLICY = 'full-asr-lyrics-review-v1'


def _checkpoint(cancelled):
    if cancelled is not None and cancelled():
        raise InterruptedError('가사 인식 준비가 취소됐습니다.')


def _workspace(value):
    absolute = Path(value).absolute()
    resolved = absolute.resolve()
    root = (ROOT / 'work').resolve()
    if resolved != absolute or resolved == root or not resolved.is_relative_to(root):
        raise ValueError('가사 인식 자료는 프로젝트 work의 개별 작업 폴더에 저장해야 합니다.')
    return resolved


def _raw_evidence(provenance, workspace):
    path = Path(provenance.get('raw_observations_path', ''))
    resolved = path.resolve(strict=True)
    if (path.absolute() != resolved or path.is_symlink()
            or resolved.name != 'asr-observations.json'
            or resolved.parent.parent != workspace / 'audio'
            or not resolved.parent.name.startswith('attempt-')
            or not resolved.is_file()):
        raise ValueError('전곡 인식 원시 자료는 해당 작업의 audio/attempt 폴더에 있어야 합니다.')
    digest = digest_file(resolved)
    if digest != provenance.get('raw_observations_sha256'):
        raise ValueError('전곡 인식 원시 자료의 해시가 관측 이력과 다릅니다.')
    raw = json.loads(resolved.read_text(encoding='utf-8'))
    return raw, dict(path=str(resolved), sha256=digest)


def recognize_lyrics(wav_path, reference_words, workspace, *, language='auto',
                     progress=None, cancelled=None):
    """Return unaccepted recognized text and raw units, never accepted lyrics.

    ``auto`` retains the worker's reference-based ASCII/Hangul language choice.
    The existing worker needs at least one reference token; other supported
    languages must be selected explicitly. It processes the full WAV and owns
    model resources, cancellation and cache reuse. SDK chunk offsets are already
    in the raw units and are never reapplied here.
    """
    _checkpoint(cancelled)
    words = copy_words(reference_words)
    qwen_language(words, language)  # Validate before launching an expensive worker.
    workspace = _workspace(workspace)
    wav = Path(wav_path).resolve(strict=True)
    _, provenance = align_words(wav, words, workspace, language=language,
                                model_choice=HEAVY_MODEL, progress=progress, cancelled=cancelled)
    _checkpoint(cancelled)
    if provenance.get('model_id') != HEAVY_MODEL or digest_file(wav) != provenance.get('wav_sha256'):
        raise ValueError('가사 인식 모델 또는 원본 WAV 해시가 요청과 다릅니다.')
    raw, evidence = _raw_evidence(provenance, workspace)
    recognition = provenance.get('recognition') or {}
    text, units = raw.get('recognized_text'), raw.get('items')
    duration = raw.get('duration')
    if (not isinstance(text, str) or not isinstance(units, list)
            or isinstance(duration, bool) or not isinstance(duration, (int, float))
            or not math.isfinite(duration) or duration <= 0
            or duration != provenance.get('audio', {}).get('duration')
            or text != recognition.get('recognized_text')):
        raise ValueError('전곡 인식문·관측 단위·WAV 길이가 저장된 근거와 다릅니다.')
    if any(not isinstance(unit, dict) or not isinstance(unit.get('text'), str) for unit in units):
        raise ValueError('전곡 인식 단위에 원시 문자열이 필요합니다.')
    observations = _observations(units, float(duration))
    timing_issues = [dict(unit_index=item['index'], reason=item['issue'])
                     for item in observations if item['issue']]
    valid_indices = [item['index'] for item in observations if not item['issue']]
    normalized_text = ''.join(c for c in clean_qwen_token(text) if c.isalnum())
    normalized_units = ''.join(''.join(c for c in clean_qwen_token(unit['text']) if c.isalnum())
                               for unit in units)
    issues = []
    if normalized_text != normalized_units:
        issues.append('RECOGNIZED_TEXT_AND_UNIT_PATH_DIFFER')
    if not normalized_text:
        issues.append('EMPTY_RECOGNITION')
    _checkpoint(cancelled)
    if digest_file(Path(evidence['path'])) != evidence['sha256']:
        raise ValueError('전곡 인식 자료가 읽는 동안 변경됐습니다.')
    return dict(policy=RECOGNITION_PREPARATION_POLICY, status='REVIEW_REQUIRED',
                recognized_text=text, recognized_units=deepcopy(units),
                recognized_language=raw.get('recognized_language'), duration_s=duration,
                provenance=deepcopy(provenance), raw_evidence=evidence,
                timing_issues=timing_issues, timing_valid_unit_indices=valid_indices,
                issues=issues, listening='NOT_RUN', overall='NOT_VERIFIED')
