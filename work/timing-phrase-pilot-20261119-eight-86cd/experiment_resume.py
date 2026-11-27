"""Actual DNA cached-Qwen phrase experiments; production and inputs stay immutable."""
from pathlib import Path
import sys, json, time, math, gc, re
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from svp_alignment.audio.model_fingerprint import digest_file
from svp_alignment.audio.qwen_cache import cached_qwen, qwen_digest
from svp_alignment.audio.models import MODEL_CACHE
from svp_alignment.audio.waveform import load_waveform, MODEL_RATE
from svp_alignment.audio.transcript import normalize_words, qwen_alignment_text
from svp_alignment.audio.qwen_reference import map_observations
from svp_alignment.audio.qwen_observations import _write_observations
from svp_alignment.audio.model_catalog import QWEN_MODEL
from svp_alignment.alignment.source_lyrics import read_words

def save(path, obj):
    if path.exists():
        assert json.loads(path.read_text(encoding='utf-8')) == obj, str(path)
        return
    with path.open('x',encoding='utf-8') as stream:
        json.dump(obj,stream,ensure_ascii=False,indent=2,allow_nan=False)

def main():
    import soundfile as sf
    import torch
    from filelock import FileLock
    from qwen_asr import Qwen3ForcedAligner
    folder=Path(__file__).resolve().parent
    assert folder.parent == (ROOT/'work').resolve()
    source=Path(r'E:\동영상_편집\AI_커버\BTS(방탄소년단) - DNA ver 힝구')
    paths=[source/'BTS (방탄소년단) DNA 여자 커버.svp',
           source/'BTS (방탄소년단) DNA 가사.txt',
           source/'1_BTS (방탄소년단) DNA_(Vocals).wav']
    hashes=[digest_file(p) for p in paths]
    assert hashes==['97cd39cee31e93b2682eef65fa130bc66496fba03525e8c1ce1d79134e8785e7',
                    'd0e29358979b1b731b18a11e455040fb74a83efd44fdf7e4c214f1cdc39aff19',
                    'e55c1e4259be717ffcf2ebac4e2cdd34117ada7f44bb8555533cb8937f5890a3']
    words=read_words(paths[1])
    mms_path=ROOT/'work/korean-validation-dna-mms-20261119/audio/result.json'
    mms=json.loads(mms_path.read_text(encoding='utf-8'))
    assert [w['source'] for w in words]==[w['source'] for w in mms['words']]
    global_path=ROOT/'work/korean-validation-dna-revised-20261119/audio/result.json'
    global_qwen=json.loads(global_path.read_text(encoding='utf-8'))
    signal,audio_info=load_waveform(paths[2])
    model_path=cached_qwen()
    assert model_path is not None, 'No model downloads permitted.'
    model_hash=qwen_digest(model_path)
    plan=[('first_two',1,2,29.025,36.5),('rap_first',5,12,42.0,58.9),
          ('chorus_first',13,16,58.4,73.0),('drop_first',22,25,87.75,103.65),
          ('mixed_second_verse',26,32,103.55,120.0),('rap_second',33,36,119.8,134.0),
          ('drop_second',46,49,162.5,182.2),('ending',60,66,216.4,audio_info['duration'])]
    save(folder/'input-resume.json',{'source_paths':list(map(str,paths)),'input_hashes':hashes,
        'source_audio':audio_info,'mms_cache_path':str(mms_path),'global_qwen_path':str(global_path),
        'model_id':QWEN_MODEL,'model_path':str(model_path),'model_sha256':model_hash,
        'segmentation':'MMS coarse line windows; not listening verified',
        'normalization':'existing qwen_alignment_text Hangul syllable spaces',
        'planned_phrases':plan,'accuracy':'NOT_VERIFIED','listening':'NOT_RUN'})
    summaries=[]
    started=time.time()
    torch.set_num_threads(min(8,max(1,torch.get_num_threads())))
    dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    def run_phrase(spec,aligner,variant='broad'):
        name,first_line,last_line,start,end=spec
        block=[{**w,'global_word_index':i} for i,w in enumerate(words) if first_line<=w['line']<=last_line]
        normalized=normalize_words(block,QWEN_MODEL,'kor')
        text=qwen_alignment_text(normalized,'Korean')
        first_sample,last_sample=round(start*MODEL_RATE),round(end*MODEL_RATE)
        crop=signal[first_sample:last_sample]
        offset=first_sample/MODEL_RATE
        actual_duration=len(crop)/MODEL_RATE
        target=folder/name
        if (target/'summary.json').exists():
            saved=json.loads((target/'summary.json').read_text(encoding='utf-8'))
            summaries.append(saved)
            print('REUSED completed '+name,flush=True)
            return saved
        target.mkdir(exist_ok=True)
        if not (target/'audio-16k-mono-float.wav').exists():
            sf.write(target/'audio-16k-mono-float.wav',crop,MODEL_RATE,subtype='FLOAT')
        save(target/'request.json',{'first_line':first_line,'last_line':last_line,
            'word_indices':[w['global_word_index'] for w in block],
            'words':block,'normalized_words':normalized,'model_text':text,
            'source_start_sample':first_sample,'source_stop_sample':last_sample,
            'offset_s':offset,'duration_s':actual_duration,'variant':variant})
        before=time.time()
        raw_reused=(target/'raw-qwen-units.json').exists()
        if not raw_reused:
            with torch.inference_mode():
                result=aligner.align(audio=(crop,MODEL_RATE),text=text,language='Korean')
            assert len(result)==1
            _write_observations(target/'raw-qwen-units.json',result[0].items,actual_duration,'Korean')
        raw=json.loads((target/'raw-qwen-units.json').read_text(encoding='utf-8'))['items']
        reason=''
        try:
            mapped=map_observations(normalized,raw,actual_duration)
        except Exception as error:
            mapped=[]
            reason=f'{type(error).__name__}: {error}'
        global_indices=[w['global_word_index'] for w in block]
        word_rows=[]
        for local,w in enumerate(mapped):
            i=global_indices[local]
            old=global_qwen['words'][i]
            mm=mms['words'][i]
            word_rows.append({'global_word_index':i,'line':words[i]['line'],'source':w['source'],
                'phrase_status':w['status'],'reason':w.get('reason',''),
                'phrase_start_s':None if w['start'] is None else w['start']+offset,
                'phrase_end_s':None if w['end'] is None else w['end']+offset,
                'phrase_units':[{**u,'start':u['start']+offset,'end':u['end']+offset}
                                for u in w['observed_units']],
                'full_qwen_status':old['status'],'full_qwen_start_s':old['start'],'full_qwen_end_s':old['end'],
                'mms_start_s':mm['start'],'mms_end_s':mm['end'],'mms_p':mm['p'],
                'mms_units':mm.get('observed_units',[])})
        def valid(u):
            a,b=u['start_time'],u['end_time']
            return (isinstance(a,(int,float)) and isinstance(b,(int,float))
                    and math.isfinite(a) and math.isfinite(b) and 0<=a<b<=actual_duration)
        zero=[{**u,'source_start_s':u['start_time']+offset,'source_end_s':u['end_time']+offset}
              for u in raw if isinstance(u['start_time'],(int,float)) and u['start_time']==u['end_time']]
        overlaps=sum(b['start_time']<a['end_time'] for a,b in zip(raw,raw[1:])
            if isinstance(a['end_time'],(int,float)) and isinstance(b['start_time'],(int,float)))
        disagreements=[{'word_index':r['global_word_index'],'source':r['source'],
                         'start_delta_s':r['phrase_start_s']-r['mms_start_s'],
                         'end_delta_s':r['phrase_end_s']-r['mms_end_s']}
                        for r in word_rows if r['phrase_start_s'] is not None and r['mms_start_s'] is not None]
        large=[r for r in disagreements if abs(r['start_delta_s'])>.2 or abs(r['end_delta_s'])>.4]
        summary={'name':name,'variant':variant,'lines':[first_line,last_line],
            'word_range':[global_indices[0],global_indices[-1]],'crop_source_s':[offset,offset+actual_duration],
            'expected_words':len(block),'expected_hangul_syllables':sum(len(re.findall(r'[\uac00-\ud7a3]',w['source'])) for w in block),
            'model_input_units':len(text.split()),'raw_units':len(raw),'valid_raw_spans':sum(valid(u) for u in raw),
            'zero_spans':len(zero),'raw_overlaps':overlaps,'valid_words':sum(w['status']=='AUTO' for w in mapped),
            'accepted_units':sum(len(w['observed_units']) for w in mapped),
            'full_qwen_valid_words':sum(global_qwen['words'][i]['status']=='AUTO' for i in global_indices),
            'raw_reused':raw_reused,'map_failure':reason,'seconds':round(time.time()-before,3),
            'zero_span_units':zero,'large_model_disagreements':large,
            'accuracy':'NOT_VERIFIED','listening':'NOT_RUN'}
        save(target/'mapped.json',{'words':mapped,'word_rows_source_time':word_rows,'disagreements':disagreements})
        save(target/'summary.json',summary)
        summaries.append(summary)
        print(json.dumps({k:v for k,v in summary.items() if k not in ('zero_span_units','large_model_disagreements')},ensure_ascii=False),flush=True)
        return summary
    aligner=None
    with FileLock(str(MODEL_CACHE.parent/'.alignment.lock')):
        try:
            print('Loading cached Qwen once',flush=True)
            aligner=Qwen3ForcedAligner.from_pretrained(str(model_path),dtype=dtype,
                device_map='cuda:0',attn_implementation='sdpa',local_files_only=True)
            broad=[run_phrase(spec,aligner) for spec in plan]
            for group in [x for x in broad if x['name'] in ('drop_first','drop_second')
                          and (x['zero_spans'] or x['valid_words']<x['expected_words'])]:
                for line in range(group['lines'][0],group['lines'][1]+1):
                    line_words=[w for w in mms['words'] if w['line']==line]
                    first_index=line_words[0]['word_index']
                    last_index=line_words[-1]['word_index']
                    a=line_words[0]['start']
                    b=line_words[-1]['end']
                    if a is None or b is None:
                        continue
                    # Both adjacent tails may be wrong: boundaries remain coarse priors.
                    a=max(group['crop_source_s'][0],a-.3)
                    b=min(group['crop_source_s'][1],b+.3)
                    run_phrase((group['name']+f'_line_{line}',line,line,a,b),aligner,'single_line')
        finally:
            del aligner
            gc.collect()
            torch.cuda.empty_cache()
    after_hashes=[digest_file(p) for p in paths]
    assert hashes==after_hashes
    save(folder/'experiment-summary.json',{'source_hashes_before':hashes,'source_hashes_after':after_hashes,
        'model_id':QWEN_MODEL,'model_sha256':model_hash,'summaries':summaries,'seconds':round(time.time()-started,3),
        'accuracy':'NOT_VERIFIED','listening':'NOT_RUN',
        'interpretation':'Valid span coverage and cross-model disagreement; neither is heard timing accuracy. No SVP or production change.'})
    print('DONE '+str(folder/'experiment-summary.json'),flush=True)

if __name__=='__main__':
    main()

