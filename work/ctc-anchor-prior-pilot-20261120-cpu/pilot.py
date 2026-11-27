"""CPU-only, exact-input CTC state-band ablation. No production files/SVP writes."""
import os
os.environ['CUDA_VISIBLE_DEVICES'] = ''
os.environ['OMP_NUM_THREADS'] = '4'
os.environ['MKL_NUM_THREADS'] = '4'
from pathlib import Path
import sys, json, math, time, hashlib
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from svp_alignment.alignment.source_lyrics import read_words
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.project.document import SvpDocument
from svp_alignment.verification.general_lyrics import verify_placement

FOLDER = Path(__file__).resolve().parent
BENCH = ROOT / 'work/echora-dna-benchmark-20261119-42af'
EXPECTED = ['97cd39cee31e93b2682eef65fa130bc66496fba03525e8c1ce1d79134e8785e7',
            'd0e29358979b1b731b18a11e455040fb74a83efd44fdf7e4c214f1cdc39aff19',
            'e55c1e4259be717ffcf2ebac4e2cdd34117ada7f44bb8555533cb8937f5890a3']

def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            value.update(chunk)
    return value.hexdigest()

def read(path):
    return json.loads(path.read_text(encoding='utf-8'))

def save(name, value):
    with (FOLDER/name).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)

def ctc_viterbi(emissions, targets, constraints):
    """Native blank/repetition CTC state recurrence, hard occupancy bands only."""
    started = time.perf_counter()
    steps, _ = emissions.shape
    states = np.zeros(2*len(targets)+1, dtype=np.int64)
    states[1::2] = targets
    skip = np.zeros(len(states), dtype=bool)
    skip[2:] = (states[2:] != 0) & (states[2:] != states[:-2])
    trace = np.zeros((steps, len(states)), dtype=np.uint8)
    previous = np.full(len(states), -np.inf, dtype=np.float64)
    previous[:2] = emissions[0, states[:2]]
    for state, low, high in constraints:
        if not low <= 0 <= high:
            previous[state] = -np.inf
    offsets = np.arange(len(states))
    for frame in range(1, steps):
        choices = np.full((3, len(states)), -np.inf, dtype=np.float64)
        choices[0] = previous
        choices[1, 1:] = previous[:-1]
        choices[2, 2:] = previous[:-2]
        choices[2, ~skip] = -np.inf
        moves = choices.argmax(axis=0)
        current = choices[moves, offsets] + emissions[frame, states]
        for state, low, high in constraints:
            if not low <= frame <= high:
                current[state] = -np.inf
        trace[frame] = moves
        previous = current
    state = len(states)-2 + int(previous[-1] > previous[-2])
    score = float(previous[state])
    if not np.isfinite(score):
        return None, {'status':'INFEASIBLE', 'seconds':time.perf_counter()-started}
    state_path = np.empty(steps, dtype=np.int32)
    for frame in range(steps-1, -1, -1):
        state_path[frame] = state
        if frame:
            state -= int(trace[frame, state])
    assert state_path[0] in (0, 1)
    assert state_path[-1] in (len(states)-2, len(states)-1)
    delta = np.diff(state_path)
    assert np.all((delta >= 0) & (delta <= 2))
    jumps = np.flatnonzero(delta == 2)+1
    assert np.all(skip[state_path[jumps]])
    assert np.array_equal(np.unique(state_path[state_path % 2 == 1]), np.arange(1,len(states),2))
    path = states[state_path]
    collapsed = path[np.r_[True, path[1:] != path[:-1]]]
    assert np.array_equal(collapsed[collapsed != 0], targets)
    actual_score = float(emissions[np.arange(steps),path].sum(dtype=np.float64))
    assert abs(actual_score-score) < 1e-7, (actual_score, score)
    for constrained_state, low, high in constraints:
        observed = np.flatnonzero(state_path == constrained_state)
        assert len(observed) and observed[0] >= low and observed[-1] <= high
    return state_path, {'status':'PASS','native_ctc_recurrence':'PASS','target_sequence':'PASS',
        'backtrace_score':'PASS','all_target_states_observed':'PASS','constraint_occupancy':'PASS',
        'path_log_probability':actual_score, 'seconds':time.perf_counter()-started}

