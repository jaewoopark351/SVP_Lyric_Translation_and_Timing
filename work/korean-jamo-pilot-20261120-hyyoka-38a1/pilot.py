"""One pinned native-jamo CTC model, isolated exact-DNA crop diagnostics."""
from pathlib import Path
import gc
import hashlib
import json
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from svp_alignment.alignment.source_lyrics import read_words
from svp_alignment.audio.waveform import load_waveform, MODEL_RATE
from svp_alignment.audio.models import MODEL_CACHE

FOLDER = Path(__file__).resolve().parent
REVISION = '9c00dc1ccac66c7486406bbd8ab89a92d38966f7'
MODEL = ROOT / 'work/models/korean-jamo-ctc' / REVISION
GUI_RESULT = ROOT / 'work/dna-real-gui-transport-20261119/run-05c486f0c3a242c9b4c2275211fb7cc9/result.json'
MMS_RESULT = GUI_RESULT.parent / 'test-project/work/gradio/822e2818-39a7-47ae-bee6-c57c8c7ed6c3/audio/result.json'
QWEN_ROOT = ROOT / 'work/timing-phrase-pilot-20261119-eight-86cd'
EXPECTED = ['97cd39cee31e93b2682eef65fa130bc66496fba03525e8c1ce1d79134e8785e7',
            'd0e29358979b1b731b18a11e455040fb74a83efd44fdf7e4c214f1cdc39aff19',
            'e55c1e4259be717ffcf2ebac4e2cdd34117ada7f44bb8555533cb8937f5890a3']
LEADS = [0x3131,0x3132,0x3134,0x3137,0x3138,0x3139,0x3141,0x3142,0x3143,
         0x3145,0x3146,0x3147,0x3148,0x3149,0x314a,0x314b,0x314c,0x314d,0x314e]
TAILS = [0,0x3131,0x3132,0x3133,0x3134,0x3135,0x3136,0x3137,0x3139,
         0x313a,0x313b,0x313c,0x313d,0x313e,0x313f,0x3140,0x3141,0x3142,
         0x3144,0x3145,0x3146,0x3147,0x3148,0x314a,0x314b,0x314c,0x314d,0x314e]


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(path, value):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        while block := stream.read(8 * 1024 * 1024):
            h.update(block)
    return h.hexdigest()


