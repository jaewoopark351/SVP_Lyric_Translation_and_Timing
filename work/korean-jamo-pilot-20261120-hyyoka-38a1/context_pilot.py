"""Fair final-word context check using the same pinned native-jamo model."""
from pathlib import Path
import gc
import json
import time
from pilot import ROOT, FOLDER, MODEL, GUI_RESULT, MMS_RESULT, EXPECTED, REVISION, MODEL_CACHE
from pilot import read, save, digest, decompose, edit_distance
from svp_alignment.alignment.source_lyrics import read_words
from svp_alignment.audio.waveform import load_waveform, MODEL_RATE


def main():
    import numpy as np
    import soundfile as sf
    import torch
    import torchaudio
    from transformers import Wav2Vec2Config, Wav2Vec2FeatureExtractor, Wav2Vec2ForCTC
    from filelock import FileLock

    assert read(MODEL/'download-manifest.json')['revision']==REVISION
    paths=list(map(Path,read(GUI_RESULT)['input_paths']))
    before=[digest(path) for path in paths]
    assert before==EXPECTED
    words=read_words(paths[1])
    assert words[260]['source']=='DNA' and all(all('\uac00'<=c<='\ud7a3' for c in words[i]['source']) for i in (258,259))
    signal,audio_info=load_waveform(paths[2])
    assert audio_info['frames']==10339140 and abs(audio_info['duration']-234.44761904761904)<1e-9
    vocab=read(MODEL/'vocab.json'); inverse={v:k for k,v in vocab.items()}
    config=Wav2Vec2Config.from_dict(read(MODEL/'config.json'))
    assert config.vocab_size==50 and config.pad_token_id==vocab['[PAD]']==49 and vocab['|']==39
    extractor=Wav2Vec2FeatureExtractor(**read(MODEL/'preprocessor_config.json'))
    torch.set_num_threads(min(8,torch.get_num_threads()))
    summaries=[];started=time.time()
    with FileLock(str(MODEL_CACHE.parent/'.alignment.lock')):
        model=None
        try:
            print('Loading pinned cached model for two final-context windows.',flush=True)
            state=torch.load(MODEL/'pytorch_model.bin',map_location='cpu',weights_only=True)
            assert state['lm_head.weight'].shape==(50,1024)
            model=Wav2Vec2ForCTC(config)
            loading=model.load_state_dict(state,strict=True)
            assert not loading.missing_keys and not loading.unexpected_keys
            del state
            model.eval().to('cuda:0',dtype=torch.float16)
            for name,start in [('ending_context',227.8),('ending_context_wide',226.5)]:
                folder=FOLDER/name;folder.mkdir(exist_ok=False)
                first,last=round(start*MODEL_RATE),round(audio_info['duration']*MODEL_RATE)
                crop=signal[first:last];offset=first/MODEL_RATE
                sf.write(folder/'audio-16k-mono-float.wav',crop,MODEL_RATE,subtype='FLOAT')
                targets=[];units=[]
                for index in (258,259,260):
                    if targets:targets.append(vocab['|'])
                    parts=[('디',0,1),('엔',1,2),('에',2,3),('이',2,3)] if index==260 else [(c,k,k+1) for k,c in enumerate(words[index]['source'])]
                    for text,a,b in parts:
                        jamo=decompose(text);begin=len(targets)
                        targets.extend(vocab[c] for c in jamo)
                        units.append({'source_word_index':index,'source_text':words[index]['source'],
                            'source_char_start':a,'source_char_end':b,'text':text,'jamo':jamo,
                            'target_start':begin,'target_end':len(targets),
                            'boundary_basis':'LEXICAL_ALIAS_JAMO_HYPOTHESIS' if index==260 else 'NATIVE_JAMO_CTC'})
                assert 49 not in targets and vocab['[UNK]'] not in targets
                encoded=extractor(crop,sampling_rate=MODEL_RATE,return_tensors='pt')
                with torch.inference_mode():
                    logits=model(**{k:v.to('cuda:0',dtype=torch.float16 if v.is_floating_point() else v.dtype) for k,v in encoded.items()}).logits[0]
                    posterior=logits.float().log_softmax(-1).cpu().numpy()
                np.save(folder/'logprobs.npy',posterior,allow_pickle=False)
                assert len(posterior)==1+(len(crop)-400)//320
                path,scores=torchaudio.functional.forced_align(torch.from_numpy(posterior).unsqueeze(0),torch.tensor(targets).unsqueeze(0),blank=49)
                spans=torchaudio.functional.merge_tokens(path[0],scores[0].exp(),blank=49)
                assert [span.token for span in spans]==targets
                chars=[{'target_index':i,'label':inverse[span.token],'label_id':span.token,
                    'start_frame':int(span.start),'end_frame':int(span.end),
                    'start_s':min(audio_info['duration'],offset+(span.start*320+200)/MODEL_RATE),
                    'end_s':min(audio_info['duration'],offset+(span.end*320+200)/MODEL_RATE),'ctc_p':float(span.score)} for i,span in enumerate(spans)]
                for unit in units:
                    owned=chars[unit['target_start']:unit['target_end']]
                    unit.update(start_s=owned[0]['start_s'],end_s=owned[-1]['end_s'],ctc_p=float(np.mean([c['ctc_p'] for c in owned])))
                greedy=posterior.argmax(axis=1).tolist()
                predicted=''.join(inverse[token] for i,token in enumerate(greedy) if token!=49 and (i==0 or token!=greedy[i-1]))
                target_text=''.join(inverse[token] for token in targets)
                words_out=[{'source_word_index':index,'source':words[index]['source'],
                    'start_s':next(u['start_s'] for u in units if u['source_word_index']==index),
                    'end_s':next(u['end_s'] for u in reversed(units) if u['source_word_index']==index)} for index in (258,259,260)]
                save(folder/'raw.json',{'requested_window':[start,audio_info['duration']],
                    'sample_window':[first,last],'offset_applied_once_s':offset,
                    'target_source_indices':[258,259,260],'source_hashes':before,
                    'jamo_characters':chars,'syllable_candidates':units,'words':words_out,
                    'target_ids':targets,'target_jamo_text':target_text,'greedy_jamo_text':predicted,
                    'greedy_target_edit_distance':edit_distance(target_text,predicted),
                    'greedy_argmax_frames':{inverse[token]:greedy.count(token) for token in sorted(set(greedy))},
                    'frame_contract':{'sample_rate':16000,'stride_samples':320,'center_samples':200,'receptive_samples':400},
                    'context_purpose':'Preceding two exact Korean source words retained to avoid DNA-only target absorbing their audio. Wide crop may include earlier unselected Latin repeat audio; that remains a limitation.',
                    'alias_ownership':'D->디, N->엔, A->에이, each observed jamo is grouped into the explicit alias syllable/source range; no evenly split source-letter times.',
                    'accuracy':'NOT_VERIFIED','listening':'NOT_RUN','production_edits':False})
                summary={'name':name,'words':words_out,'dna_alias_units':[u for u in units if u['source_word_index']==260],
                    'target_jamo_length':len(targets),'greedy_jamo_length':len(predicted),
                    'greedy_target_edit_distance':edit_distance(target_text,predicted),
                    'dna_units_below_005':sum(u['ctc_p']<.05 for u in units if u['source_word_index']==260)}
                summaries.append(summary);print(json.dumps(summary,ensure_ascii=True),flush=True)
        finally:
            del model
            gc.collect();torch.cuda.empty_cache()
    after=[digest(path) for path in paths];assert after==EXPECTED
    save(FOLDER/'context-summary.json',{'summaries':summaries,'source_hashes_before':before,'source_hashes_after':after,
        'seconds':time.time()-started,'model_id':'hyyoka/wav2vec2-xlsr-korean-senior','revision':REVISION,
        'accuracy':'NOT_VERIFIED','listening':'NOT_RUN','production_edits':False,'gpu_released':True})
    print('COMPLETE; GPU released; original hashes preserved.',flush=True)


if __name__=='__main__':
    main()
