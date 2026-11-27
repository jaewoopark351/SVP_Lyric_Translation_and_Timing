"""CPU-only candidate and explicit letter-name ablation on preserved emissions."""
from pathlib import Path
import json,sys,copy,math
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from svp_alignment.project import read_project
from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.verification.general_lyrics import verify_placement

def save(path,value):
    with path.open('x',encoding='utf-8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)

def decode(posterior,dictionary,units,blank,duration,words):
    import torch,torchaudio,numpy as np
    first_frame=math.ceil((29.025*16000-200)/320)
    target=[];ranges=[]
    for unit in units:
        start=len(target);target.extend(dictionary[c] for c in unit['label']);ranges.append((start,len(target)))
    path,scores=torchaudio.functional.forced_align(torch.from_numpy(np.ascontiguousarray(posterior[first_frame:],dtype=np.float32)).unsqueeze(0),
                torch.tensor(target,dtype=torch.long).unsqueeze(0),blank=blank)
    spans=torchaudio.functional.merge_tokens(path[0],scores[0].exp(),blank=blank)
    assert [s.token for s in spans]==target
    inverse={value:key for key,value in dictionary.items()}
    chars=[{'char':inverse[s.token],'start':min(duration,(s.start+first_frame)*.02+.0125),
            'end':min(duration,(s.end+first_frame)*.02+.0125),'p':float(s.score)} for s in spans]
    observed=[]
    for unit,(a,b) in zip(units,ranges):
        selection=chars[a:b]
        observed.append({**unit,'text':unit['source_text'],'normalized':unit['label'],
                'start':selection[0]['start'],'end':selection[-1]['end'],
                'p':sum(c['p'] for c in selection)/len(selection),'char_start':a,'char_end':b,
                'observation_method':'CTC'})
    result=[]
    for index,word in enumerate(words):
        current=[u for u in observed if u['global_word_index']==index]
        a,b=current[0]['char_start'],current[-1]['char_end']
        result.append({**word,'normalized':''.join(u['label'] for u in current),
            'start':current[0]['start'],'end':current[-1]['end'],
            'p':sum(c['p'] for c in chars[a:b])/(b-a),'chars':chars[a:b],
            'status':'AUTO','reason':'Unverified CTC letter-name override experiment',
            'observed_units':[{**u,'char_start':u['char_start']-a,'char_end':u['char_end']-a} for u in current],
            'normalization_units':[{'source_start':u['source_start'],'source_end':u['source_end'],
                'normalized':u['label'],'normalized_start':u['char_start']-a,'normalized_end':u['char_end']-a} for u in current],
            'observation_method':'CTC'})
    return result

def main():
    import numpy as np
    folder=Path(__file__).resolve().parent
    details=json.loads((folder/'input.json').read_text(encoding='utf-8'))
    document=read_project(Path(details['paths'][0]),uploaded=True)
    notes=document.target_notes()
    originals=copy.deepcopy(notes)
    reference=json.loads((folder/'echora_phonetic_score_window.json').read_text(encoding='utf-8'))
    words=[{key:w[key] for key in ('word_index','line','column','source')} for w in reference['words']]
    units=json.loads((folder/'phonetic-source-units.json').read_text(encoding='utf-8'))
    aliases=[]
    for unit in units:
        if unit['source_text'].casefold()=='dna':
            assert unit['source_end']-unit['source_start']==3
            for index,label in enumerate(['di','en','ei']):
                a=unit['source_start']+index
                aliases.append({**unit,'source_start':a,'source_end':a+1,
                    'source_text':unit['source_text'][index:index+1],'label':label,
                    'basis':'EXPLICIT_DNA_LETTER_NAME_ALIAS_UNVERIFIED'})
        else:
            aliases.append(dict(unit))
    for i,w in enumerate(words):
        assert ''.join(u['source_text'] for u in aliases if u['global_word_index']==i)==w['source']
    save(folder/'dna-letter-name-alias-source-units.json',aliases)
    vocab=json.loads((Path(details['model_path'])/'vocab.json').read_text())
    base_labels=json.loads((folder/'mms-inference.json').read_text())['labels']
    alias_outputs={}
    for name,file,dictionary,blank in [('echora','echora-lead-logprobs.npy',vocab,29),
                                      ('mms','mms-logprobs.npy',{c:i for i,c in enumerate(base_labels)},0)]:
        mapped=decode(np.load(folder/file),dictionary,aliases,blank,details['audio']['duration'],words)
        save(folder/(name+'_dna_letter_names_score_window.json'),{'words':mapped,'override':'DNA D→di,N→en,A→ei; source fragments preserved',
            'accuracy':'NOT_VERIFIED','listening':'NOT_RUN'})
        alias_outputs[name]=mapped
    names=['echora_phonetic_score_window','echora_orthographic_score_window','mms_phonetic_score_window','mms_orthographic_score_window']
    data={name:json.loads((folder/(name+'.json')).read_text(encoding='utf-8'))['words'] for name in names}
    data.update({name+'_dna_letter_names_score_window':value for name,value in alias_outputs.items()})
    summary=[]
    for name,mapped in data.items():
        raw=copy.deepcopy(mapped)
        result=match_words_to_notes(words,mapped,notes)
        after=[dict(note,lyrics=result['lyric_fields'].get(index,note['lyrics'])) for index,note in enumerate(notes)]
        checked=verify_placement(words,result,after)
        assert notes==originals and mapped==raw
        heads=[(index,ids[0]) for index,ids in result['assignments'].items()
               if result['note_actions'][index]['action']=='WORD_START']
        differences=[notes[index]['start_s']-result['syllables'][sid]['word_start'] for index,sid in heads]
        lastdna=[{'word_index':i,'source':w['source'],'start':w['start'],'end':w['end'],'p':w['p'],
                  'units':w.get('observed_units',[]),'notes':result['word_spans'].get(i,[])}
                for i,w in enumerate(mapped) if 'dna' in w['source'].casefold()]
        row={'name':name,'placed_words':checked['placed_words'],'expected_words':len(words),
             'unplaced':[{'word_index':index,'source':words[index]['source'],'reason':reason} for index,reason in result['unplaced'].items()],
             'compressed_notes':sum(len(ids)>1 for ids in result['assignments'].values()),
             'sustains':len(result['continuations']),'unassigned_notes':sum(action['action']=='UNASSIGNED_ORIGINAL' for action in result['note_actions'].values()),
             'median_abs_word_head_model_delta_ms':float(np.median(np.abs(differences))*1000),
             'word_head_model_delta_over_200ms':sum(abs(x)>.2 for x in differences),
             'dna_candidates':lastdna,'last_word':{'source':mapped[-1]['source'],'start':mapped[-1]['start'],'end':mapped[-1]['end'],'p':mapped[-1]['p']},
             'accuracy':'NOT_VERIFIED','interpretation':'Placement structure and model residuals, not heard timing accuracy'}
        save(folder/(name+'.placement.json'),{'alignment':result,'summary':row})
        summary.append(row)
        print(json.dumps({k:v for k,v in row.items() if k not in ('dna_candidates','unplaced')},ensure_ascii=False),flush=True)
    save(folder/'placement-and-dna-alias-summary.json',summary)

if __name__=='__main__':
    main()

