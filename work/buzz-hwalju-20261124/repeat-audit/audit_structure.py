from pathlib import Path
import json
from collections import Counter

base = Path(r'E:\동영상_편집\AI_커버\버즈(Buzz) - 활주 (Opening) 나루토 힝구')
d = json.loads(next(base.glob('*.svp')).read_bytes().rstrip(b'\0').decode('utf-8-sig'))
notes = d['library'][0]['notes']
scale = 1 / (705600000 * 2)
print('notes', len(notes), 'lyrics', Counter(n.get('lyrics', '') for n in notes))
print('PHRASES gap .35s')
a = 0
for i in range(1, len(notes) + 1):
    if i == len(notes) or (notes[i]['onset'] - notes[i-1]['onset'] - notes[i-1]['duration']) * scale > .35:
        seg = notes[a:i]
        print(a, i-1, round(seg[0]['onset']*scale,3), round((seg[-1]['onset']+seg[-1]['duration'])*scale,3),
              ' '.join(n.get('lyrics','') for n in seg), ','.join(str(n['pitch']) for n in seg))
        a = i
print('ALL NOTES')
for i,n in enumerate(notes):
    print(i,round(n['onset']*scale,3),round(n['duration']*scale,3),n['pitch'],n.get('lyrics',''))

boundaries = [0,12,19,30,35,48,59,74,82,96,104,119,123,134,141,154,159,171,178,190,195,209,217,231,239,250,260,273,280,292,299,310,315,327,335,348,354,360,373,380,391,397,408,415,426,432,445,454,465,471,477]
out = Path(__file__).resolve().parent
observations = json.loads(next(out.parent.glob('asr/**/asr-observations.json')).read_text(encoding='utf-8'))
phrases = []
for a,b in zip(boundaries,boundaries[1:]):
    start = notes[a]['onset']*scale
    end = (notes[b-1]['onset']+notes[b-1]['duration'])*scale
    phrases.append({'start_note_index':a,'end_note_index':b-1,'note_count':b-a,
                    'start_s':round(start,6),'end_s':round(end,6),
                    'pitches':[n['pitch'] for n in notes[a:b]],
                    'raw_asr_in_score_window': ''.join(r['text'] for r in observations['items'] if start-.17 <= (r['start_time']+r['end_time'])/2 < end+.17),
                    'status':'SCORE_BOUNDARY_OBSERVATION; raw ASR is unverified and crosses phrase boundaries'})
with (out/'note-phrase-boundaries.json').open('x',encoding='utf-8') as stream:
    json.dump({'index_base':0,'source_note_count':len(notes),'phrases':phrases},stream,ensure_ascii=False,indent=2)
