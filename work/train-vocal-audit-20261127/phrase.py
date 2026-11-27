from pathlib import Path
import sys
import json
import numpy as np
from scipy.signal import find_peaks
root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
from svp_alignment.audio.inference import infer_emissions
from svp_alignment.audio.ctc_decoding import decode_words
from svp_alignment.audio.waveform import load_waveform

sample, _ = load_waveform(next(Path("E:/동영상_편집/AI_커버/Train - Shake Up Christmas ver 힝구").glob("*Vocals*.wav")))
offset, stop = 110, 130
model_id = "WAV2VEC2_ASR_LARGE_LV60K_960H"
lp, labels, _ = infer_emissions(sample[16000*offset:16000*stop], model_id, root/"work/models/torchaudio/wav2vec2_fairseq_large_lv60k_asr_ls960.pth", lambda *a: None)
text = "way we can let our souls run free and she can open some happiness with me shake it up shake up the happiness wake it up wake up the happiness come on y'all it's christmas time shake it up shake up"
items = decode_words(lp, labels, [{"normalized": w} for w in text.split()], model_id, stop-offset)
for x in items:
    print(x["normalized"], round(x["start"]+offset,3),round(x["end"]+offset,3), x["p"])
# Strong sinusoid peaks every 100 ms, resolved with zero-padding.
for t in np.arange(116.7,119.05,0.1):
    size = 1024
    segment=sample[int(t*16000)-size//2:int(t*16000)+size//2]*np.hanning(size)
    mag = 20*np.log10(np.maximum(np.abs(np.fft.rfft(segment,n=8192)),1e-9))
    peaks,_=find_peaks(mag,prominence=4)
    peaks=[i for i in peaks if 85 < i*16000/8192 < 1700]
    top = sorted(peaks,key=lambda i:mag[i],reverse=True)[:8]
    print(f"{t:.2f}", " ".join(f"{i*16000/8192:.1f}({mag[i]:.0f})" for i in top))
(Path(__file__).parent/"local-phrase.json").write_text(json.dumps({"offset":offset,"observed_words":items},indent=2),encoding="utf-8")
