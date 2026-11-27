from pathlib import Path
import json
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly, stft, correlate, find_peaks

base = Path(r'E:\동영상_편집\AI_커버\버즈(Buzz) - 활주 (Opening) 나루토 힝구')
out = Path(__file__).resolve().parent
audio, sr = sf.read(next(base.glob('*_(Vocals).wav')), dtype='float32', always_2d=True)
audio = audio.mean(axis=1)
from math import gcd
g = gcd(sr,11025)
audio = resample_poly(audio,11025//g,sr//g)
freq,t,z = stft(audio,fs=11025,nperseg=1024,noverlap=768,boundary='zeros')
mag = np.abs(z)
logfreq = np.geomspace(70,3500,64)
spec = np.stack([np.interp(logfreq,freq,mag[:,i]) for i in range(mag.shape[1])],axis=1)
spec = np.log(np.maximum(spec,1e-6))
spec -= spec.mean(axis=0,keepdims=True)
spec /= np.maximum(np.linalg.norm(spec,axis=0,keepdims=True),1e-6)
start,end = 2.295,13.81
a,b = np.searchsorted(t,[start,end])
template = spec[:,a:b]
score = sum(correlate(row,ref,mode='valid',method='fft') for row,ref in zip(spec,template))/template.shape[1]
peaks,_ = find_peaks(score,distance=round(6/(t[1]-t[0])))
ranked = sorted(peaks,key=lambda i:score[i],reverse=True)[:20]
result = {'feature':'64 log-spaced STFT magnitudes 70–3500 Hz, per-frame spectrum-centered L2 normalized, no time warping',
          'template_seconds':[start,end], 'peaks':[{'start_s':round(float(t[i]),3),'end_s':round(float(t[i]+(end-start)),3),'cosine_mean':round(float(score[i]),4)} for i in ranked]}
with (out/'acoustic-recurrence.json').open('x',encoding='utf-8') as f:
    json.dump(result,f,ensure_ascii=False,indent=2)
print(json.dumps(result,ensure_ascii=False,indent=2))

observations=json.loads(next(out.parent.glob('asr/**/asr-observations.json')).read_text(encoding='utf-8'))
notes=json.loads(next(base.glob('*.svp')).read_bytes().rstrip(b'\0').decode('utf-8-sig'))['library'][0]['notes']
boundaries=[0,12,19,30,35,48,59,74,82,96,104,119,123,134,141,154,159,171,178,190,195,209,217,231,239,250,260,273,280,292,299,310,315,327,335,348,354,360,373,380,391,397,408,415,426,432,445,454,465,471,477]
print('NOTE PHRASE RAW ASR')
for a,b in zip(boundaries,boundaries[1:]):
    start=notes[a]['onset']/(705600000*2)
    end=(notes[b-1]['onset']+notes[b-1]['duration'])/(705600000*2)
    selected=[r for r in observations['items'] if start-.17 <= (r['start_time']+r['end_time'])/2 < end+.17]
    print(f'{a:3d}–{b-1:3d} {start:7.3f}–{end:7.3f} n={b-a:2d} raw-asr='+''.join(r['text'] for r in selected))