def decompose(character):
    value = ord(character) - 0xac00
    assert 0 <= value < 11172, 'Only explicitly selected Korean syllables are model targets.'
    parts = [chr(LEADS[value // 588]), chr(0x314f + value % 588 // 28)]
    if value % 28:
        parts.append(chr(TAILS[value % 28]))
    return ''.join(parts)


def edit_distance(left, right):
    previous=list(range(len(right)+1))
    for i,a in enumerate(left,1):
        current=[i]
        for j,b in enumerate(right,1):
            current.append(min(current[-1]+1,previous[j]+1,previous[j-1]+(a!=b)))
        previous=current
    return previous[-1]


def main():
    import numpy as np
    import soundfile as sf
    import torch
    import torchaudio
    from transformers import Wav2Vec2Config, Wav2Vec2FeatureExtractor, Wav2Vec2ForCTC
    from filelock import FileLock

    assert FOLDER.resolve() == FOLDER.absolute() and FOLDER.parent == ROOT / 'work'
    manifest = read(MODEL / 'download-manifest.json')
    assert manifest['revision'] == REVISION and manifest['license'] == 'apache-2.0'
    for entry in manifest['files']:
        assert digest(MODEL / entry['name']) == entry['sha256']
    original = read(GUI_RESULT)
    paths = list(map(Path, original['input_paths']))
    assert [digest(path) for path in paths] == EXPECTED
    words = read_words(paths[1])
    mms = read(MMS_RESULT)
    assert mms['provenance']['wav_sha256'] == EXPECTED[2]
    assert [word['source'] for word in mms['words']] == [word['source'] for word in words]
    signal, audio_info = load_waveform(paths[2])
    assert audio_info['frames'] == 10339140 and abs(audio_info['duration'] - 234.44761904761904) < 1e-9
    vocab = read(MODEL / 'vocab.json')
    inverse = {value:key for key,value in vocab.items()}
    config = Wav2Vec2Config.from_dict(read(MODEL / 'config.json'))
    blank = int(config.pad_token_id)
    separator = vocab['|']
    assert blank == vocab['[PAD]'] == 49 and config.vocab_size == len(vocab) == 50
    assert separator == 39
    all_jamo = [j for word in words for c in word['source'] if '\uac00' <= c <= '\ud7a3' for j in decompose(c)]
    assert not set(all_jamo) - set(vocab)
    contract = {'model_id':'hyyoka/wav2vec2-xlsr-korean-senior', 'revision':REVISION,
        'source_paths':list(map(str,paths)), 'source_hashes_before':EXPECTED, 'audio':audio_info,
        'model_manifest':str(MODEL/'download-manifest.json'), 'blank_id':blank, 'separator_id':separator,
        'blank_evidence':'Pinned model config and official training train.py explicitly set pad_token_id=49/vocab_size=50; local state head dimensions checked.',
        'training_code_read_only':'https://github.com/hyyoka/wav2vec2-korean-senior/blob/8da05974f5d23065949845b1178fa5fa3b2ba404/train.py',
        'tokenizer_conflict':'Tokenizer declares added <pad>=52, but trained head has 50 classes and blank49=[PAD]. No AutoTokenizer loading or special-token extension is used.',
        'targets':'Exact compatibility-jamo decomposition of selected source Hangul; actual word separator | is a nonblank target39. No Latin/UNK targets.',
        'source_hangul_jamo_count':len(all_jamo), 'source_hangul_oov':[],
        'not_universal_hangul':'Four rare compound codas are absent: U+3133, U+313D, U+313E, U+313F. Exact supplied Korean targets are covered.',
        'mixed_source_scope':'English source words remain in original TXT and comparison ledger. This is not full mixed-lyric alignment.',
        'model_terms':'Model card explicitly Apache-2.0; upstream fleek model has no card/license; production provenance review remains unresolved.',
        'accuracy':'NOT_VERIFIED', 'listening':'NOT_RUN', 'production_edits':False,
        'synthesis':'NOT_RUN', 'svp_outputs':False}
    save(FOLDER/'input-contract.json', contract)
    specs = [('first_two', [i for i,w in enumerate(words) if w['line'] in (1,2)],29.025,36.5,False),
             ('line23_wide', [i for i,w in enumerate(words) if w['line']==23],90.0,95.5,False),
             ('line23_tight', [i for i,w in enumerate(words) if w['line']==23],91.5,95.5,False),
             ('ending_dna', [260],229.9,audio_info['duration'],True),
             ('ending_dna_wide', [260],228.1,audio_info['duration'],True)]
    save(FOLDER/'window-plan.json', {'plans':specs,
        'line23_evidence':'Whisper word candidates: first word90.24-91.86, following words91.86-94.46; original note run200+ begins91.695. Wide preserves earliest coarse candidate; tight is sensitivity only.',
        'ending_evidence':'Full original WAV retained. Exact source word260 is DNA; explicit D=디,N=엔,A=에이 alias is hypothesis sidecar only.'})
    extractor = Wav2Vec2FeatureExtractor(**read(MODEL/'preprocessor_config.json'))
    torch.set_num_threads(min(8,torch.get_num_threads()))
    summaries=[]
    started=time.time()
    with FileLock(str(MODEL_CACHE.parent/'.alignment.lock')):
        model=None
        try:
            print('Loading pinned local Wav2Vec2ForCTC; no remote code.',flush=True)
            state=torch.load(MODEL/'pytorch_model.bin',map_location='cpu',weights_only=True)
            assert state['lm_head.weight'].shape == (50,1024)
            model=Wav2Vec2ForCTC(config)
            incompatible=model.load_state_dict(state,strict=True)
            assert not incompatible.missing_keys and not incompatible.unexpected_keys
            del state
            model.eval().to(device='cuda:0',dtype=torch.float16)
            for name,indices,start,end,alias in specs:
                folder=FOLDER/name
                folder.mkdir(exist_ok=False)
                first,last=round(start*MODEL_RATE),round(end*MODEL_RATE)
                crop=signal[first:last]
                offset=first/MODEL_RATE
                actual_end=min(audio_info['duration'],last/MODEL_RATE)
                sf.write(folder/'audio-16k-mono-float.wav',crop,MODEL_RATE,subtype='FLOAT')
                target=[]; units=[]; ranges=[]
                for position,index in enumerate(indices):
                    word=words[index]
                    if position: target.append(separator)
                    begin=len(target)
                    if alias:
                        assert word['source']=='DNA'
                        letters=[('디',0,1),('엔',1,2),('에',2,3),('이',2,3)]
                    else:
                        assert all('\uac00'<=c<='\ud7a3' for c in word['source'])
                        letters=[(c,k,k+1) for k,c in enumerate(word['source'])]
                    for text,source_start,source_end in letters:
                        jamo=decompose(text)
                        begin_unit=len(target)
                        target.extend(vocab[j] for j in jamo)
                        units.append({'source_word_index':index,'source_text':word['source'],
                            'source_char_start':source_start,'source_char_end':source_end,
                            'text':text,'jamo':jamo,'target_start':begin_unit,'target_end':len(target),
                            'boundary_basis':'LEXICAL_ALIAS_JAMO_HYPOTHESIS' if alias else 'NATIVE_JAMO_CTC'})
                    ranges.append((index,begin,len(target)))
                assert blank not in target and vocab['[UNK]'] not in target
                encoded=extractor(crop,sampling_rate=MODEL_RATE,return_tensors='pt')
                inputs={key:value.to('cuda:0',dtype=torch.float16 if value.is_floating_point() else value.dtype) for key,value in encoded.items()}
                before=time.time()
                with torch.inference_mode():
                    posterior=model(**inputs).logits[0].float().log_softmax(-1).cpu().numpy()
                np.save(folder/'logprobs.npy',posterior,allow_pickle=False)
                expected_frames=1+(len(crop)-400)//320
                assert len(posterior)==expected_frames
                path,scores=torchaudio.functional.forced_align(torch.from_numpy(posterior).unsqueeze(0),
                    torch.tensor(target,dtype=torch.long).unsqueeze(0),blank=blank)
                spans=torchaudio.functional.merge_tokens(path[0],scores[0].exp(),blank=blank)
                assert [span.token for span in spans]==target
                characters=[{'target_index':i,'label':inverse[span.token],'label_id':span.token,
                    'start_frame':int(span.start),'end_frame':int(span.end),
                    'start_s':min(actual_end,offset+(span.start*320+200)/MODEL_RATE),
                    'end_s':min(actual_end,offset+(span.end*320+200)/MODEL_RATE),
                    'ctc_p':float(span.score)} for i,span in enumerate(spans)]
                for unit in units:
                    owned=characters[unit['target_start']:unit['target_end']]
                    unit.update(start_s=owned[0]['start_s'],end_s=owned[-1]['end_s'],
                                ctc_p=float(np.mean([item['ctc_p'] for item in owned])))
                qw=read(QWEN_ROOT/('first_two' if name=='first_two' else 'drop_first_line_23' if name.startswith('line23') else 'ending')/'mapped.json')
                qrows=qw['word_rows_source_time'] if isinstance(qw,dict) else qw
                qby={row['global_word_index']:row for row in qrows}
                comparisons=[]
                for index,begin,stop in ranges:
                    owned=[unit for unit in units if unit['source_word_index']==index]
                    old=mms['words'][index]
                    q=qby.get(index,{})
                    comparisons.append({'source_word_index':index,'source':words[index]['source'],
                        'native_start_s':characters[begin]['start_s'],'native_end_s':characters[stop-1]['end_s'],
                        'native_units':owned,'mms_start_s':old['start'],'mms_end_s':old['end'],
                        'mms_units':old.get('observed_units',[]),'mms_p':old['p'],
                        'qwen_phrase_start_s':q.get('phrase_start_s'),'qwen_phrase_end_s':q.get('phrase_end_s'),
                        'qwen_phrase_units':q.get('phrase_units',[]),
                        'comparison_status':'MODEL_ESTIMATES_ONLY_NO_GROUND_TRUTH'})
                greedy=np.argmax(posterior,axis=1).tolist()
                greedy_labels=[inverse[token] for k,token in enumerate(greedy) if token!=blank and (k==0 or token!=greedy[k-1])]
                counts={inverse[token]:greedy.count(token) for token in sorted(set(greedy))}
                target_text=''.join(inverse[token] for token in target)
                greedy_text=''.join(greedy_labels)
                greedy_distance=edit_distance(target_text,greedy_text)
                save(folder/'raw.json', {'name':name,'source_indices':indices,'requested_window':[start,end],
                    'sample_window':[first,last],'actual_window':[offset,actual_end],'frame_stride':320,
                    'frame_center':200,'receptive_samples':400,'sample_rate':MODEL_RATE,
                    'dtype':'float16 weights and compute; float32 logsoftmax/CTC alignment',
                    'target_ids':target,'jamo_characters':characters,'syllable_candidates':units,
                    'greedy_jamo_text':greedy_text,'greedy_argmax_frames':counts,
                    'target_jamo_text':target_text,'greedy_target_edit_distance':greedy_distance,
                    'greedy_comparison_limit':'Exact target-label spelling diagnostic, not manually established phonetic accuracy. Wider crop can contain additional unselected speech.',
                    'comparison':comparisons,'inference_seconds':time.time()-before,
                    'forced_path_limit':'Every forced target has positive span by construction; this is not accuracy or coverage.',
                    'accuracy':'NOT_VERIFIED','listening':'NOT_RUN'})
                summary={'name':name,'source_words':len(indices),'alias':alias,'window':[offset,actual_end],
                    'first_s':units[0]['start_s'],'last_s':units[-1]['end_s'],
                    'native_syllables':len(units),'median_unit_ctc_p':float(np.median([u['ctc_p'] for u in units])),
                    'target_jamo_length':len(target),'greedy_jamo_length':len(greedy_text),
                    'greedy_target_edit_distance':greedy_distance,
                    'unit_p_below_005':sum(u['ctc_p']<.05 for u in units),
                    'edge_units':sum(u['start_s']-offset<.04 or actual_end-u['end_s']<.04 for u in units),
                    'word_starts':[{'word_index':row['source_word_index'],'native_s':row['native_start_s'],
                                   'mms_s':row['mms_start_s'],'qwen_s':row['qwen_phrase_start_s']} for row in comparisons]}
                summaries.append(summary)
                print(json.dumps(summary,ensure_ascii=True),flush=True)
        finally:
            del model
            gc.collect()
            torch.cuda.empty_cache()
    after=[digest(path) for path in paths]
    assert after==EXPECTED
    save(FOLDER/'summary.json', {'source_hashes_before':EXPECTED,'source_hashes_after':after,
        'model_id':contract['model_id'],'revision':REVISION,'summaries':summaries,'seconds':time.time()-started,
        'accuracy':'NOT_VERIFIED','listening':'NOT_RUN','production_edits':False,'gpu_released':True,
        'limits':['Speech/senior domain; no singing ground truth.','Latin excluded from Korean crops, not removed from source.',
                  'Final DNA Korean labels are explicit alias hypotheses only.','CTC posterior scores are not calibrated word accuracy.']})
    print('COMPLETE; GPU released; all three source hashes unchanged.',flush=True)


if __name__=='__main__':
    main()
