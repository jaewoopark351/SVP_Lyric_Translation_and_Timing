from pathlib import Path
import sys, json
import soundfile as sf
from scipy.signal import resample_poly
import torch
from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor, pipeline

outdir = Path(__file__).resolve().parent
source = Path("E:/동영상_편집/AI_커버/아이유(IU) - 미리 메리 크리스마스 힝구")
wav = next(source.glob("*_(Vocals).wav"))
model_path = next((Path.home()/".cache/huggingface/hub/models--openai--whisper-large-v3/snapshots").iterdir())
signal, rate = sf.read(wav, dtype="float32", always_2d=True)
audio = resample_poly(signal.mean(axis=1), 16000, rate)
device = "cuda:1"
model = AutoModelForSpeechSeq2Seq.from_pretrained(model_path, dtype=torch.float16, attn_implementation="eager", local_files_only=True).to(device)
processor = AutoProcessor.from_pretrained(model_path, local_files_only=True)
recognize = pipeline("automatic-speech-recognition", model=model, tokenizer=processor.tokenizer, feature_extractor=processor.feature_extractor, device=device, dtype=torch.float16, chunk_length_s=26, stride_length_s=4, batch_size=2)
print("Model ready", flush=True)
result = recognize(audio, return_timestamps="word", generate_kwargs={"language":"ko","task":"transcribe","num_beams":1})
with (outdir/"whisper.json").open("x",encoding="utf-8") as f:
    json.dump(result,f,ensure_ascii=False,indent=2)
print("Timed words", len(result["chunks"]), flush=True)
