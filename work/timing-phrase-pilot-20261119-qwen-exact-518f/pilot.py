"""One cached Qwen short-phrase observation experiment."""
import json, math, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from svp_alignment.audio.alignment import align_words
from svp_alignment.audio.model_catalog import QWEN_MODEL
from svp_alignment.audio.model_fingerprint import digest_file
from svp_alignment.audio.qwen_cache import cached_qwen
from svp_alignment.audio.waveform import load_waveform, MODEL_RATE

def main():
    import soundfile as sf
    folder = Path(__file__).resolve().parent
    assert folder.parent == (ROOT / 'work').resolve()
    source = Path(r'E:\동영상_편집\AI_커버\BTS(방탄소년단) - DNA ver 힝구')
    inputs = {'.wav': source / '1_BTS (방탄소년단) DNA_(Vocals).wav', '.txt': source / 'BTS (방탄소년단) DNA 가사.txt', '.svp': source / 'BTS (방탄소년단) DNA 여자 커버.svp'}
    hashes = {suffix: digest_file(path) for suffix, path in inputs.items()}
    assert hashes['.wav'] == 'e55c1e4259be717ffcf2ebac4e2cdd34117ada7f44bb8555533cb8937f5890a3'
    assert cached_qwen() is not None, 'Cached Qwen required; no downloads allowed.'
    revised_path = ROOT / 'work/korean-validation-dna-revised-20261119/audio/result.json'
    mms_path = ROOT / 'work/korean-validation-dna-mms-20261119/audio/result.json'
    revised = json.loads(revised_path.read_text(encoding='utf-8'))
    mms = json.loads(mms_path.read_text(encoding='utf-8'))
    words = [{key: value for key, value in word.items() if key in ('source', 'line', 'column')}
             for word in revised['words'] if word['line'] in (1, 2)]
    first_lines = inputs['.txt'].read_text(encoding='utf-8-sig').splitlines()[:2]
    assert ' '.join(word['source'] for word in words) == ' '.join(first_lines)
    signal, audio_info = load_waveform(inputs['.wav'])
    start_sample, stop_sample = round(29.025 * MODEL_RATE), round(36.5 * MODEL_RATE)
    offset = start_sample / MODEL_RATE
    crop = signal[start_sample:stop_sample]
    crop_path = folder / 'first-two-lines-16k-mono-float.wav'
    assert not crop_path.exists()
    sf.write(crop_path, crop, MODEL_RATE, subtype='FLOAT')
    (folder / 'input.json').write_text(json.dumps({
        'source_paths': {k: str(v) for k, v in inputs.items()}, 'source_hashes': hashes,
        'source_audio': audio_info, 'source_start_sample': start_sample,
        'source_stop_sample': stop_sample, 'actual_offset_s': offset,
        'crop_samples': len(crop), 'crop_duration_s': len(crop) / MODEL_RATE,
        'crop_sha256': digest_file(crop_path), 'crop_info': str(sf.info(crop_path)),
        'words': words, 'manual_listening': 'NOT_RUN', 'accuracy': 'NOT_VERIFIED',
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    result, provenance = align_words(crop_path, words, folder,
        progress=lambda message, amount: print(f'{amount:.2f} {message}', flush=True),
        language='kor', model_choice=QWEN_MODEL)
    raw_path = next((folder / 'audio').glob('attempt-*/qwen-observations.json'))
    raw = json.loads(raw_path.read_text(encoding='utf-8'))
    expected_syllables = sum(len(word['source']) for word in words)
    global_raw_path = ROOT / 'work/korean-validation-dna-revised-20261119/audio/attempt-9418f54dbc4d41ed970c77ab9a01276d/qwen-observations.json'
    global_raw = json.loads(global_raw_path.read_text(encoding='utf-8'))['items'][:expected_syllables]
    def valid(item, duration):
        a, b = item['start_time'], item['end_time']
        return isinstance(a, (int, float)) and isinstance(b, (int, float)) and math.isfinite(a) and math.isfinite(b) and 0 <= a < b <= duration
    rows = []
    for index, word in enumerate(result):
        mm, old = mms['words'][index], revised['words'][index]
        rows.append({'word_index': index, 'source': word['source'],
                     'qwen_phrase_status': word['status'],
                     'qwen_phrase_start_s': None if word['start'] is None else word['start'] + offset,
                     'qwen_phrase_end_s': None if word['end'] is None else word['end'] + offset,
                     'qwen_phrase_units_source_time': [
                         {**unit, 'start': unit['start'] + offset, 'end': unit['end'] + offset}
                         for unit in word['observed_units']],
                     'qwen_full_status': old['status'], 'qwen_full_start_s': old['start'],
                     'qwen_full_end_s': old['end'], 'mms_start_s': mm['start'],
                     'mms_end_s': mm['end'], 'mms_units': mm['observed_units'],
                     'mms_p': mm['p']})
    summary = {'source_hashes_before': hashes,
        'source_hashes_after': {suffix: digest_file(path) for suffix, path in inputs.items()},
        'expected_words': len(words), 'expected_syllables': expected_syllables,
        'qwen_phrase_valid_words': sum(word['status'] == 'AUTO' for word in result),
        'qwen_phrase_accepted_syllables': sum(len(word['observed_units']) for word in result),
        'qwen_phrase_raw_units': len(raw['items']),
        'qwen_phrase_raw_valid_spans': sum(valid(item, len(crop)/MODEL_RATE) for item in raw['items']),
        'qwen_phrase_raw_zero_spans': sum(item['start_time'] == item['end_time'] for item in raw['items']),
        'qwen_full_valid_words_same_text': sum(word['status'] == 'AUTO' for word in revised['words'][:len(words)]),
        'qwen_full_raw_valid_spans_same_text': sum(valid(item, audio_info['duration']) for item in global_raw),
        'qwen_full_raw_zero_spans_same_text': sum(item['start_time'] == item['end_time'] for item in global_raw),
        'actual_offset_s_applied_once_to_comparison': offset,
        'provenance': provenance, 'rows': rows,
        'manual_listening': 'NOT_RUN', 'accuracy': 'NOT_VERIFIED',
        'interpretation': 'Valid spans and coverage measure structural output, not timing accuracy. No SVP has been written.'}
    assert summary['source_hashes_before'] == summary['source_hashes_after']
    (folder / 'comparison.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key: value for key, value in summary.items() if key not in ('rows', 'provenance')}, ensure_ascii=False, indent=2), flush=True)
    print(json.dumps(rows, ensure_ascii=False, indent=2), flush=True)

if __name__ == '__main__':
    main()