def observations(state_path, emissions, labels, targets, units, words, first_frame, duration):
    chars=[]
    for token, target in enumerate(targets):
        frames=np.flatnonzero(state_path == 2*token+1)
        assert len(frames) and np.all(np.diff(frames) == 1)
        absolute=frames+first_frame
        chars.append({'char':labels[target], 'start':min(duration,absolute[0]*.02+.0125),
            'end':min(duration,(absolute[-1]+1)*.02+.0125),
            'p':float(np.exp(emissions[frames,target]).mean(dtype=np.float64)),
            'token_index':token,'selected_first_absolute_frame':int(absolute[0]),
            'selected_last_absolute_frame':int(absolute[-1]),'selected_frame_count':len(frames)})
    selected=[]
    consumed=0
    for unit in units:
        begin,end=consumed,consumed+len(unit['label'])
        owned=chars[begin:end]
        selected.append({**unit,'start':owned[0]['start'],'end':owned[-1]['end'],
            'p':sum(c['p'] for c in owned)/len(owned),'char_start':begin,'char_end':end})
        consumed=end
    assert consumed == len(chars) == 1613
    result=[]
    for index,word in enumerate(words):
        owned=[u for u in selected if u['global_word_index']==index]
        first,last=owned[0]['char_start'],owned[-1]['char_end']
        result.append({**word,'normalized':''.join(u['label'] for u in owned),
            'start':owned[0]['start'],'end':owned[-1]['end'],
            'p':sum(c['p'] for c in chars[first:last])/(last-first),'chars':chars[first:last],
            'status':'AUTO','reason':'Unverified forced CTC experimental candidate',
            'observed_units':[{**u,'text':u['source_text'],'normalized':u['label'],
                'char_start':u['char_start']-first,'char_end':u['char_end']-first,
                'observation_method':'CTC'} for u in owned],
            'normalization_units':[{'source_start':u['source_start'],'source_end':u['source_end'],
                'normalized':u['label'],'normalized_start':u['char_start']-first,
                'normalized_end':u['char_end']-first} for u in owned], 'observation_method':'CTC'})
    assert len(result)==261
    return {'words':result,'chars':chars,'units':selected,'first_frame':first_frame,
        'first_center_s':first_frame*.02+.0125,'accuracy':'NOT_VERIFIED','listening':'NOT_RUN',
        'positive_spans':'CTC target-state occupancy is guaranteed by construction, not acoustic accuracy.'}

def placement(words, aligned, notes):
    value=match_words_to_notes(words,aligned,notes)
    proposed=[{**note,'lyrics':value['lyric_fields'].get(index,note['lyrics'])}
              for index,note in enumerate(notes)]
    verified=verify_placement(words,value,proposed)
    details=[]
    for index,word in enumerate(words):
        span=value['word_spans'].get(index,[])
        details.append({**word,'start':aligned[index].get('start'),'end':aligned[index].get('end'),
            'p':aligned[index].get('p'),'note_indices_0based':span,
            'note_indices_1based':[n+1 for n in span],
            'note_times':[[notes[n]['start_s'],notes[n]['end_s']] for n in span],
            'lyrics':[proposed[n]['lyrics'] for n in span],
            'unplaced_reason':value['unplaced'].get(index,'')})
    return {'verification':verified,'candidate_parts':len(value['syllables']),
        'unplaced_indices':list(value['unplaced']),
        'unplaced':[details[i] for i in value['unplaced']],
        'unassigned_note_count':sum(a['action']=='UNASSIGNED_ORIGINAL' for a in value['note_actions'].values()),
        'compressed_attack_count':sum(len(a.get('syllable_ids',[]))>1 for a in value['note_actions'].values()),
        'continuation_note_count':len(value['continuations']), 'word_placements':details,
        'acoustic_accuracy':'NOT_VERIFIED','note_onsets_and_durations':'UNCHANGED_IN_MEMORY_NO_SVP_WRITE'}

