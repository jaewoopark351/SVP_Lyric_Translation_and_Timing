"""Exercise the same manager callbacks as the GUI using three local lyric edits."""
from pathlib import Path
import csv
import json
import sys
import hashlib

folder=Path(__file__).resolve().parent
root=folder.parents[1]
sys.path.insert(0,str(root))
from svp_alignment.jobs.manager import JobManager
from svp_alignment.project import read_project
from svp_alignment.verification.lyrics_only import verify_lyrics_only

origin=Path('E:/동영상_편집/AI_커버/Train - Shake Up Christmas ver 힝구')
svp=origin/'Train - Shake Up Christmas 여자 커버.svp'
txt=origin/'Train - Shake Up Christmas 가사.txt'
wav=origin/'1_Train - Shake Up Christmas_(Vocals).wav'
gethash=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
hashes=[gethash(p) for p in (svp,txt,wav)]
text=txt.read_bytes()
for before,after in [('Get my grandma','Give my grandma'),('Tis the season of smile','Tis the season to smile'),('Let me meet a girl','And let me meet a girl')]:
    assert text.count(before.encode())==1
    text=text.replace(before.encode(),after.encode())
new=folder/'reviewed-three-edits.txt'
with new.open('xb') as f:f.write(text)
manager=JobManager(root=folder)
session=manager.inspect(svp,new,wav,language='auto',model_choice='auto',selection={'mode':'sequence','track_indices':[0,2],'ranges':{}})
assert session['status']=='READY',session.get('error')
job=session['job_id']
print('job',job,flush=True)
review=manager.run(job,progress=lambda message,fraction:print(round(fraction,3),message,flush=True))
assert review['status']=='REVIEW_READY',review.get('error')
result=manager.export(job)
assert result['status']=='COMPLETED',result.get('error')
dest=folder/'outputs'/job
reloaded=read_project(next(dest.glob('*.svp')),uploaded=True)
assert verify_lyrics_only(read_project(svp,uploaded=True),reloaded.data,track_indices=[0,2])
prior=root/'outputs/5a171508-de5f-4c12-8984-1e79f865d7a8'
latest=root/'outputs/12347272-f49a-41cf-a073-4a2fada4143e'
def rows(folder): return list(csv.DictReader(next(folder.glob('*Note comparison.csv')).open(encoding='utf-8-sig')))
old,corrected,released=rows(prior),rows(dest),rows(latest)
assert len(old)==len(corrected)==len(released)==629
for a,b in zip(old,corrected):
    assert a['note_id']==b['note_id'] and a['new_onset_blick']==b['new_onset_blick'] and a['new_duration_blick']==b['new_duration_blick']
diff=[dict(note=a['note'],time=a['new_start_s'],before=a['new_lyrics'],after=b['new_lyrics']) for a,b in zip(old,corrected) if a['new_lyrics']!=b['new_lyrics']]
rpt=dict(sha256=[gethash(p) for p in (svp,txt,wav)],input_preserved=hashes==[gethash(p) for p in (svp,txt,wav)],job=job,designated_files=result['files'],diff_vs_5a171508=diff,other_changes_vs_12347272=sum(a['new_lyrics']!=b['new_lyrics'] for a,b in zip(corrected,released)),local_diff_vs_12347272=[(a['note'],a['new_lyrics'],b['new_lyrics']) for a,b in zip(corrected,released) if 94.<=float(a['new_start_s'])<111. and a['new_lyrics']!=b['new_lyrics']], repeats=result['summary']['provenance'].get('stanza_repeats'),word_count=result['summary']['source_word_count'],assigned=len(result['lyric_rows']),unplaced=result['summary']['unplaced_words'],unknown=result['summary']['unresolved_notes'],verified_lyrics_only=True)
with (folder/'result.json').open('x',encoding='utf-8') as f:json.dump(rpt,f,ensure_ascii=False,indent=2)
print('difference',diff,'count',rpt['assigned'],'unplaced',rpt['unplaced'],'unresolved notes',rpt['unknown'],flush=True)

