"""Review attacks within bounded phrases, starting with the project's GUI draft."""
from collections import defaultdict
from functools import lru_cache
from statistics import median
from local_lines import read,save,folder
from svp_alignment.project import read_project

src=read('input.json')
notes=read_project(src[0][0]).target_notes()
draft=read_project(next((folder/'baseline').glob('*.svp'))).target_notes()
units=read('local-units.json')
native={(s['word'],s['part']):s for s in read('native.json')}
regions=read('line-anchors.json')
# These short English pickups or dense lyrics have a known note or nucleus
# that free whole-song alignment loses in sustained notes, layered vocals, or rests.
reviewed={
  8:[53,54,55,55,56,57,58],9:[59,60,61,61,62,62],
  15:[104,104,105,106,107,108,109,110,112,113],
  16:[116,117,118,119,120,121,122],17:[123,123,124,125,126,128,129,130],
  18:[131,132,133,134,136,137,138,139],
  20:[153,155,156,157,158,159,160,161],21:[162,162,164,165,166,167,168,169],
  22:[170,171,175,176,177,178],33:[289,289,292,293,294,295,296,297],
  36:[318,320,321,322,323,324,325,326],37:[327,328,331,332,333,334,335,336],
  38:[337,338,341,342,343,344,345,346],
  49:[467,468,469,470,472,473,474,475],50:[476,478,479,480,481,482,483,484,485],
  55:[523,524,525,526,527,527,528,529,530,531],
  56:[532,533,534,535,536,536,537,538],
  57:[539,540,541,542,543,543,544,544,545,546,548],
  65:[631,631,632],66:[633,634,635,635,636,637,637,638,639,640,641],
  67:[642,643,643,644,645,645,646,647,648,649,650],
}
reviewed.update({
  12:[78,79,80,81,82,83,84,85,85,85,86,87,88,89,90],
  51:[487,488,489,490,490,491,492],
  24:[192,193,194,195,196,198,199,201,203],
  25:[204,205,206,207,208,209,210,211,213],
  28:[237,238,239,240,241,242,243,244,246],
  40:[357,358,359,360,361,363,364,366,368],
  41:[369,370,371,372,373,374,375,376,378],
  47:[436,437,438,439,440,441,442,443,444,445,448,449],
  64:[615,616,617,618,619,620,621,622,623,624,626,628],
  66:[633,634,635,635,636,637,638,639,639,640,641],
})
independent={
    (15,7):50.28,(15,8):50.76,(15,9):51.24,
    (31,10):112.43,(31,11):112.93,(47,10):176.16,(47,11):176.65,
    (64,10):238.04,(64,11):238.53,
    (16,0):53.12,(17,0):56.64,(17,1):56.87,
    (21,2):73.0325,(21,3):73.2725,(21,4):73.4725,
    (18,0):60.36,(18,1):60.65,(20,0):68.08,(21,0):71.60,(21,1):71.87,
    (22,0):75.37,(22,1):75.65,(32,0):116.81,(33,0):120.34,(33,1):120.62,
    (34,0):124.09,(34,1):124.37,(36,0):131.82,(37,0):135.32,(37,1):135.60,
    (38,0):139.08,(38,1):139.37,(48,11):181.67,(48,12):181.83,(48,13):182.31,
    (50,2):186.65,(50,3):186.91,(50,4):187.39,(56,0):205.18,
    (57,9):209.88,(57,10):210.36
}
missing_pickups={(17,0),(21,0),(33,0)}
rap = {5:[23.77,24.21,27.19,27.37,27.67,27.97],
       6:[29.39,29.53,29.63,29.85,30.09],
       8:[34.85,35.03,35.15,35.25,35.41,35.51,35.67],
       9:[36.43,36.59,36.85,37.03,37.21,37.63],
       13:[45.58,46.06,46.64,46.80,47.06,47.58],
       14:[47.80,47.92,48.18,48.40,48.66,48.86],
       65:[239.85,240.11,240.25],
       66:[242.57,242.67,242.93,243.01,243.13,243.37,243.49,243.73,243.87,243.95,244.15],
       67:[247.41,249.25,249.55,249.63,249.79,249.99,250.11,252.77,253.01,253.17,253.41]}
for line,times in rap.items():
    independent.update({(line,i):t for i,t in enumerate(times)})
for s in units:
    n=native.get((s['word'],s['part']))
    s['native_start']=n['start'] if n else None
    s['native_vowel']=n['vowel'] if n else None
    # Consonants often precede an original pitch attack. Retain raw observation
    # times separately and use a robust middle of the start and vowel cues for placement.
    cues=[s['onset'],s['vowel']]
    if n:
        cues.extend([n['start'],n['vowel']])
    s['target']=median(cues)

def assign(section, first, stop):
    @lru_cache(None)
    def visit(i, used):
        if i==stop:
            return (0,[]) if used==len(section) else (float('inf'),[])
        note=notes[i]
        best=(float('inf'),[])
        for take in range(0 if used else 1, min(2,len(section)-used)+1):
            if take>1 and section[used]['word']!=section[used+1]['word']:
                continue
            penalty=(take-1)*3.2 if take else .07
            if not take and i>first and note['start_s']-notes[i-1]['end_s']>.40:
                penalty+=55
            if take and note['lyrics']=='-':
                penalty+=.13
            for j,s in enumerate(section[used:used+take]):
                onset=note['start_s']+j*(note['end_s']-note['start_s'])/take
                penalty+=((onset-s['target'])/.1)**2
                if draft[i]['lyrics']==s['source_text']:
                    penalty-=.06
            cost,remaining=visit(i+1,used+take)
            if penalty+cost<best[0]:
                best=penalty+cost,[i]*take+remaining
        return best
    cost,layout=visit(first,0)
    assert cost!=float('inf'),(first,stop)
    return layout

for region in regions:
    line,first,stop=region['line'],region['first'],region['stop']
    section=[s for s in units if s['word'] in region['words']]
    if first is None:
        for s,t in zip(section,[31.31,31.78,33.18,33.66]):
            s.update(note_index=None,target=t)
        continue
    if line==48:
        attacks=([451,452,453,454,456,457,458,459,460,461,462] if first==451 else [463,464,465])
    else:
        attacks=reviewed.get(line) or assign(section,first,stop)
    assert len(attacks)==len(section) and attacks==sorted(attacks) and attacks[0]==first and attacks[-1]<stop
    for s,i in zip(section,attacks):
        s['note_index']=i
    print(f"{line:2}",' '.join(f"{s['source_text']}:{s['note_index']}" for s in section))

for line in sorted({s['line'] for s in units}):
    group=[s for s in units if s['line']==line]
    for j,s in enumerate(group):
        if (line,j) in independent:
            s['target']=independent[line,j]
            s['override_basis']='구간별 독립 음향 대조'
        if (line,j) in missing_pickups:
            s['note_index']=None
            s['reason_code']='NO_NOTE'
        if line==7:
            s['reason_code']='NO_NOTE'
save('placements.json',units)
