"""Compare exact-source Qwen unit requests using one cached GPU model."""

import gc
import json
import math
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from svp_alignment.alignment.general_lyrics import _observed_part_windows, read_words, source_syllable_parts
from svp_alignment.audio.model_catalog import QWEN_MODEL
from svp_alignment.audio.model_fingerprint import digest_file
from svp_alignment.audio.qwen_cache import cached_qwen, qwen_digest
from svp_alignment.audio.qwen_reference import map_observations
from svp_alignment.audio.transcript import clean_qwen_token, normalize_words, qwen_alignment_text
from svp_alignment.audio.waveform import MODEL_RATE, load_waveform


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def explicit_text(words):
    tokens = []
    for word in words:
        parts, cuts, basis = source_syllable_parts(word['source'])
        if basis in ('LEXICAL_INITIALISM', 'LEXICAL_REPEAT_ORTHOGRAPHY', 'HANGUL_MIXED_SCRIPT_INITIALISM'):
            selected = [clean_qwen_token(word['source'][first:last]) for first, last in zip(cuts, cuts[1:])]
        else:
            selected = re.findall(r'[\uac00-\ud7a3]|[^\uac00-\ud7a3]+', word['normalized'])
        assert ''.join(selected) == word['normalized'], (word, selected)
        tokens.extend(selected)
    return ' '.join(tokens)


def valid(item, duration):
    start, end = item['start_time'], item['end_time']
    return all(isinstance(value, (int, float)) and math.isfinite(value) for value in (start, end)) and 0 <= start < end <= duration


def summarize(words, raw, duration, offset):
    result = dict(raw_unit_count=len(raw), raw_valid_units=sum(valid(item, duration) for item in raw),
                  raw_zero_length_units=sum(item['start_time'] == item['end_time'] for item in raw),
                  raw_valid_normalized_characters=sum(len(clean_qwen_token(item['text'])) for item in raw if valid(item, duration)),
                  expected_normalized_characters=sum(len(word['normalized']) for word in words),
                  timing_accuracy='NOT_VERIFIED')
    try:
        mapped = map_observations(words, raw, duration)
    except ValueError as error:
        return dict(result, strict_mapping='FAIL', error=str(error), mapped_words=[])
    result.update(strict_mapping='PASS', valid_source_words=sum(word['status'] == 'AUTO' for word in mapped),
                  accepted_observed_units=sum(len(word['observed_units']) for word in mapped),
                  unknown_source_words=sum(word['status'] == 'UNKNOWN' for word in mapped))
    mapped_rows, candidate_count = [], 0
    for original, span in zip(words, mapped):
        parts, cuts, basis = source_syllable_parts(original['source'])
        windows = _observed_part_windows(original['source'], cuts, span) if span['status'] == 'AUTO' else {}
        candidate_count += len(windows)
        mapped_rows.append(dict(global_word_index=original['global_word_index'], source=span['source'],
                                line=span['line'], column=span['column'], status=span['status'], reason=span['reason'],
                                start_s=None if span['start'] is None else span['start'] + offset,
                                end_s=None if span['end'] is None else span['end'] + offset,
                                p=span['p'], candidate_basis=basis,
                                observed_units=[dict(text=unit['text'], start_s=unit['start'] + offset, end_s=unit['end'] + offset)
                                                for unit in span['observed_units']],
                                exact_candidate_windows=[dict(part=part, source_fragment=original['source'][cuts[part]:cuts[part + 1]],
                                                              start_s=values[0] + offset, end_s=values[1] + offset, p=values[2])
                                                         for part, values in windows.items()]))
    result.update(exact_source_candidate_windows=candidate_count, mapped_words=mapped_rows)
    return result


