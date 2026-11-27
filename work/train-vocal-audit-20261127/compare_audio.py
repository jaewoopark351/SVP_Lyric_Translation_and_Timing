from pathlib import Path
import sys
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
import numpy as np
from scipy.signal import find_peaks, correlate
from scipy.ndimage import gaussian_filter1d, uniform_filter1d
from svp_alignment.audio.waveform import load_waveform
wav=next((root/"work/uploads").glob("*/1_Train*.wav"))
audio,_=load_waveform(wav)
hop=320
n=1024
fft=np.abs(np.fft.rfft(np.lib.stride_tricks.sliding_window_view(audio,n)[::hop] * np.hanning(n))).T
hz=np.arange(fft.shape[0])*16000/n
bins=np.geomspace(80,7600,26)
bands=np.array([np.log(np.sum(fft[(hz>=lo)&(hz<hi)]**2,axis=0)+1e-4) for lo,hi in zip(bins,bins[1:])])
sources=[38.33,49.27,117.27,128.21,164.07,174.99,195.92,206.86]
for feature,x in [('mel',bands),('highpass',bands-gaussian_filter1d(bands,12,axis=1)),('flux',np.maximum(0,np.diff(bands,prepend=bands[:,0:1],axis=1)))]:
  profiles=[]
  for start in sources:
    length=round(8.5 / .02)
    template=x[:,round(start/.02):round(start/.02)+length]
    vals=[]
    for sig,seg in zip(x,template):
      one=np.ones(length)/length
      mean=correlate(sig,one,'valid')
      var=np.maximum(1e-9,correlate(sig**2,one,'valid')-mean**2)
      vals.append(correlate(sig,seg-seg.mean(),'valid')/length / np.maximum(1e-5, seg.std()*np.sqrt(var)))
    sim=np.mean(vals,axis=0); profiles.append(sim)
  print(feature)
  scores=np.array(profiles[:6])
  for profile in (np.max(scores,axis=0),np.sort(scores,axis=0)[-2],np.mean(scores,axis=0)):
    peaks,_=find_peaks(profile,distance=390)
    print(' '.join(f"{i*.02:.2f}/{profile[i]:.2f}" for i in sorted(peaks,key=lambda i:profile[i],reverse=True)[:19]))
