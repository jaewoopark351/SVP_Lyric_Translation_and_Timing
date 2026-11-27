"""Decode the separately trained heads against explicit TXT bracket roles, CPU only."""
from pathlib import Path
import sys,json,collections
ROOT=Path(__file__).resolve().parents[2]
FOLDER=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(FOLDER))
from analyze_candidates import decode
from svp_alignment.alignment.source_lyrics import read_words
from svp_alignment.audio.model_fingerprint import digest_file

def main():
    import numpy as np
    info=json.loads((FOLDER/'input.json').read_text(encoding='utf-8'))
    text_path=Path(info['paths'][1])
    words=read_words(text_path)
    lines=text_path.read_text(encoding='utf-8-sig').splitlines()
    units=json.loads((FOLDER/'phonetic-source-units.json').read_text(encoding='utf-8'))
    vocab=json.loads((Path(info['model_path'])/'vocab.json').read_text())
    roles=[]
    for i,word in enumerate(words):
        line=lines[word['line']-1]
        start=word['column']-1
        assert line[start:start+len(word['source'])]==word['source'],word
        depth=0
        for char in line[:start]:
            if char=='(': depth+=1
            elif char==')': depth=max(0,depth-1)
        roles.append('background' if depth else 'lead')
    combined=[];summaries=[]
    for role,file in [('lead','echora-lead-logprobs.npy'),('background','echora-stream2-logprobs.npy')]:
        indices=[i for i,actual in enumerate(roles) if actual==role]
        lookup={global_index:local for local,global_index in enumerate(indices)}
        local_words=[dict(words[global_index],word_index=local) for local,global_index in enumerate(indices)]
        local_units=[dict(unit,global_word_index=lookup[unit['global_word_index']])
                     for unit in units if unit['global_word_index'] in lookup]
        mapped=decode(np.load(FOLDER/file),vocab,local_units,29,info['audio']['duration'],local_words)
        for global_index,word in zip(indices,mapped):
            word.update(word_index=global_index,global_word_index=global_index,stream=role)
            for unit in word['observed_units']:
                unit['global_word_index']=global_index
        combined.extend(mapped)
        summary={'stream':role,'expected_words':len(indices),
            'median_word_ctc_p':float(np.median([w['p'] for w in mapped])),
            'words_p_below_005':sum(w['p']<.05 for w in mapped),
            'first_s':mapped[0]['start'],'last_s':mapped[-1]['end'],
            'last_word':{k:mapped[-1][k] for k in ('source','start','end','p')},
            'accuracy':'NOT_VERIFIED'}
        summaries.append(summary)
        target=FOLDER/('two_stream_'+role+'.json')
        with target.open('x',encoding='utf-8') as stream:
            json.dump({'words':mapped,'summary':summary},stream,ensure_ascii=False,indent=2)
        print(json.dumps(summary,ensure_ascii=False),flush=True)
    combined.sort(key=lambda w:w['word_index'])
    assert [w['source'] for w in combined]==[w['source'] for w in words]
    overlaps=[{'left_index':a['word_index'],'right_index':b['word_index'],'left_source':a['source'],'right_source':b['source'],
               'left_stream':a['stream'],'right_stream':b['stream'],'left_end':a['end'],'right_start':b['start']}
               for a,b in zip(combined,combined[1:]) if b['start']<a['end']]
    result={'words':combined,'summaries':summaries,'cross_source_order_overlaps':overlaps,
        'source_hashes_before':info['source_hashes'],'source_hashes_after':[digest_file(Path(p)) for p in info['paths']],
        'role_basis':'Actual TXT parentheses only; not singer recognition.',
        'stream_contract':'Separate CTC decodes on lead and trained stream2; no probability fusion.',
        'not_single_flow_compatible':'Cross-stream overlaps must not be silently serialized into one monophonic word timeline.',
        'accuracy':'NOT_VERIFIED','listening':'NOT_RUN'}
    assert result['source_hashes_before']==result['source_hashes_after']
    with (FOLDER/'two_stream_candidates.json').open('x',encoding='utf-8') as stream:
        json.dump(result,stream,ensure_ascii=False,indent=2)
    print('Source-order overlaps '+str(len(overlaps)),flush=True)

if __name__=='__main__':
    main()

