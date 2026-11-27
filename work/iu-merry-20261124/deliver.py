"""Export the reviewed changes to the existing GUI draft and verify them against the three original inputs."""
from collections import defaultdict,Counter
from itertools import groupby
from pathlib import Path
import csv
import json
import statistics
from local_lines import read,root,folder
from svp_alignment.alignment.lyric_symbols import render_word_group
from svp_alignment.alignment.source_lyrics import read_words
from svp_alignment.project import read_project
from svp_alignment.verification.lyrics_only import verify_lyrics_only
from svp_alignment.verification.preservation import file_hash

inputs=read('input.json')
original=read_project(inputs[0][0])
baseline=read_project(next((folder/'baseline').glob('*.svp')))
notes=original.target_notes()
before=baseline.target_notes()
words=read_words(inputs[1][0])
units=read('placements.json')
verify_lyrics_only(original,baseline.data)
assert [file_hash(p) for p,_ in inputs]==[h for _,h in inputs]
assert len(notes)==651 and len(words)==320 and len(units)==590
out=(root/'outputs/iu-merry-20261124').resolve()
assert out.parent == (root/'outputs').resolve()
title=Path(inputs[0][0]).stem
path=out/(title+'_LYRICS_FILLED.svp')
note_parts=defaultdict(list)
members=defaultdict(list)
missing=[]
for word_idx, wg in groupby(enumerate(units), lambda row:row[1]['word']):
    grouped=list(wg)
    assert ''.join(s['source_text'] for _,s in grouped)==words[word_idx]['source']
    if all(s['note_index'] is None for _,s in grouped):
        missing.append(word_idx)
        continue
    attacks=defaultdict(list)
    for j,s in grouped:
        i=s['note_index']
        assert i is not None
        attacks[i].append(j)
        members[i].append(j)
    word_notes=list(range(min(attacks),max(attacks)+1))
    rendered=render_word_group(words,units,word_idx,word_notes,attacks)
    for i,js in attacks.items():
        note_parts[i].append((word_idx,rendered['lyric_fields'][i],js))
lyrics=[' '.join(piece for _,piece,_ in note_parts[i]) if i in note_parts else '-' for i in range(len(notes))]
changes={n['locator']:{'lyrics':text} for n,text in zip(before,lyrics) if n['lyrics']!=text}
updated=baseline.apply(changes)
verify_lyrics_only(original,updated)
assert lyrics[0]!='-' and 'la' not in lyrics
for i in range(1,len(notes)):
    if lyrics[i] in ('-','+'):
        assert notes[i]['start_s']-notes[i-1]['end_s']<.42,(i,lyrics[i])
assert len(missing)==7
out.mkdir(exist_ok=False)
baseline.write(path,updated)
restored=read_project(path)
assert verify_lyrics_only(original,restored.data)
after=restored.target_notes()
assert original.suffix==restored.suffix and len(after)==len(notes)
assert all(a['exists'] for a in restored.inspect()['linked_audio'])
assert [file_hash(p) for p,_ in inputs]==[h for _,h in inputs]
assert all(n['duration']>0 for n in after)
assert all(n['onset']+n['duration']<=later['onset'] for n,later in zip(after,after[1:]))

# Reconstruct source words from the saved lyric strings. Repeats keep their
# own word IDs, while English '+' can only refer to its recorded source word.
decoded=defaultdict(list)
for i,n in enumerate(after):
    actual=n['lyrics']
    if i not in note_parts:
        assert actual=='-'
        continue
    pieces=actual.split(' ')
    assert len(pieces)==len(note_parts[i])
    for text,(wid,expected,js) in zip(pieces,note_parts[i]):
        assert text==expected
        source=words[wid]['source']
        if source.isascii():
            if not decoded[wid]:
                assert text==source
                decoded[wid].append(text)
            else:
                assert text=='+' and after[i-1]['lyrics'] in (source,'-','+')
        else:
            assert text==''.join(units[j]['source_text'] for j in js)
            decoded[wid].append(text)
assert [(k,''.join(v)) for k,v in decoded.items()]==[(k,w['source']) for k,w in enumerate(words) if k not in missing]

def output_row(i,s=None,order=0,n_units=0):
    n=after[i] if i is not None else None
    source=words[s['word']] if s else None
    observed=s.get('target') if s else None
    start=(n['start_s']+order*(n['end_s']-n['start_s'])/n_units
           if n and s else None)
    delta=round(start-observed,4) if start is not None else None
    status=('UNKNOWN · 해당 시각에 음표 없음' if i is None else '지속음' if not s
            else 'UNKNOWN · 겹친 메아리' if 463<=i<=466
            else 'UNKNOWN · 한 음표 내부 발음' if n_units>1
            else 'UNKNOWN · 0.2초 초과' if abs(delta)>.20
            else '음향 대조')
    return {'TXT 행':source['line'] if s else '', 'TXT 단어(1부터)':s['word']+1 if s else '',
            'TXT 열':source['column'] if s else '', '원문 단어':source['source'] if s else '',
            '음절·철자 조각':s['source_text'] if s else '', '음표(1부터)':i+1 if n else '',
            '음표 ID':n['note_id'] if n else '', '원본 가사':notes[i]['lyrics'] if n else '',
            '기본 배치':before[i]['lyrics'] if n else '', '저장된 가사':n['lyrics'] if n else '',
            'MIDI 음높이':n['pitch'] if n else '', '음표 시작(초)':n['start_s'] if n else '',
            '음표 끝(초)':n['end_s'] if n else '', '음원 발음 시작 후보(초)':round(observed,4) if s else '',
            '악보 발음 시작 추정(초)':round(start,4) if start is not None else '',
            '차이(초, 악보-음원)':delta if delta is not None else '', '대조 결과':status}

rows=[]
for i in range(len(after)):
    ids=members.get(i,[])
    if ids:
        rows.extend(output_row(i,units[j],k,len(ids)) for k,j in enumerate(ids))
    else:
        rows.append(output_row(i))
rows.extend(output_row(None,s) for s in units if s['note_index'] is None)
rows.sort(key=lambda r:r['음표 시작(초)'] if r['음표(1부터)'] else r['음원 발음 시작 후보(초)'])
with (out/'가사·음표 대조.csv').open('x',encoding='utf-8-sig',newline='') as f:
    writer=csv.DictWriter(f,fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
deltas=[abs(row['차이(초, 악보-음원)']) for row in rows if row['차이(초, 악보-음원)']!='']
summary={'path':str(path),'sha256':file_hash(path),'baseline_corrections':len(changes),
         'words':len(words),'placed_words':len(decoded),'source_units':len(units),'placed_units':len(deltas),
         'multi_syllable_notes':sum(len(js)>1 for js in members.values()),
         'multi_word_notes':sum(len(group)>1 for group in note_parts.values()),
         'missing':[{'line':s['line'],'word':s['word']+1,'text':s['source'],'time':s['target']} for s in units if s['note_index'] is None],
         'median_abs_s':statistics.median(deltas),'above_200ms':[row for row in rows if row['차이(초, 악보-음원)']!='' and abs(row['차이(초, 악보-음원)'])>.2],
         'max_abs_s':max(deltas),'original_placeholders':Counter(n['lyrics'] for n in notes),
         'placeholder_remaining':sum(n['lyrics']=='la' for n in after),'note_count':len(after),
         'linked_audio':restored.inspect()['linked_audio'],'parse':'PASS','lyrics_only':'PASS','source_accounting':'PASS'}
(folder/'verification.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(summary,ensure_ascii=False,indent=2))
