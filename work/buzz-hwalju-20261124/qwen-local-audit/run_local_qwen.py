"""Coordinate independent phrase crops through existing owned Qwen inference."""

from pathlib import Path
from collections import defaultdict
import json
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from filelock import FileLock
from svp_alignment.alignment.general_lyrics import parse_words
from svp_alignment.audio.model_catalog import QWEN_MODEL
from svp_alignment.audio.models import cached_model, MODEL_CACHE
from svp_alignment.audio.qwen_inference import align_qwen
from svp_alignment.audio.transcript import normalize_words, clean_qwen_token
from svp_alignment.audio.waveform import load_waveform, MODEL_RATE
from svp_alignment.project import read_project

out = Path(__file__).resolve().parent
base = out.parent
manifest = json.loads((base/'input-manifest.json').read_text(encoding='utf-8'))
phrases = json.loads((base/'phrases.json').read_text(encoding='utf-8'))['phrases']
mms = json.loads((base/'phrase-alignment.json').read_text(encoding='utf-8'))['phrases']
notes = read_project(manifest['paths'][0]).target_notes()
audio,metadata = load_waveform(manifest['paths'][2])
model = cached_model(QWEN_MODEL)
assert model is not None
results=[]

def progress(label, value):
    print(f'{value:.3f} {label}',flush=True)

with FileLock(str(MODEL_CACHE.parent/'.alignment.lock')):
    for number in (5,6,9,10):
        phrase = phrases[number]
        selected=notes[phrase['first']:phrase['stop']]
        first=max(0,round((selected[0]['start_s']-.2)*MODEL_RATE))
        stop=min(len(audio),round((selected[-1]['end_s']+.2)*MODEL_RATE))
        offset=first/MODEL_RATE
        duration=(stop-first)/MODEL_RATE
        words=normalize_words(parse_words(phrase['text']),QWEN_MODEL,'kor')
        raw_path=out/f'phrase-{number:02d}-raw.json'
        print('PHRASE',number,offset,duration,flush=True)
        aligned,device=align_qwen(audio[first:stop],words,model,'kor',duration,progress,raw_path)
        raw=json.loads(raw_path.read_text(encoding='utf-8'))
        lifted=[]
        for word in aligned:
            word=dict(word)
            for key in ('start','end'):
                if isinstance(word.get(key),(int,float)):
                    word[key]+=offset
            word['observed_units']=[dict(unit,start=unit['start']+offset,end=unit['end']+offset) for unit in word['observed_units']]
            lifted.append(word)
        raw_units=[dict(unit,start_time=unit['start_time']+offset,end_time=unit['end_time']+offset) for unit in raw['items']]
        expected=[r['source_text'] for r in mms[number]['syllables']]
        assert ''.join(clean_qwen_token(unit['text']) for unit in raw_units)==''.join(expected)
        comparisons=[]
        position=0
        by_note=defaultdict(list)
        for unit in raw_units:
            text=clean_qwen_token(unit['text'])
            reference=mms[number]['syllables'][position:position+len(text)]
            entry={'text':text,'qwen_start':unit['start_time'],'qwen_end':unit['end_time'],
                   'unit_valid':unit['start_time']<unit['end_time'],'mms_parts':reference}
            if len(text)==1:
                entry.update(mms_onset=reference[0]['onset'],mms_end=reference[0]['end'],
                             onset_delta_s=round(unit['start_time']-reference[0]['onset'],6),
                             end_delta_s=round(unit['end_time']-reference[0]['end'],6))
                center=(unit['start_time']+unit['end_time'])/2
                containing=[n for n in selected if n['start_s']<=center<n['end_s']]
                if containing:
                    n=containing[0]
                    idx=phrase['first']+selected.index(n)
                    entry['qwen_midpoint_original_note']=idx
                    by_note[idx].append({'text':text,'start':unit['start_time'],'end':unit['end_time']})
            comparisons.append(entry)
            position+=len(text)
        result={**phrase,'phrase_index':number,'crop_start':offset,'crop_stop':stop/MODEL_RATE,
                'device':device,'raw_path':str(raw_path),'aligned_words':lifted,'raw_absolute_units':raw_units,
                'comparisons':comparisons,'large_model_differences':[r for r in comparisons if abs(r.get('onset_delta_s',0))>.2 or abs(r.get('end_delta_s',0))>.2],
                'multiple_syllable_midpoints_in_original_note':[{'note_index':idx,'start':notes[idx]['start_s'],'end':notes[idx]['end_s'],'units':units} for idx,units in by_note.items() if len(units)>1]}
        with (out/f'phrase-{number:02d}-comparison.json').open('x',encoding='utf-8') as stream:
            json.dump(result,stream,ensure_ascii=False,allow_nan=False,indent=2)
        results.append(result)
        print('RESULT',number,[(r['text'],r.get('onset_delta_s'),r.get('end_delta_s')) for r in result['large_model_differences']],flush=True)

with (out/'local-qwen-comparison.json').open('x',encoding='utf-8') as stream:
    json.dump({'model':QWEN_MODEL,'audio':metadata,'phrases':results},stream,ensure_ascii=False,allow_nan=False,indent=2)
print('DONE',flush=True)
