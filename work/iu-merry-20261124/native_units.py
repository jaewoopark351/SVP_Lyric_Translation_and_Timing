"""Check Hangul attacks against a second CTC alphabet in local lyric windows."""
from itertools import groupby
from pathlib import Path
import sys
import json
import torch
import torchaudio
from transformers import Wav2Vec2Config, Wav2Vec2FeatureExtractor, Wav2Vec2ForCTC
from local_lines import folder, root, read, save
from svp_alignment.audio.waveform import load_waveform

sys.path.insert(0, str(root / 'work/korean-jamo-pilot-20261120-hyyoka-38a1'))
from pilot import decompose

path = next((root / 'work/models/korean-jamo-ctc').glob('*/config.json')).parent
def config(name):
    return json.loads((path/name).read_text(encoding='utf-8'))

model = Wav2Vec2ForCTC(Wav2Vec2Config.from_dict(config('config.json')))
model.load_state_dict(torch.load(path/'pytorch_model.bin', map_location='cpu', weights_only=True))
model.eval().to('cuda:0',dtype=torch.float16)
extract = Wav2Vec2FeatureExtractor(**config('preprocessor_config.json'))
vocab = config('vocab.json')
audio, _ = load_waveform(read('input.json')[2][0])
units = read('local-units.json')
result=[]
for region in read('line-anchors.json'):
    section = [s for s in units if s['word'] in region['words']]
    for korean, selected in groupby(section,lambda s:'가'<=s['source_text'][0]<='힣'):
        if not korean:
            continue
        selected = list(selected)
        start = max(region['start'], selected[0]['onset']-.24)
        end = min(region['end'], selected[-1]['end']+.32)
        if region['line']==21:
            start=72.72
        if region['line']==57:
            end = region['end']
        first = round(start*16000)
        crop=extract(audio[first:round(end*16000)],sampling_rate=16000,return_tensors='pt')
        with torch.inference_mode():
            p=model(**{k:v.to('cuda:0',dtype=torch.float16 if v.is_floating_point() else v.dtype) for k,v in crop.items()}).logits.float().log_softmax(-1).cpu()
        ids=[]; spans=[]
        for i,s in enumerate(selected):
            if i and s['word']!=selected[i-1]['word']:
                ids.append(vocab['|'])
            begin=len(ids)
            ids.extend(vocab[j] for j in decompose(s['source_text']))
            spans.append((begin,len(ids)))
        path_ids, scores=torchaudio.functional.forced_align(p,torch.tensor([ids]),blank=vocab['[PAD]'])
        tokens=torchaudio.functional.merge_tokens(path_ids[0], scores[0].exp(),blank=vocab['[PAD]'])
        assert [t.token for t in tokens]==ids
        for s,(a,b) in zip(selected,spans):
            result.append(dict(word=s['word'],part=s['part'],text=s['source_text'],line=s['line'],
                              start=first/16000+.0125+.02*tokens[a].start,
                              vowel=first/16000+.0125+.02*tokens[a+1].start,
                              end=first/16000+.0125+.02*tokens[b-1].end,
                              score=sum(float(t.score) for t in tokens[a:b])/(b-a)))
save('native.json', result)
