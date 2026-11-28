"""Own ASR model/device lifetime and delegate immutable evidence publication."""

import gc
import importlib
from importlib.metadata import PackageNotFoundError, version
import math

from .asr_cache import ASR_MODEL
# Compatibility aliases retain existing callers and mock paths after publication
# moves to the evidence owner. Model cleanup remains local to this runtime.
from .asr_observations import _raw_items, _raw_number, _write_observations
from .korean_aligner import KoreanSyllableAligner
from .model_catalog import QWEN_MODEL, qwen_language
from .transcript import QWEN_KOREAN_UNITS
from .waveform import MODEL_RATE

ASR_MAX_NEW_TOKENS = 4096
MAX_AUDIO_SECONDS = 300.0


def _field(item, name):
    return item.get(name) if isinstance(item, dict) else getattr(item, name, None)


def align_asr(audio, words, model_path, aligner_path, language, duration, progress,
              observations_path=None, *, performance_mode=None):
    """Keep TXT authoritative; use ASR times only where reference mapping succeeds."""
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
        raise ValueError('Qwen ASR에 제공된 WAV 재생 길이가 올바르지 않습니다.')
    if duration > MAX_AUDIO_SECONDS and not performance_mode:
        raise ValueError('Qwen ASR 모델은 이 앱에서 최대 300초 WAV를 지원합니다. 긴 곡은 MMS FA 또는 영어 Large를 선택하세요.')
    import torch
    try:
        from qwen_asr import Qwen3ASRModel
    except ImportError as error:
        raise RuntimeError('Qwen ASR 모델에는 requirements.txt의 qwen-asr와 관련 패키지가 필요합니다.') from error
    from .asr_reference import map_recognition

    try:
        sdk_module = importlib.import_module('qwen_asr.inference.qwen3_asr')
    except ImportError:
        sdk_module = None
    timestamps = performance_mode != 'text'
    chunk_seconds = getattr(sdk_module, 'MAX_FORCE_ALIGN_INPUT_SECONDS', None) if timestamps else None
    try:
        sdk_version = version('qwen-asr')
    except PackageNotFoundError:
        sdk_version = None

    language_name = qwen_language(words, language) if timestamps else None
    device = 'cuda:0' if torch.cuda.is_available() else 'cpu'
    torch.set_num_threads(min(8, max(1, torch.get_num_threads())))

    def compute(selected_device):
        model = None
        try:
            model_label = 'Qwen3 ASR 1.7B + ForcedAligner 0.6B' if timestamps else 'Qwen3 ASR 1.7B'
            progress(model_label + ' 읽기 · ' + selected_device, 0.22)
            dtype = (torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
                     ) if selected_device.startswith('cuda') else torch.float32
            model_kwargs = {'dtype': dtype, 'device_map': selected_device,
                            'attn_implementation': 'sdpa', 'local_files_only': True}
            model = Qwen3ASRModel.from_pretrained(
                str(model_path), forced_aligner=str(aligner_path) if timestamps else None,
                forced_aligner_kwargs=model_kwargs.copy(),
                max_inference_batch_size=1, max_new_tokens=ASR_MAX_NEW_TOKENS,
                **model_kwargs)
            if language_name == 'Korean':
                model.forced_aligner = KoreanSyllableAligner(model.forced_aligner)
            progress('Qwen ASR 보컬 인식 · ' + (language_name or '자동 언어 감지'), 0.4)
            with torch.inference_mode():
                results = model.transcribe(audio=(audio, MODEL_RATE), language=language_name,
                                           return_time_stamps=timestamps)
            if len(results) != 1:
                raise ValueError('Qwen ASR의 오디오 결과 개수가 입력과 다릅니다.')
            result = results[0]
            stamps = _field(result, 'time_stamps')
            items = _field(stamps, 'items') if stamps is not None else []
            if items is None:
                raise ValueError('Qwen ASR가 인식 단어의 관측 시각을 반환하지 않았습니다.')
            # Serialize values before model cleanup. A CPU retry never replaces
            # a raw observation file because publication happens only below.
            return (str(_field(result, 'text') or ''),
                    str(_field(result, 'language') or language_name or ''), _raw_items(items))
        finally:
            del model
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    try:
        recognized_text, recognized_language, items = compute(device)
    except torch.cuda.OutOfMemoryError:
        if device == 'cpu':
            raise
        progress('GPU 메모리가 부족하여 Qwen ASR를 CPU로 다시 계산합니다.', 0.22)
        gc.collect()
        torch.cuda.empty_cache()
        device = 'cpu'
        recognized_text, recognized_language, items = compute(device)

    metadata = {'asr_model_id': ASR_MODEL, 'aligner_model_id': QWEN_MODEL if timestamps else None,
                'recognized_text': recognized_text, 'recognized_language': recognized_language,
                'recognized_word_count': len(items), 'recognized_unit_count': len(items),
                'source_word_count': len(words),
                'max_new_tokens': ASR_MAX_NEW_TOKENS, 'max_inference_batch_size': 1,
                'backend': 'transformers', 'qwen_asr_version': sdk_version,
                'korean_units': QWEN_KOREAN_UNITS if language_name == 'Korean' else None,
                'timestamp_chunk_seconds': chunk_seconds}
    if observations_path is not None:
        raw_path, raw_hash = _write_observations(observations_path, items, duration, language_name,
                                                recognized_text, recognized_language)
        metadata.update(raw_observations_path=raw_path, raw_observations_sha256=raw_hash)
    progress('ASR 인식문 대조 준비' if performance_mode else 'ASR 인식 결과를 원본 TXT의 단어·순서·반복과 대조', 0.9)
    # A comparison job consumes the raw transcript and SDK units. Its source
    # subset is determined afterwards, before the requested alignment runs.
    mapped = map_recognition(words, [] if performance_mode else items, duration)
    metadata.update({name.lower() + '_word_count':
                     sum(word.get('recognition_status') == name for word in mapped)
                     for name in ('MATCHED', 'UNMATCHED', 'AMBIGUOUS', 'INVALID_OBSERVATION')})
    return mapped, device, metadata
