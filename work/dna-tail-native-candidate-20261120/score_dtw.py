"""Independent exact-WAV recurrence using original score windows only."""
import os
for key in ['OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS']:
    os.environ[key]='2'
import json,math,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import numpy as np
from scipy.fft import dct
from scipy.signal import stft
from scipy.spatial.distance import cdist
import librosa
from svp_alignment.audio.waveform import load_waveform
from svp_alignment.project import read_project
from svp_alignment.verification.preservation import file_hash
OUT=Path(__file__).resolve().parent
contract_path=ROOT/'work/korean-jamo-pilot-20261120-hyyoka-38a1/input-contract.json'
contract=json.loads(contract_path.read_text(encoding='utf-8'))
paths=contract['source_paths']; before=[file_hash(path) for path in paths]
assert before==contract['source_hashes_before']
notes=read_project(paths[0],uploaded=True).target_notes()
audio,metadata=load_waveform(paths[2])
started=time.perf_counter()
_,centers,spectrum=stft(audio,fs=16000,window='hann',nperseg=400,noverlap=240,nfft=512,boundary=None,padded=False)
mel=librosa.filters.mel(sr=16000,n_fft=512,n_mels=64,fmin=80.,fmax=7600.)
logmel=10*np.log10(np.maximum(mel@(abs(spectrum)**2),1e-12))
cep=dct(logmel,type=2,axis=0,norm='ortho')
features={}
for name,value in [('mfcc_1_13',cep[1:14]),('mfcc_1_20',cep[1:21]),('logmel64_energy_removed',logmel-logmel.mean(axis=0,keepdims=True))]:
    features[name]=np.ascontiguousarray(((value-value.mean(axis=1,keepdims=True))/np.maximum(value.std(axis=1,keepdims=True),1e-5)).T,dtype=np.float64)
assert np.allclose(centers,.0125+np.arange(len(centers))*.01)
def frames(start,end):return np.flatnonzero((centers>=start)&(centers<end))
target_window=[228.1,metadata['duration']]
target_ids=frames(*target_window)
templates=[]
for first,last in [(228,230),(478,480),(575,577)]:
    selected=notes[first-1:last]
    templates.append(dict(name=f'original_score_notes_{first}_{last}',category='SCORE_MELODIC_TEMPLATE',
                          original_note_numbers=list(range(first,last+1)),pitches=[n['pitch'] for n in selected],
                          window=[selected[0]['start_s'],selected[-1]['end_s']],
                          lyric_identity='UNKNOWN; TXT repeated-hook placement is a search hypothesis only'))
base=templates[-1]['window'];length=base[1]-base[0]
for name,shift in [('preceding_control',-1.1),('following_control',.8)]:
    templates.append(dict(name=name,category='SHIFTED_CONTROL',window=[base[0]+shift,base[0]+shift+length],lyric_identity='UNKNOWN'))

def subsequence_paths(query, target, skip_penalty):
    """Slope-limited real-frame DTW. Every returned pair is an actual frame."""
    distances = cdist(query, target, metric='cosine')
    distances = np.nan_to_num(distances, nan=1., posinf=2., neginf=0.)
    n, m = distances.shape
    total = np.full((n + 1, m + 1), np.inf)
    trace = np.zeros((n + 1, m + 1), dtype=np.int8)
    total[0, :] = 0.
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            choices = [(total[i - 1, j - 1] + distances[i - 1, j - 1], 1)]
            if j >= 2:
                choices.append((total[i - 1, j - 2] + distances[i - 1, j - 2]
                                + distances[i - 1, j - 1] + skip_penalty, 2))
            if i >= 2:
                choices.append((total[i - 2, j - 1] + distances[i - 2, j - 1]
                                + distances[i - 1, j - 1] + skip_penalty, 3))
            total[i, j], trace[i, j] = min(choices)
    ranked = []
    for stop in np.argsort(total[-1, 1:]):
        end = int(stop) + 1
        if not math.isfinite(total[n, end]):
            continue
        i, j, path = n, end, []
        while i > 0:
            step = trace[i, j]
            if step == 1:
                path.append((i - 1, j - 1)); i -= 1; j -= 1
            elif step == 2:
                path.extend([(i - 1, j - 1), (i - 1, j - 2)]); i -= 1; j -= 2
            elif step == 3:
                path.extend([(i - 1, j - 1), (i - 2, j - 1)]); i -= 2; j -= 1
            else:
                raise AssertionError('Infeasible DTW traceback')
        path.reverse()
        begin = path[0][1]
        # Keep alternatives at genuinely different places in the search, rather
        # than counting adjacent last-frame choices as independent repetitions.
        if any(abs(centers[target_ids[begin]] - r['start_s']) < .45 for r in ranked):
            continue
        pairs = [(int(q), int(t)) for q, t in path]
        assert {q for q, _ in pairs} == set(range(n))
        assert all(q1 <= q2 and t1 <= t2 for (q1, t1), (q2, t2) in zip(pairs, pairs[1:]))
        ranked.append(dict(start_s=float(centers[target_ids[begin]]),
                           end_s=float(centers[target_ids[path[-1][1]]]),
                           cost_per_query_frame=float(total[n, end] / n),
                           mean_pair_cosine_distance=float(np.mean([distances[q, t] for q, t in pairs])),
                           duration_ratio=(path[-1][1] - begin + 1) / n,
                           path_pairs=pairs))
        if len(ranked) == 4:
            break
    return ranked

measurements=[]
for template in templates:
    query_ids=frames(*template['window'])
    template['feature_frame_centers_s']=[float(centers[query_ids[0]]),float(centers[query_ids[-1]])]
    for feature_name,feature in features.items():
        for penalty in [0.,.03]:
            alternatives=subsequence_paths(feature[query_ids],feature[target_ids],penalty)
            measurements.append(dict(template=template['name'],category=template['category'],feature=feature_name,
                                     skip_penalty=penalty,alternatives=alternatives))
after=[file_hash(path) for path in paths];assert before==after
result=dict(purpose='Independent acoustic recurrence using exact WAV and original score three-note runs; no model-produced template spans or labels are consumed.',
            source_paths=paths,source_hashes_before=before,source_hashes_after=after,
            source_contract_path=str(contract_path),source_contract_sha256=file_hash(contract_path),
            target_window=target_window,templates=templates,measurements=measurements,
            feature_grid='Full-WAV16000Hz; Hann400samples,hop160samples,nFFT512,no-padding; framecenter=i*.01+.0125s.',
            method='Slope-limited subsequenceDTW real-frame steps(1,1),(1,2),(2,1),cosine distance; penalties0/.03; original score does not constrain target search.',
            limits='Matching pitch/melody/backing is not lexical recognition; score template note boundaries are not observed phonetic boundaries. No letter landmarks are transferred. Last held-vowel release remains UNKNOWN.',
            new_model_inference=False,production_edits=False,svp_outputs=False,
            overall='NOT_VERIFIED',listening='NOT_RUN',seconds=time.perf_counter()-started)
with (OUT/'score-dtw-summary.json').open('x',encoding='utf-8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2)
print(json.dumps({'seconds':result['seconds'],'best':[(r['template'],r['feature'],r['skip_penalty'],r['alternatives'][0]['start_s'],r['alternatives'][0]['end_s'],r['alternatives'][0]['cost_per_query_frame']) for r in measurements]}))
