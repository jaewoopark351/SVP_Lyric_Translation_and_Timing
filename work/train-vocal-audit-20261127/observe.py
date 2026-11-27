"""Independent, unprompted ASR passes on the supplied Train vocal stem."""
from pathlib import Path
import itertools
import json
import os
import sys

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
from svp_alignment.audio.waveform import load_waveform

folder = Path(__file__).resolve().parent
path = Path("E:/동영상_편집/AI_커버/Train - Shake Up Christmas ver 힝구/1_Train - Shake Up Christmas_(Vocals).wav")
audio, metadata = load_waveform(path)
print(metadata, flush=True)

if sys.argv[1] == "greedy":
    from svp_alignment.audio.inference import infer_emissions
    emissions, labels, device = infer_emissions(
        audio, "WAV2VEC2_ASR_LARGE_LV60K_960H",
        root / "work/models/torchaudio/wav2vec2_fairseq_large_lv60k_asr_ls960.pth",
        lambda *args: None)
    words, word = [], []
    frames = enumerate(emissions.argmax(axis=1))
    for label, group in itertools.groupby(frames, lambda item: labels[item[1]]):
        run = list(group)
        if label == "-":
            continue
        if label == "|":
            if word:
                words.append([word[0][1], word[-1][2], "".join(a[0] for a in word)])
            word = []
        else:
            word.append((label, round(run[0][0] * 0.02 + 0.0125, 4), round(run[-1][0] * 0.02 + 0.0325, 4)))
    if word:
        words.append([word[0][1], word[-1][2], "".join(a[0] for a in word)])
    (folder / "greedy.json").write_text(json.dumps(dict(metadata=metadata, words=words), indent=2), encoding="utf-8")
else:
    import torch
    from transformers import WhisperForConditionalGeneration, WhisperProcessor
    model_path = next((Path.home() / ".cache/huggingface/hub/models--openai--whisper-large-v3/snapshots").iterdir())
    processor = WhisperProcessor.from_pretrained(model_path, local_files_only=True)
    model = WhisperForConditionalGeneration.from_pretrained(model_path, dtype=torch.float16, local_files_only=True).to("cuda:0").eval()
    torch.set_num_threads(4)
    windows = [(112, 138), (36, 61), (161, 190), (186, 214), (210, 239), (0,26), (23,49), (59,85), (81,109), (102,123), (135,164), (227,241)]
    recognized = []
    for start, end in windows:
        inp = processor(audio[int(start * 16000):int(end * 16000)], sampling_rate=16000, return_tensors="pt", return_attention_mask=True)
        with torch.inference_mode():
            tokens = model.generate(input_features=inp.input_features.to("cuda:0", dtype=torch.float16), attention_mask=inp.attention_mask.to("cuda:0"), language="en", task="transcribe", return_timestamps=True, max_new_tokens=240)
        candidate = processor.tokenizer.decode(tokens[0], skip_special_tokens=True, decode_with_timestamps=True)
        print(start, end, candidate, flush=True)
        recognized.append([start, end, candidate])
        (folder / "whisper.json").write_text(json.dumps(dict(metadata=metadata, windows=recognized), indent=2), encoding="utf-8")

