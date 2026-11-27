"""Own acoustic model/device lifetime and chunked emission inference."""

import gc

from .model_catalog import ENGLISH_MODELS
# Compatibility export: existing worker and mock paths keep their callable.
from .ctc_decoding import decode_words
from .waveform import FRAME_CENTER, FRAME_SAMPLES, MODEL_RATE, RECEPTIVE_SAMPLES


CHUNK_FRAMES = 650
CONTEXT_FRAMES = 150


def infer_emissions(audio, model_id, model_path, progress):
    import numpy as np
    import torch
    import torchaudio

    bundle = getattr(torchaudio.pipelines, model_id)
    options = {} if model_id in ENGLISH_MODELS else {'with_star': False}
    labels = bundle.get_labels() if model_id in ENGLISH_MODELS else bundle.get_labels(star=None)
    torch.set_num_threads(min(8, max(1, torch.get_num_threads())))
    requested_device = 'cuda:0' if torch.cuda.is_available() else 'cpu'

    def compute(device):
        model = None
        try:
            progress('음성 정렬 모델 읽기 · ' + device, 0.22)
            model = bundle.get_model(dl_kwargs={'model_dir': str(model_path.parent), 'progress': False}, **options)
            model = model.to(device).eval()
            frame_count = 1 + (len(audio) - RECEPTIVE_SAMPLES) // FRAME_SAMPLES
            segments = []
            with torch.inference_mode():
                for start in range(0, frame_count, CHUNK_FRAMES):
                    stop = min(frame_count, start + CHUNK_FRAMES)
                    first = max(0, start - CONTEXT_FRAMES)
                    last = min(frame_count, stop + CONTEXT_FRAMES)
                    signal = torch.from_numpy(audio[first * FRAME_SAMPLES:
                        (last - 1) * FRAME_SAMPLES + RECEPTIVE_SAMPLES]).unsqueeze(0)
                    emission, _ = model(signal.to(device))
                    if emission.shape[1] != last - first:
                        raise ValueError('음성 모델의 시간 프레임 간격이 예상과 다릅니다.')
                    segments.append(emission[0, start - first:stop - first].log_softmax(dim=-1).cpu().numpy())
                    progress(f'새 음성 관측 계산 {stop}/{frame_count} 프레임 · {device}',
                             0.25 + 0.6 * stop / frame_count)
            return np.concatenate(segments), labels, device
        finally:
            del model
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    try:
        return compute(requested_device)
    except torch.cuda.OutOfMemoryError:
        if requested_device == 'cpu':
            raise
        progress('GPU 메모리가 부족하여 CPU로 다시 계산합니다.', 0.22)
        gc.collect()
        torch.cuda.empty_cache()
        return compute('cpu')