def main():
    import torch
    from qwen_asr import Qwen3ForcedAligner

    folder = Path(__file__).resolve().parent
    assert folder.parent == ROOT / 'work'
    source = Path(r'E:\동영상_편집\AI_커버\BTS(방탄소년단) - DNA ver 힝구')
    inputs = {'.wav': source / '1_BTS (방탄소년단) DNA_(Vocals).wav',
              '.txt': source / 'BTS (방탄소년단) DNA 가사.txt',
              '.svp': source / 'BTS (방탄소년단) DNA 여자 커버.svp'}
    hashes = {key: digest_file(path) for key, path in inputs.items()}
    assert hashes['.wav'] == 'e55c1e4259be717ffcf2ebac4e2cdd34117ada7f44bb8555533cb8937f5890a3'
    model_path = cached_qwen()
    assert model_path is not None, 'Cached model required; no network/download fallback.'
    fingerprint = qwen_digest(model_path)
    assert torch.cuda.is_available(), 'Authorized GPU pilot requires the available CUDA device.'
    signal, audio_info = load_waveform(inputs['.wav'])
    words = read_words(inputs['.txt'])
    windows = [('first_verse', 29.025, 42.2, (1, 4)),
               ('first_dna_drop', 87.75, 103.65, (22, 25)),
               ('second_dna_drop', 162.5, 182.2, (46, 49)),
               ('ending', 216.4, audio_info['duration'], (60, 66))]
    torch.set_num_threads(min(8, max(1, torch.get_num_threads())))
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    started = time.perf_counter()
    print('Loading one cached Qwen model on cuda:0', flush=True)
    aligner = Qwen3ForcedAligner.from_pretrained(str(model_path), dtype=dtype, device_map='cuda:0',
                                                attn_implementation='sdpa', local_files_only=True)
    print('Model loaded', flush=True)
    report = dict(model_id=QWEN_MODEL, model_path=str(model_path), model_fingerprint=fingerprint,
                  model_load_count=1, dtype=str(dtype), device='cuda:0', source_hashes_before=hashes,
                  source_paths={key: str(path) for key, path in inputs.items()}, source_audio=audio_info,
                  pilot_policy='explicit-dna-letters-repeat-segments-preserve-normalized-concatenation-v1',
                  timing_accuracy='NOT_VERIFIED', listening='NOT_RUN', studio='NOT_RUN', windows=[])
    try:
        for name, first, last, lines in windows:
            first_sample, stop_sample = round(first * MODEL_RATE), min(len(signal), round(last * MODEL_RATE))
            crop = signal[first_sample:stop_sample]
            offset, duration = first_sample / MODEL_RATE, len(crop) / MODEL_RATE
            chosen = [dict(word, global_word_index=word['word_index']) for word in words if lines[0] <= word['line'] <= lines[1]]
            normalized = normalize_words(chosen, QWEN_MODEL, 'kor')
            texts = dict(old=qwen_alignment_text(normalized, 'Korean'), new=explicit_text(normalized))
            expected_text = ''.join(word['normalized'] for word in normalized)
            assert all(clean_qwen_token(text) == expected_text for text in texts.values())
            window = dict(name=name, requested_start_s=first, requested_end_s=last,
                          source_start_sample=first_sample, source_stop_sample=stop_sample,
                          actual_offset_s=offset, actual_duration_s=duration,
                          source_word_count=len(chosen), source_global_word_indices=[word['global_word_index'] for word in chosen],
                          source_words=[word['source'] for word in chosen], input_texts=texts, runs={})
            for mode, text in texts.items():
                print(f'{name} {mode}: {len(chosen)} source words, {len(text.split())} requested units, {duration:.6f}s', flush=True)
                run_started = time.perf_counter()
                with torch.inference_mode():
                    results = aligner.align(audio=(crop, MODEL_RATE), text=text, language='Korean')
                assert len(results) == 1
                raw = [dict(text=item.text, start_time=float(item.start_time), end_time=float(item.end_time)) for item in results[0].items]
                run = summarize(normalized, raw, duration, offset)
                run['inference_seconds'] = time.perf_counter() - run_started
                run['raw_items'] = raw
                window['runs'][mode] = run
                write_json(folder / f'{name}-{mode}.json', dict(window={key: value for key, value in window.items() if key != 'runs'}, **run))
                print(json.dumps({key: value for key, value in run.items() if key not in ('raw_items', 'mapped_words')}, ensure_ascii=False), flush=True)
            old, new = window['runs']['old'], window['runs']['new']
            changes = []
            for left, right in zip(old.get('mapped_words', []), new.get('mapped_words', [])):
                changes.append(dict(global_word_index=left['global_word_index'], source=left['source'], old_status=left['status'], new_status=right['status'],
                                    old_start_s=left['start_s'], new_start_s=right['start_s'],
                                    start_delta_ms=None if left['start_s'] is None or right['start_s'] is None else round(1000 * (right['start_s'] - left['start_s']), 3),
                                    old_exact_candidate_windows=len(left['exact_candidate_windows']), new_exact_candidate_windows=len(right['exact_candidate_windows'])))
            window['old_vs_new_word_changes'] = changes
            report['windows'].append(window)
            write_json(folder / 'comparison-partial.json', report)
    finally:
        del aligner
        gc.collect()
        torch.cuda.empty_cache()
    report['source_hashes_after'] = {key: digest_file(path) for key, path in inputs.items()}
    assert report['source_hashes_after'] == hashes
    assert report['source_hashes_after']['.wav'] == 'e55c1e4259be717ffcf2ebac4e2cdd34117ada7f44bb8555533cb8937f5890a3'
    report['source_preservation'] = 'PASS'
    report['total_seconds'] = time.perf_counter() - started
    report['limitation'] = 'Validity, source coverage and explicit candidate windows are structural observations, not measured sung phonetic accuracy. Pure Latin explicit windows are reported experimentally; current production syllable_evidence does not yet consume Qwen windows for lexical Latin bases.'
    write_json(folder / 'comparison.json', report)
    print('Completed all eight calls; model released; exact input hashes unchanged.', flush=True)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
