"""Reviewed Korean label rules for one research experiment, with exact source spans.

Primary reference: hcx-labs/echora-app commit
9f701342776128fb0e528bef067f25ca464e0df0,
services/analysis/vendor/fa_kara/korean_pronunciation.py and main.py lines 56-74.
This independently written routine implements the documented v1 phonological
steps. The upstream v2/v3 label variants are deliberately not used. No downloaded
Python module is imported or executed.
"""
import re

ONSETS='ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ'
VOWELS='ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ'
CODAS=['','ㄱ','ㄲ','ㄳ','ㄴ','ㄵ','ㄶ','ㄷ','ㄹ','ㄺ','ㄻ','ㄼ','ㄽ','ㄾ','ㄿ','ㅀ','ㅁ','ㅂ','ㅄ','ㅅ','ㅆ','ㅇ','ㅈ','ㅊ','ㅋ','ㅌ','ㅍ','ㅎ']
L_ROMAN=dict(zip(ONSETS,['g','kk','n','d','tt','r','m','b','pp','s','ss','','j','jj','ch','k','t','p','h']))
V_ROMAN=dict(zip(VOWELS,['a','ae','ya','yae','eo','e','yeo','ye','o','wa','wae','oe','yo','u','wo','we','wi','yu','eu','ui','i']))
T_ROMAN={'':'','ㄱ':'k','ㄴ':'n','ㄷ':'t','ㄹ':'l','ㅁ':'m','ㅂ':'p','ㅇ':'ng'}
COMPLEX={'ㄳ':('ㄱ','ㅅ'),'ㄵ':('ㄴ','ㅈ'),'ㄶ':('ㄴ','ㅎ'),'ㄺ':('ㄹ','ㄱ'),
         'ㄻ':('ㄹ','ㅁ'),'ㄼ':('ㄹ','ㅂ'),'ㄽ':('ㄹ','ㅅ'),'ㄾ':('ㄹ','ㅌ'),
         'ㄿ':('ㄹ','ㅍ'),'ㅀ':('ㄹ','ㅎ'),'ㅄ':('ㅂ','ㅅ')}
NEUTRAL={'':''}
for group,result in [('ㄱㄲㅋㄳㄺ','ㄱ'),('ㄴㄵㄶ','ㄴ'),('ㄷㅅㅆㅈㅊㅌㅎ','ㄷ'),
                     ('ㄹㄼㄽㄾㅀ','ㄹ'),('ㅁㄻ','ㅁ'),('ㅂㅍㅄㄿ','ㅂ'),('ㅇ','ㅇ')]:
    NEUTRAL.update({char:result for char in group})
ASPIRATE=dict(zip('ㄱㄷㅂㅈ','ㅋㅌㅍㅊ'))
TENSE=dict(zip('ㄱㄷㅂㅅㅈ','ㄲㄸㅃㅆㅉ'))
NASAL=dict(zip('ㄱㄷㅂ','ㅇㄴㅁ'))

