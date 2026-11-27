"""Execute Qwen alignment with owned model, device, and tensor lifetime."""

import gc

from .model_catalog import qwen_language
from .qwen_observations import _write_observations
from .qwen_reference import map_observations
from .transcript import qwen_alignment_text
from .waveform import MODEL_RATE

MAX_AUDIO_SECONDS = 300.0


def align_qwen(audio, words, model_path, language, duration, progress, observations_path=None):
    if duration > MAX_AUDIO_SECONDS:
        raise ValueError('Qwen 정렬 모델은 한 번에 최대 300초 WAV를 지원합니다. 긴 곡은 MMS FA 또는 영어 Large를 선택하세요.')
    import torch
    try:
        from qwen_asr import Qwen3ForcedAligner
    except ImportError as error:
        raise RuntimeError('Qwen 모델에는 requirements.txt의 qwen-asr와 관련 패키지가 필요합니다.') from error

    language_name = qwen_language(words, language)
    text = qwen_alignment_text(words, language_name)
    device = 'cuda:0' if torch.cuda.is_available() else 'cpu'
    torch.set_num_threads(min(8, max(1, torch.get_num_threads())))

    def compute(selected_device):
        aligner = None
        try:
            progress('Qwen3 ForcedAligner 0.6B 읽기 · ' + selected_device, 0.22)
            dtype = (torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
                     ) if selected_device.startswith('cuda') else torch.float32
            aligner = Qwen3ForcedAligner.from_pretrained(
                str(model_path), dtype=dtype, device_map=selected_device,
                attn_implementation='sdpa', local_files_only=True)
            progress('Qwen 가사 발음 시각 관측 · ' + language_name, 0.4)
            with torch.inference_mode():
                results = aligner.align(audio=(audio, MODEL_RATE), text=text, language=language_name)
            if len(results) != 1:
                raise ValueError('Qwen 정렬의 오디오 결과 개수가 입력과 다릅니다.')
            if observations_path is not None:
                _write_observations(observations_path, results[0].items, duration, language_name)
            progress('Qwen 관측 단위를 원문 가사 순서와 대조', 0.9)
            return map_observations(words, results[0].items, duration), selected_device
        finally:
            del aligner
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    try:
        return compute(device)
    except torch.cuda.OutOfMemoryError:
        if device == 'cpu':
            raise
        progress('GPU 메모리가 부족하여 Qwen을 CPU로 다시 계산합니다.', 0.22)
        gc.collect()
        torch.cuda.empty_cache()
        return compute('cpu')
