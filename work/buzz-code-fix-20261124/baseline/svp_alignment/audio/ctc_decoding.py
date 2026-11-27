"""Align normalized source tokens to measured CTC character spans and scores."""

from .model_catalog import ENGLISH_MODELS
from .mms_normalization import observed_ctc_units
from .waveform import FRAME_CENTER, FRAME_SAMPLES, MODEL_RATE


def decode_words(posterior, labels, words, model_id, duration):
    """Align supported normalized text while keeping unsupported tokens in place."""
    import numpy as np
    import torch
    import torchaudio

    dictionary = {label: index for index, label in enumerate(labels)}
    target, word_targets = [], []
    for word in words:
        text = word['normalized'].upper() if model_id in ENGLISH_MODELS else word['normalized']
        if not text:
            word_targets.append(None)
            continue
        if target and '|' in dictionary:
            target.append(dictionary['|'])
        start = len(target)
        try:
            target.extend(dictionary[character] for character in text)
        except KeyError as error:
            raise ValueError('정규화된 가사에 모델이 지원하지 않는 문자가 있습니다.') from error
        word_targets.append((start, len(target)))
    required = len(target) + sum(left == right for left, right in zip(target, target[1:]))
    if len(posterior) < required:
        raise ValueError('WAV 길이에 비해 가사 문자가 너무 많아 정렬할 수 없습니다.')
    emission = torch.from_numpy(np.asarray(posterior, dtype=np.float32)).unsqueeze(0)
    transcript = torch.tensor(target, dtype=torch.int64).unsqueeze(0)
    path, scores = torchaudio.functional.forced_align(emission, transcript, blank=0)
    spans = torchaudio.functional.merge_tokens(path[0], scores[0].exp(), blank=0)
    if [span.token for span in spans] != target:
        raise ValueError('CTC 정렬 결과가 입력 가사 문자 순서를 보존하지 않습니다.')
    aligned = []
    for word, indices in zip(words, word_targets):
        if indices is None:
            aligned.append({**word, 'start': None, 'end': None, 'p': 0.0, 'chars': []})
            continue
        chars = [{'char': labels[span.token].lower(), 'label': labels[span.token].lower(),
                  'start': min(duration, round((span.start * FRAME_SAMPLES + FRAME_CENTER) / MODEL_RATE, 5)),
                  'end': min(duration, round((span.end * FRAME_SAMPLES + FRAME_CENTER) / MODEL_RATE, 5)),
                  'p': round(float(span.score), 6)} for span in spans[indices[0]:indices[1]]]
        item = {**word, 'start': chars[0]['start'], 'end': chars[-1]['end'],
                'p': round(float(np.mean([char['p'] for char in chars])), 6), 'chars': chars}
        if word.get('normalization_units'):
            item.update(observed_units=observed_ctc_units(word, chars), observation_method='CTC')
        aligned.append(item)
    return aligned
