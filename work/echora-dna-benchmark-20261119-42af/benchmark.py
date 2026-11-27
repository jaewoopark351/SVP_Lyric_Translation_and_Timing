"""Private exact-input DNA CTC ablation; no downloaded Python code is executed."""
from pathlib import Path
import sys,json,math,gc,time
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'work/timing-phrase-pilot-20261119-eight-86cd'))
from korean_pronunciation_labels import source_units,self_check
from svp_alignment.alignment.source_lyrics import read_words
from svp_alignment.audio.waveform import load_waveform,MODEL_RATE
from svp_alignment.audio.model_fingerprint import digest_file
from svp_alignment.audio.models import MODEL_CACHE,cached_model
from svp_alignment.audio.inference import infer_emissions

def save(path,value):
    with path.open('x',encoding='utf-8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)

def main():
    import numpy as np
    import torch,torchaudio
    from filelock import FileLock
    from transformers import Wav2Vec2ForCTC,Wav2Vec2FeatureExtractor
    from safetensors import safe_open
    from uroman import Uroman
    folder=Path(__file__).resolve().parent
    source=Path(r'E:\동영상_편집\AI_커버\BTS(방탄소년단) - DNA ver 힝구')
    paths=[source/'BTS (방탄소년단) DNA 여자 커버.svp',source/'BTS (방탄소년단) DNA 가사.txt',
           source/'1_BTS (방탄소년단) DNA_(Vocals).wav']
    hashes=[digest_file(p) for p in paths]
    assert hashes==['97cd39cee31e93b2682eef65fa130bc66496fba03525e8c1ce1d79134e8785e7',
                    'd0e29358979b1b731b18a11e455040fb74a83efd44fdf7e4c214f1cdc39aff19',
                    'e55c1e4259be717ffcf2ebac4e2cdd34117ada7f44bb8555533cb8937f5890a3']
    words=read_words(paths[1])
    phonetic=source_units(words)
    self_check()
    romanizer=Uroman()
    orthographic=[]
    for unit in phonetic:
        label=romanizer.romanize_string(unit['source_text'],lcode='kor').lower()
        label=''.join(c for c in label if 'a'<=c<='z')
        assert label,unit
        orthographic.append({**unit,'label':label,'basis':'UROMAN_SOURCE_UNIT_ORTHOGRAPHY_ABLATION'})
    audio,audio_info=load_waveform(paths[2])
    model_path=ROOT/'work/models/echora-mms-300m/701595f1be1125cce835d4e32fd432358ea8ed9f'
    assert digest_file(model_path/'model.safetensors')=='ac97765319ad0f94f42e665adeae668c605ed8b119369586d2e5caaf2f4ead6d'
    save(folder/'input.json',{'paths':list(map(str,paths)),'source_hashes':hashes,'audio':audio_info,
        'model_path':str(model_path),'phonetic_label_version':'independent-reviewed-v1',
        'reference_repository_commit':'9f701342776128fb0e528bef067f25ca464e0df0',
        'reference_code_license':'AGPL-3.0; research reference only; no production import',
        'no_remote_code_execution':True,'accuracy':'NOT_VERIFIED','listening':'NOT_RUN'})
    save(folder/'phonetic-source-units.json',phonetic)
    save(folder/'orthographic-source-units.json',orthographic)
    torch.set_num_threads(min(8,max(1,torch.get_num_threads())))
    started=time.time()
    lead_segments=[];second_segments=[]
    frame_count=1+(len(audio)-400)//320
    with FileLock(str(MODEL_CACHE.parent/'.alignment.lock')):
        model=None
        try:
            print('Loading pinned Echora, local standard Wav2Vec2ForCTC',flush=True)
            model,loading=Wav2Vec2ForCTC.from_pretrained(str(model_path),torch_dtype=torch.float16,
                attn_implementation='sdpa',local_files_only=True,output_loading_info=True)
            assert set(loading['unexpected_keys'])=={'stream2_head.bias','stream2_head.weight'},loading
            assert not loading['missing_keys'] and not loading['mismatched_keys'],loading
            model=model.to('cuda:0').eval()
            feature_config=json.loads((model_path/'processor_config.json').read_text(encoding='utf-8'))['feature_extractor']
            extractor=Wav2Vec2FeatureExtractor(**feature_config)
            vocab=json.loads((model_path/'vocab.json').read_text(encoding='utf-8'))
            with safe_open(model_path/'model.safetensors',framework='pt',device='cpu') as tensors:
                second_weight=tensors.get_tensor('stream2_head.weight').to('cuda:0',dtype=torch.float16)
                second_bias=tensors.get_tensor('stream2_head.bias').to('cuda:0',dtype=torch.float16)
            captured={}
            hook=model.lm_head.register_forward_pre_hook(lambda module,args:captured.update(hidden=args[0]))
            with torch.inference_mode():
                for core in range(0,frame_count,650):
                    stop=min(frame_count,core+650)
                    first=max(0,core-150);last=min(frame_count,stop+150)
                    signal=audio[first*320:(last-1)*320+400]
                    encoded=extractor(signal,sampling_rate=MODEL_RATE,return_tensors='pt')
                    inputs={key: tensor.to('cuda:0',dtype=torch.float16 if tensor.is_floating_point() else tensor.dtype)
                            for key,tensor in encoded.items()}
                    output=model(**inputs)
                    assert output.logits.shape[1]==last-first
                    lead=output.logits[0,core-first:stop-first].float().log_softmax(-1).cpu().numpy()
                    second=torch.nn.functional.linear(captured['hidden'],second_weight,second_bias)
                    second=second[0,core-first:stop-first].float().log_softmax(-1).cpu().numpy()
                    assert np.isfinite(lead).all() and np.isfinite(second).all()
                    lead_segments.append(lead);second_segments.append(second)
                    print(f'Echora frames {stop}/{frame_count}',flush=True)
            hook.remove()
            save(folder/'echora-inference.json',{'loading':loading,'feature_extractor':feature_config,
                'dtype':'float16 weights/compute; float32 log_softmax','frame_samples':320,'receptive_samples':400,
                'frame_center_samples':200,'chunk_frames':650,'context_frames':150,'blank_id':int(model.config.pad_token_id),
                'stream2_method':'Separate trained linear CTC head applied to the same lm_head input. No posterior max/fusion.',
                'stream2_limit':'All-transcript decode is diagnostic only; second head is trained for overlapping backing vocals.',
                'model_id':'hcX02/echora-mms-300m-multilingual-lyrics-forced-aligner',
                'revision':'701595f1be1125cce835d4e32fd432358ea8ed9f'})
        finally:
            del model
            captured={}
            gc.collect();torch.cuda.empty_cache()
        lead=np.concatenate(lead_segments);second=np.concatenate(second_segments)
        np.save(folder/'echora-lead-logprobs.npy',lead)
        np.save(folder/'echora-stream2-logprobs.npy',second)
        print('Echora inference saved; loading cached base MMS for controlled phonetic ablation',flush=True)
        mms_path=cached_model('MMS_FA')
        assert mms_path is not None
        base,base_labels,device=infer_emissions(audio,'MMS_FA',mms_path,
            lambda label,fraction:print('MMS '+label,flush=True))
        np.save(folder/'mms-logprobs.npy',base)
        save(folder/'mms-inference.json',{'model_path':str(mms_path),'model_sha256':digest_file(mms_path),
            'labels':base_labels,'device':device,'frame_samples':320,'frame_center_samples':200,
            'same_emissions_for_both_label_ablations':True})
    def decode(name,posterior,dictionary,units,blank,start_s):
        selected=[dict(u) for u in units]
        first_frame=max(0,math.ceil((start_s*MODEL_RATE-200)/320))
        emission=torch.from_numpy(np.ascontiguousarray(posterior[first_frame:],dtype=np.float32)).unsqueeze(0)
        targets=[];ranges=[]
        for unit in selected:
            begin=len(targets)
            targets.extend(dictionary[c] for c in unit['label'])
            ranges.append((begin,len(targets)))
        tensor=torch.tensor(targets,dtype=torch.long).unsqueeze(0)
        path,score=torchaudio.functional.forced_align(emission,tensor,blank=blank)
        spans=torchaudio.functional.merge_tokens(path[0],score[0].exp(),blank=blank)
        assert [s.token for s in spans]==targets
        all_chars=[]
        for index,span in enumerate(spans):
            all_chars.append({'char':next(k for k,v in dictionary.items() if v==span.token),
                'start':min(audio_info['duration'],(span.start+first_frame)*.02+.0125),
                'end':min(audio_info['duration'],(span.end+first_frame)*.02+.0125),
                'p':float(span.score),'token_index':index})
        for unit,(begin,end) in zip(selected,ranges):
            chars=all_chars[begin:end]
            unit.update(start=chars[0]['start'],end=chars[-1]['end'],
                p=sum(c['p'] for c in chars)/len(chars),char_start=begin,char_end=end)
        result=[]
        for index,word in enumerate(words):
            owned=[u for u in selected if u['global_word_index']==index]
            first,last=owned[0]['char_start'],owned[-1]['char_end']
            result.append({**word,'normalized':''.join(u['label'] for u in owned),
                'start':owned[0]['start'],'end':owned[-1]['end'],'p':sum(c['p'] for c in all_chars[first:last])/(last-first),
                'chars':all_chars[first:last],'status':'AUTO','reason':'Unverified forced CTC candidate',
                'observed_units':[{**u,'text':u['source_text'],'normalized':u['label'],
                    'char_start':u['char_start']-first,'char_end':u['char_end']-first,
                    'observation_method':'CTC'} for u in owned],
                'normalization_units':[{'source_start':u['source_start'],'source_end':u['source_end'],
                    'normalized':u['label'],'normalized_start':u['char_start']-first,
                    'normalized_end':u['char_end']-first} for u in owned],'observation_method':'CTC'})
        save(folder/(name+'.json'),{'words':result,'units':selected,'chars':all_chars,'first_frame':first_frame,
            'requested_start_s':start_s,'first_center_s':first_frame*.02+.0125,
            'accuracy':'NOT_VERIFIED','listening':'NOT_RUN',
            'positive_spans_are_guaranteed':'Forced CTC paths are nonempty by construction; this is not a coverage accuracy result.'})
        summary={'name':name,'first_s':result[0]['start'],'last_s':result[-1]['end'],
            'last_word_start_s':result[-1]['start'],'median_word_ctc_p':float(np.median([w['p'] for w in result])),
            'source_units':len(selected),'target_characters':len(targets),
            'word_p_below_005':sum(w['p']<.05 for w in result),
            'last_10_words':[{'source':w['source'],'start':w['start'],'end':w['end'],'p':w['p']} for w in result[-10:]]}
        print(json.dumps(summary,ensure_ascii=False),flush=True)
        return summary
    summaries=[]
    base_vocab={label:index for index,label in enumerate(base_labels)}
    for start in [0.,29.025]:
        suffix='full' if start==0 else 'score_window'
        for name,posterior,dictionary,units,blank in [
            ('echora_phonetic',lead,vocab,phonetic,29),
            ('echora_orthographic',lead,vocab,orthographic,29),
            ('mms_phonetic',base,base_vocab,phonetic,0),
            ('mms_orthographic',base,base_vocab,orthographic,0)]:
            summaries.append(decode(name+'_'+suffix,posterior,dictionary,units,blank,start))
    summaries.append(decode('echora_stream2_phonetic_diagnostic',second,vocab,phonetic,29,29.025))
    after=[digest_file(p) for p in paths];assert after==hashes
    save(folder/'summary.json',{'source_hashes_before':hashes,'source_hashes_after':after,
        'summaries':summaries,'seconds':time.time()-started,'accuracy':'NOT_VERIFIED','listening':'NOT_RUN'})
    print('DONE '+str(folder/'summary.json'),flush=True)

if __name__=='__main__':
    main()

