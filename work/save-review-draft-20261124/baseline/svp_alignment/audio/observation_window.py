"""Own sample-exact MMS search windows and restore measured source timestamps."""

from copy import deepcopy
import json
import math

from .mms_normalization import observed_ctc_units
from .model_catalog import MULTILINGUAL_MODEL
from .waveform import MODEL_RATE, RECEPTIVE_SAMPLES


OBSERVATION_WINDOW_POLICY = 'mms-source-sample-window-v1'


def canonical_window(value, model_id):
    if value is None:
        return None
    if model_id != MULTILINGUAL_MODEL:
        raise ValueError('오디오 관측 구간은 MMS FA 모델에서만 사용할 수 있습니다.')
    if not isinstance(value, dict) or set(value) != {'start_s', 'end_s'}:
        raise ValueError('오디오 관측 구간에는 start_s와 end_s가 필요합니다.')
    start, end = value['start_s'], value['end_s']
    if (any(isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item)
            for item in (start, end)) or not 0 <= start < end):
        raise ValueError('오디오 관측 구간은 유한한 0 이상 시작·증가하는 종료 시각이어야 합니다.')
    return {'start_s': float(start), 'end_s': float(end)}


def _window_metadata(metadata, requested):
    duration = metadata['duration']
    frames, rate = metadata['frames'], metadata['sample_rate']
    if (isinstance(duration, bool) or not isinstance(duration, (int, float))
            or not math.isfinite(duration) or duration <= 0
            or type(frames) is not int or type(rate) is not int or frames <= 0 or rate <= 0
            or metadata['model_sample_rate'] != MODEL_RATE):
        raise ValueError('오디오 관측 구간의 원본 WAV 정보가 올바르지 않습니다.')
    samples = (frames * MODEL_RATE + rate - 1) // rate
    first = min(samples, math.floor(min(duration, requested['start_s']) * MODEL_RATE))
    stop = min(samples, math.ceil(min(duration, requested['end_s']) * MODEL_RATE))
    offset = first / MODEL_RATE
    local_duration = min((stop - first) / MODEL_RATE, duration - offset)
    if stop - first < RECEPTIVE_SAMPLES or local_duration <= 0:
        raise ValueError('오디오 관측 구간에는 WAV 안의 최소 0.025초 신호가 필요합니다.')
    return dict(policy=OBSERVATION_WINDOW_POLICY, basis='original-score-search-window',
                requested=requested, sample_rate=MODEL_RATE, source_sample_count=samples,
                start_sample=first, stop_sample=stop, applied_offset_s=offset,
                duration_s=local_duration, end_s=offset + local_duration)


def crop_observation_window(audio, metadata, requested):
    """Slice the actual resampled array without changing full-source metadata."""
    if requested is None:
        return audio, None
    descriptor = _window_metadata(metadata, requested)
    if len(audio) != descriptor['source_sample_count']:
        raise ValueError('오디오 관측 구간의 재생 샘플 수가 원본 WAV 정보와 다릅니다.')
    return audio[descriptor['start_sample']:descriptor['stop_sample']], descriptor


def rebase_ctc_observations(words, descriptor, source_duration):
    """Translate measured char times once, then rebuild all derived ranges."""
    result = deepcopy(words)
    offset, duration = descriptor['applied_offset_s'], descriptor['duration_s']
    for word in result:
        chars = word.get('chars', [])
        if not chars:
            continue
        for char in chars:
            start, end = char['start'], char['end']
            if not 0 <= start < end <= duration:
                raise ValueError('CTC 문자 관측이 실제 오디오 관측 구간을 벗어났습니다.')
            char['start'] = min(source_duration, offset + start)
            char['end'] = min(source_duration, offset + end)
        word['start'], word['end'] = chars[0]['start'], chars[-1]['end']
        if word.get('normalization_units'):
            word['observed_units'] = observed_ctc_units(word, chars)
    return result


def validate_window_result(result, requested):
    """Reject stale crop metadata or observations outside the actual sample slice."""
    provenance = result['provenance']
    actual = provenance.get('observation_window')
    if requested is None:
        if actual is not None:
            raise ValueError('요청하지 않은 오디오 관측 구간의 결과입니다.')
        return
    if provenance.get('model_id') != MULTILINGUAL_MODEL:
        raise ValueError('오디오 관측 구간의 결과 모델이 MMS FA가 아닙니다.')
    expected = _window_metadata(provenance['audio'], requested)
    if json.dumps(actual, sort_keys=True, allow_nan=False) != json.dumps(expected, sort_keys=True, allow_nan=False):
        raise ValueError('오디오 관측 구간의 요청·샘플 오프셋 근거가 다릅니다.')
    start, end = expected['applied_offset_s'], expected['end_s']
    for word in result['words']:
        for char in word.get('chars', []):
            if not start <= char['start'] < char['end'] <= end:
                raise ValueError('CTC 문자 관측이 원본 WAV의 실제 관측 구간 밖입니다.')
