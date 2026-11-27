"""Independent cached ASR experiment on the exact user-specified WAV."""
import json
from pathlib import Path
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from svp_alignment.audio.waveform import load_waveform
from svp_alignment.audio.models import MODEL_CACHE
from svp_alignment.verification.preservation import file_hash


def main():
    import torch
    from filelock import FileLock
    from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

    source = Path('E:/동영상_편집/AI_커버/BTS(방탄소년단) - DNA ver 힝구')
    paths = [source / 'BTS (방탄소년단) DNA 여자 커버.svp',
             source / 'BTS (방탄소년단) DNA 가사.txt',
             source / '1_BTS (방탄소년단) DNA_(Vocals).wav']
    hashes = [file_hash(path) for path in paths]
    assert hashes == ['97cd39cee31e93b2682eef65fa130bc66496fba03525e8c1ce1d79134e8785e7',
                      'd0e29358979b1b731b18a11e455040fb74a83efd44fdf7e4c214f1cdc39aff19',
                      'e55c1e4259be717ffcf2ebac4e2cdd34117ada7f44bb8555533cb8937f5890a3']
    folder = Path(__file__).resolve().parent
    target = folder / 'whisper-original.json'
    assert not target.exists()
    model_path = Path('C:/Users/jaewo/.cache/huggingface/hub/models--openai--whisper-large-v3/snapshots/06f233fe06e710322aca913c1bc4249a0d71fce1')
    assert (model_path / 'model.safetensors').is_file()
    started = perf_counter()
    audio, metadata = load_waveform(paths[2])
    torch.set_num_threads(8)
    with FileLock(str(MODEL_CACHE.parent / '.alignment.lock')):
        model = AutoModelForSpeechSeq2Seq.from_pretrained(
            model_path, torch_dtype=torch.float16, attn_implementation='eager',
            local_files_only=True).to('cuda:0')
        processor = AutoProcessor.from_pretrained(model_path, local_files_only=True)
        transcribe = pipeline('automatic-speech-recognition', model=model,
            tokenizer=processor.tokenizer, feature_extractor=processor.feature_extractor,
            device='cuda:0', torch_dtype=torch.float16, chunk_length_s=26,
            stride_length_s=4, batch_size=2)
        print('Cached Whisper large-v3 loaded; exact original hash verified', flush=True)
        result = transcribe(audio, return_timestamps='word',
            generate_kwargs={'language': 'ko', 'task': 'transcribe', 'num_beams': 1})
    assert hashes == [file_hash(path) for path in paths]
    evidence = dict(paths=[str(path) for path in paths], hashes=hashes, audio=metadata,
                    model=str(model_path), elapsed_s=perf_counter() - started,
                    interpretation='ASR candidates only; supplied TXT is never replaced',
                    listening='NOT_RUN', overall='NOT_VERIFIED', result=result)
    with target.open('x', encoding='utf-8') as stream:
        json.dump(evidence, stream, ensure_ascii=False, indent=2)
    print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)


if __name__ == '__main__':
    main()