def romanize_run(text):
    syllables=[]
    for char in text:
        value=ord(char)-0xAC00
        assert 0<=value<11172
        syllables.append([ONSETS[value//588],VOWELS[value%588//28],CODAS[value%28]])
    for index in range(len(syllables)-1):
        current,following=syllables[index],syllables[index+1]
        coda,onset=current[2],following[0]
        if coda in ('ㅎ','ㄶ','ㅀ'):
            remainder={'ㅎ':'','ㄶ':'ㄴ','ㅀ':'ㄹ'}[coda]
            if onset in ('ㄱ','ㄷ','ㅈ'):
                following[0],current[2]=ASPIRATE[onset],remainder
            elif onset=='ㅅ':
                following[0],current[2]='ㅆ',remainder
            elif onset=='ㅇ':
                current[2]=remainder
            elif onset=='ㄴ':
                current[2]=remainder or 'ㄴ'
            coda,onset=current[2],following[0]
        if onset=='ㅎ' and coda:
            stays,moved=COMPLEX.get(coda,('',coda))
            base=NEUTRAL[moved] if moved!='ㅈ' else moved
            if base in ASPIRATE:
                aspirated=ASPIRATE[base]
                if aspirated=='ㅌ' and following[1]=='ㅣ':
                    aspirated='ㅊ'
                current[2],following[0]=stays,aspirated
                coda,onset=current[2],following[0]
        if onset=='ㅇ' and following[1]=='ㅣ' and coda in ('ㄷ','ㅌ','ㄾ'):
            current[2],following[0]=('ㄹ','ㅊ') if coda=='ㄾ' else ('','ㅈ' if coda=='ㄷ' else 'ㅊ')
            coda,onset=current[2],following[0]
        if onset=='ㅇ' and coda not in ('','ㅇ'):
            stays,moved=COMPLEX.get(coda,('',coda))
            if moved=='ㅅ' and stays in ('ㄱ','ㅂ'):
                moved='ㅆ'
            current[2],following[0]=stays,moved
            coda,onset=current[2],following[0]
        coda=NEUTRAL[coda]
        if coda in NASAL and onset in ('ㄴ','ㅁ'):
            coda=NASAL[coda]
        elif coda in ('ㅁ','ㅇ') and onset=='ㄹ':
            onset='ㄴ'
        elif coda in ('ㄱ','ㅂ') and onset=='ㄹ':
            coda,onset=NASAL[coda],'ㄴ'
        elif coda=='ㄴ' and onset=='ㄹ':
            coda='ㄹ'
        elif coda=='ㄹ' and onset=='ㄴ':
            onset='ㄹ'
        if coda in ('ㄱ','ㄷ','ㅂ') and onset in TENSE:
            onset=TENSE[onset]
        current[2],following[0]=coda,onset
    if syllables:
        syllables[-1][2]=NEUTRAL[syllables[-1][2]]
    result=[]
    for index,(onset,vowel,coda) in enumerate(syllables):
        initial='l' if onset=='ㄹ' and index and syllables[index-1][2]=='ㄹ' else L_ROMAN[onset]
        result.append(initial+V_ROMAN[vowel]+T_ROMAN[coda])
    return result

def source_units(words):
    result=[]
    for global_index,word in enumerate(words):
        source=word['source']
        chunks=[]
        for match in re.finditer(r'[가-힣]+|[A-Za-z]+',source):
            spelling=match.group()
            if '가'<=spelling[0]<='힣':
                labels=romanize_run(spelling)
                chunks.extend((match.start()+i,label) for i,label in enumerate(labels))
            else:
                chunks.append((match.start(),spelling.lower()))
        assert chunks, source
        cuts=[0]+[start for start,_ in chunks[1:]]+[len(source)]
        current=[]
        for index,(_,label) in enumerate(chunks):
            a,b=cuts[index],cuts[index+1]
            unit={'global_word_index':word.get('global_word_index',global_index),
                  'line':word['line'],'source_word':source,'source_start':a,'source_end':b,
                  'source_text':source[a:b],'label':label,
                  'basis':'ECHORA_KOREAN_V1_PHONOLOGICAL_LABEL' if '가'<=source[a:a+1]<='힣' else 'LATIN_SPELLING'}
            assert label and re.fullmatch('[a-z]+',label)
            current.append(unit)
        assert ''.join(unit['source_text'] for unit in current)==source
        result.extend(current)
    return result

def self_check():
    expected={'같이':['ga','chi'],'먹어요':['meo','geo','yo'],'국물':['gung','mul'],
              '학교':['hak','kkyo'],'신라':['sil','la'],'축하':['chu','ka'],
              '없어':['eop','sseo'],'첫눈에':['cheon','nu','ne']}
    for word,labels in expected.items():
        assert romanize_run(word)==labels,(word,romanize_run(word),labels)
    return expected

if __name__=='__main__':
    import json
    print(json.dumps(self_check(),ensure_ascii=False))

