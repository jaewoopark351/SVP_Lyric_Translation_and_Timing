"""Read-only timing audit against independent unconstrained WAV inference."""
from pathlib import Path
import csv
import json
import os
import sys
from functools import lru_cache
from difflib import SequenceMatcher
import numpy as np

folder=Path(__file__).resolve().parent
root=folder.parents[1]
sys.path.insert(0,str(root))
from svp_alignment.audio.waveform import load_waveform
from svp_alignment.audio.inference import infer_emissions
from svp_alignment.audio.ctc_recognition import greedy_words

def norm(text):
    return ''.join(c for c in text.lower() if c.isalnum())

def model_run():
    wav=next(Path('E:/동영상_편집/AI_커버/Train - Shake Up Christmas ver 힝구').glob('*Vocals*.wav'))
    audio,metadata=load_waveform(wav)
    emissions,labels,device=infer_emissions(audio,'WAV2VEC2_ASR_BASE_960H',root/'work/models/torchaudio/wav2vec2_fairseq_base_ls960_asr_ls960.pth',lambda *a: None)
    candidates=greedy_words(emissions,labels)
    (folder/'base-greedy.json').write_text(json.dumps(dict(metadata=metadata,device=device,words=candidates),indent=2),encoding='utf-8')
    print(metadata,device,len(candidates))

@lru_cache(maxsize=None)
def similarity(a,b):
    return SequenceMatcher(None,a,b,autojunk=False).ratio()

def align(reference,observed):
    """Monotone word-string alignment using only spelling and order, with gaps."""
    a=[norm(w) for w in reference];b=[norm(x['text']) for x in observed]
    cost=np.zeros((len(a)+1,len(b)+1))
    back=np.zeros_like(cost,dtype=np.int8)
    cost[0]=np.arange(len(b)+1)*.65;cost[:,0]=np.arange(len(a)+1)*.65
    back[0,1:]=1;back[1:,0]=2
    for i,word in enumerate(a,1):
        for j,hyp in enumerate(b,1):
            alternatives=[cost[i-1,j-1] + (1-similarity(word,hyp))*1.4, cost[i,j-1]+.65,cost[i-1,j]+.65]
            k=alternatives.index(min(alternatives));cost[i,j]=alternatives[k];back[i,j]=k
    path={}
    i,j=len(a),len(b)
    while i or j:
        k=back[i,j]
        if k==0:
            path[i-1]=j-1
            i-=1;j-=1
        elif k==1:
            j-=1
        else:
            i-=1
    result={}
    for i,j in path.items():
        if a[i]!=b[j]: continue
        # Demand an adjacent independently decoded word supporting this occurrence.
        if not any(0<=i+d<len(a) and 0<=j+d<len(b) and path.get(i+d)==j+d and similarity(a[i+d],b[j+d])>=.65 for d in (-1,1)): continue
        result[i]=observed[j]['start_time']
    return result

def summarize(rows,key):
    measured=[r for r in rows if key in r]
    x=np.array([r[key] for r in measured])
    print(key,len(x),'abs med,p90,p95,max',np.percentile(abs(x),[50,90,95,100]),'signed median',np.median(x),'over 100/150/200ms',np.sum(abs(x)>100),np.sum(abs(x)>150),np.sum(abs(x)>200))
    for r in sorted(measured,key=lambda r:-abs(r[key]))[:12]: print(r)
    for a,b in ((0,65),(65,115),(115,140),(140,164),(164,185),(185,241)):
        sub=[r for r in measured if a<=r['note_onset']<b]
        print(a,b,len(sub), 'max',round(max((abs(r[key]) for r in sub),default=0),1))

def run():
    current=root/'outputs/5a171508-de5f-4c12-8984-1e79f865d7a8'
    with next(current.glob('*Lyric verification.csv')).open(encoding='utf-8-sig') as f:words=list(csv.DictReader(f))
    with next(current.glob('*Note comparison.csv')).open(encoding='utf-8-sig') as f:notes={x['note']:x for x in csv.DictReader(f)}
    base=json.loads((folder/'base-greedy.json').read_text())['words']
    large=[dict(text=w,start_time=s,end_time=e) for s,e,w in json.loads((root/'work/train-vocal-audit-20261127/greedy.json').read_text())['words']]
    src=[w['txt_word'] for w in words]
    bmap=align(src,base);lmap=align(src,large)
    out=[]
    for i,w in enumerate(words):
        n=notes[w['note_numbers'].split(' / ')[0]];s=float(n['new_start_s'])
        r=dict(index=i,txt_line=int(w['txt_line']),word=w['txt_word'],note=int(n['note']),track=int(n['track_number']),note_onset=s)
        if i in bmap:
            r.update(base_onset=bmap[i],delta_base_ms=round((s-bmap[i])*1000,4))
        if i in lmap:
            r.update(large_onset=lmap[i],delta_large_ms=round((s-lmap[i])*1000,4))
        if i in bmap and i in lmap and abs(bmap[i]-lmap[i])<.081:
            r.update(delta_consensus_ms=round((s-(bmap[i]+lmap[i])/2)*1000,4))
        out.append(r)
    (folder/'independent-matches.json').write_text(json.dumps(out,indent=2),encoding='utf-8')
    summarize(out,'delta_base_ms');summarize(out,'delta_consensus_ms')

if __name__=='__main__':
    if not (folder/'base-greedy.json').exists(): model_run()
    run()