def main():
    started=time.perf_counter()
    import torch,torchaudio
    torch.set_num_threads(4)
    torch.set_num_interop_threads(1)
    inputs=read(BENCH/'input.json')
    paths=[Path(p) for p in inputs['paths']]
    before=[digest(p) for p in paths]
    assert before == inputs['source_hashes'] == EXPECTED
    words=read_words(paths[1]); assert len(words)==261
    notes=SvpDocument.read(paths[0]).target_notes(); assert len(notes)==625
    units=read(BENCH/'orthographic-source-units.json')
    labels=read(BENCH/'mms-inference.json')['labels']
    assert labels[0]=='-' and len(labels)==28
    dictionary={c:i for i,c in enumerate(labels)}
    targets=np.asarray([dictionary[c] for u in units for c in u['label']],dtype=np.int64)
    assert len(targets)==1613 and np.all(targets != 0)
    posterior=np.load(BENCH/'mms-logprobs.npy')
    first_frame=max(0,math.ceil((29.025*16000-200)/320))
    emissions=np.ascontiguousarray(posterior[first_frame:],dtype=np.float32)
    assert np.isfinite(emissions).all()
    duration=inputs['audio']['duration']
    anchors=read(ROOT/'work/dna-consensus-anchors-20261119/anchors.json')
    assert anchors['input_hashes']==EXPECTED and len(anchors['anchors'])==131
    assert all(a['context_run_length']>=2 and a['normalized_exact_match'] for a in anchors['anchors'])
    word_char_starts={}; consumed=0
    for unit in units:
        word=unit['global_word_index']
        assert unit['source_word']==words[word]['source']
        word_char_starts.setdefault(word,consumed)
        consumed+=len(unit['label'])
    # Same source normalization contract as production; only cache inference phase differs.
    production=read(ROOT/'work/korean-validation-dna-mms-20261119/audio/result.json')['words']
    for index in range(len(words)):
        assert ''.join(u['label'] for u in units if u['global_word_index']==index)==production[index]['normalized']
    metadata={'input_paths':list(map(str,paths)),'source_hashes_before':before,
        'cached_emissions_path':str(BENCH/'mms-logprobs.npy'),
        'cached_emissions_sha256':digest(BENCH/'mms-logprobs.npy'),
        'emissions_shape':list(posterior.shape),'selected_shape':list(emissions.shape),
        'requested_score_window_start_s':29.025,'first_absolute_frame':first_frame,
        'first_frame_center_s':first_frame*.02+.0125,'frame_step_s':.02,'frame_center_offset_s':.0125,
        'source_words':len(words),'source_units':len(units),'target_characters':len(targets),
        'production_normalized_words_byte_identical':True,
        'anchors':131,'anchor_truth_status':'EXPERIMENTAL_PRIORS_NOT_GROUND_TRUTH',
        'mask_policy':'Entire first target character state occupancy must lie in Whisper start +/- band. No emission score modification.',
        'normalization_scope':'Orthographic source labels identical to production; full-emission slice phase/context differs from fresh production audio crop.',
        'model_loading':'NOT_RUN','gpu':'NOT_USED','cpu_threads':4,
        'accuracy':'NOT_VERIFIED','listening':'NOT_RUN','svp_export':'NOT_RUN'}
    save('input-and-policy.json',metadata)
    official_path,official_score=torchaudio.functional.forced_align(
        torch.from_numpy(emissions).unsqueeze(0),torch.from_numpy(targets).unsqueeze(0),blank=0)
    official=official_path[0].numpy()
    official_sum=float(emissions[np.arange(len(emissions)),official].sum(dtype=np.float64))
    spans=torchaudio.functional.merge_tokens(official_path[0],official_score[0].exp(),blank=0)
    assert [s.token for s in spans]==list(targets)
    print('Official baseline decoded',flush=True)
    custom,check=ctc_viterbi(emissions,targets,[])
    assert custom is not None
    custom_path=np.zeros(len(custom),dtype=np.int64)
    odd=custom%2==1
    custom_path[odd]=targets[custom[odd]//2]
    proof={'official_log_probability':official_sum,'custom':check,
        'score_difference_custom_minus_official':check['path_log_probability']-official_sum,
        'label_path_frames_differ':int(np.sum(official!=custom_path)),
        'target_sequence_equal':True,'official_merge_targets_equal':True,
        'tolerance_log_probability':.05,'result':'PASS'}
    assert abs(proof['score_difference_custom_minus_official']) <= .05,proof
    save('unconstrained-algorithm-proof.json',proof)
    print('Unconstrained custom proof '+json.dumps(proof),flush=True)
    baseline=observations(custom,emissions,labels,targets,units,words,first_frame,duration)
    save('unconstrained-observations.json',baseline)
    np.savez_compressed(FOLDER/'unconstrained-selected-state-path.npz',state_path=custom,official_label_path=official)
    comparisons={}
    baseline_placement=placement(words,baseline['words'],notes)
    save('unconstrained-placement.json',baseline_placement)
    comparisons['unconstrained']={'ctc':check, 'placement':{k:v for k,v in baseline_placement.items() if k!='word_placements'}}
    prod_placement=placement(words,production,notes)
    save('production-cache-reference-placement.json',prod_placement)
    print('Unconstrained missing '+str(baseline_placement['unplaced_indices'])+' production-reference '+str(prod_placement['unplaced_indices']),flush=True)
    for band in (.75,1.0):
        name='prior_'+str(band).replace('.','p')
        constraints=[]; descriptions=[]
        for anchor in anchors['anchors']:
            index=anchor['word_index']
            assert anchor['source']==words[index]['source']
            low=math.ceil((anchor['start_s']-band-.0125)/.02)-first_frame
            high=math.floor((anchor['start_s']+band-.0125)/.02)-first_frame
            state=2*word_char_starts[index]+1
            constraints.append((state,low,high))
            descriptions.append({'word_index':index,'source':words[index]['source'],
                'whisper_start':anchor['start_s'],'target_state':state,
                'allowed_relative_frame_range':[low,high],
                'allowed_absolute_frame_center_s':[(low+first_frame)*.02+.0125,(high+first_frame)*.02+.0125]})
        state_path,check=ctc_viterbi(emissions,targets,constraints)
        save(name+'-constraints.json',descriptions)
        if state_path is None:
            comparisons[name]={'ctc':check}; print(name+' INFEASIBLE',flush=True); continue
        decoded=observations(state_path,emissions,labels,targets,units,words,first_frame,duration)
        save(name+'-observations.json',decoded)
        np.savez_compressed(FOLDER/(name+'-selected-state-path.npz'),state_path=state_path)
        placed=placement(words,decoded['words'],notes)
        save(name+'-placement.json',placed)
        diffs=[{**words[i],'baseline_start':base['start'],'candidate_start':candidate['start'],
            'start_delta_ms':(candidate['start']-base['start'])*1000,
            'baseline_end':base['end'],'candidate_end':candidate['end'],
            'baseline_p':base['p'],'candidate_p':candidate['p'],
            'baseline_note_indices_1based':baseline_placement['word_placements'][i]['note_indices_1based'],
            'candidate_note_indices_1based':placed['word_placements'][i]['note_indices_1based']}
            for i,(base,candidate) in enumerate(zip(baseline['words'],decoded['words']))]
        save(name+'-word-differences.json',diffs)
        comparisons[name]={'ctc':check,'placement':{k:v for k,v in placed.items() if k!='word_placements'},
            'path_score_cost_vs_unconstrained':comparisons['unconstrained']['ctc']['path_log_probability']-check['path_log_probability'],
            'hotspots':[diffs[i] for i in list(range(17))+[93,94,95,210,211,212,213,258,259,260]]}
        print(name+' missing '+str(placed['unplaced_indices']),flush=True)
    after=[digest(p) for p in paths]; assert after==before==EXPECTED
    save('summary.json',{'input_and_policy':metadata,'source_hashes_after':after,
        'algorithm_proof':proof,'comparisons':comparisons,
        'production_cache_reference':{k:v for k,v in prod_placement.items() if k!='word_placements'},
        'seconds':time.perf_counter()-started,'accuracy':'NOT_VERIFIED','listening':'NOT_RUN',
        'structure':{'status':'NO_SPLIT_REQUIRED','scope':'Unique work script owns one controlled DP ablation and evidence delivery. Production policy/owners unchanged.'},
        'conclusion':'Experimental constrained CTC candidates; missing counts and positive spans do not establish sung phonetic accuracy.'})
    print('DONE '+str(FOLDER/'summary.json'),flush=True)

if __name__=='__main__':
    main()
