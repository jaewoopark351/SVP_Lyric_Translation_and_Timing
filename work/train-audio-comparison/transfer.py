from pathlib import Path
import csv, json
import numpy as np
import sys
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
from svp_alignment.audio.waveform import load_waveform
from svp_alignment.audio.acoustic_repeats import vocal_spectrum
from scipy.signal import correlate
stem=next((root/'work/uploads').glob('*/1_Train*.wav'))
audio,_=load_waveform(stem)
spec=vocal_spectrum(audio)
base=root/'outputs/5a171508-de5f-4c12-8984-1e79f865d7a8'
words=list(csv.DictReader(next(base.glob('*Lyric verification.csv')).open(encoding='utf-8-sig')))
notes={r['note']:r for r in csv.DictReader(next(base.glob('*Note comparison.csv')).open(encoding='utf-8-sig'))}
orig=[i for i,r in enumerate(words) if r['txt_word']=='Shake' and r['txt_line'] in {'18','48','64','73'}]
starts=[38.3325,49.2725,117.2725,128.2125,164.0725,174.9925,196.24,207.16]
def getnote(g,j): return float(notes[words[orig[g]+j]['note_numbers'].split(' / ')[0]]['new_start_s'])
def transfer(t1,s1,s2):
 # Match 0.22s before and 0.38s after the musical attack so silence/end of prior word helps locate the attack.
 width=30
 est=t1-s1+s2
 frame=round(t1/.02)-11; start=round(est/.02)-11
 y=spec[:,frame:frame+width].astype(np.float64);y-=y.mean(axis=1,keepdims=True)
 results=[]
 for shift in range(-17,18):
  x=spec[:,start+shift:start+shift+width].astype(np.float64);x-=x.mean(axis=1,keepdims=True)
  r=(x*y).sum(axis=1)/np.maximum(1e-8,np.sqrt((x*x).sum(axis=1)*(y*y).sum(axis=1)))
  results.append(r.mean())
 k=np.argmax(results)
 return round((start+k-17+11)*.02,3),round(results[k],3)
report=[]
for g in (6,7):
 for j in range(20):
  refs=[g%2,2+g%2,4+g%2]; t=getnote(g,j); ref=[]
  for h in refs:
   a,b=transfer(getnote(h,j),starts[h],starts[g])
   ref.append([a,b])
  med=np.median([r[0] for r in ref]);spread=max(r[0] for r in ref)-min(r[0] for r in ref);err=round(1000*(t-med))
  report.append(dict(group=g,word=words[orig[g]+j]['txt_word'],position=j,svp_onset=t,comparison=ref,note_minus_consensus_ms=err,spread_s=round(spread,3)))
  if abs(err)>65:
   print(g,j,words[orig[g]+j]['txt_word'],t,ref,err,round(spread*1000))
(Path(__file__).parent/'chorus-transfer.json').write_text(json.dumps(report,indent=2),encoding='utf-8')

