"""Read-only feasibility of exact per-source Korean MMS normalization units."""

import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from uroman import Uroman
from svp_alignment.alignment.general_lyrics import read_words, source_syllable_parts


SOURCE = Path(r'e:\동영상_편집\AI_커버\BTS(방탄소년단) - DNA ver 힝구\BTS (방탄소년단) DNA 가사.txt')
OUTPUT = ROOT / 'work' / 'korean-ctc-normalization-prototype.json'
ROMANIZER = Uroman()
QUOTES = str.maketrans({'’': "'", '‘': "'", 'ʼ': "'", '＇': "'"})


def normalized(source, language):
    text = unicodedata.normalize('NFKC', source).translate(QUOTES)
    text = ROMANIZER.romanize_string(text, **({'lcode': language} if language else {}))
    return re.sub("[^a-z']", '', text.lower()).strip("'")


def inspect_word(word, language):
    source = word['source']
    _, cuts, basis = source_syllable_parts(source)
    units = [dict(source_start=first, source_end=stop, source_text=source[first:stop],
                  normalized=normalized(source[first:stop], language))
             for first, stop in zip(cuts, cuts[1:])]
    whole = normalized(source, language)
    joined = ''.join(unit['normalized'] for unit in units)
    return dict(**word, whole=whole, joined=joined, basis=basis, units=units,
                exact=bool(whole) and joined == whole and all(unit['normalized'] for unit in units))


words = read_words(SOURCE)
samples = ['첫눈에', '알아보게', '불러왔던', '것처럼', 'DNA가', '혈관', '만남은', '수학의',
           '율법', '꿈의', '찾아', '헤매던', '너라는', '정해진', '숙명', '믿어',
           '같이', '국물', '신라', '좋아', '읽어', '알려줘', '밟는', '꽃잎', '먹는',
           unicodedata.normalize('NFD', '안녕')]
payload = {}
for language in ('kor', None):
    records = [inspect_word(word, language) for word in words]
    korean = [record for record in records if record['basis'].startswith('HANGUL_')]
    exact = [record for record in korean if record['exact']]
    payload[language or 'auto'] = dict(
        source_words=len(words), hangul_words=len(korean),
        hangul_exact_words=len(exact), hangul_parts=sum(len(record['units']) for record in korean),
        hangul_exact_parts=sum(len(record['units']) for record in exact),
        mismatches=[record for record in korean if not record['exact']],
        samples=[inspect_word(dict(source=source), language) for source in samples])
with OUTPUT.open('x', encoding='utf-8') as stream:
    json.dump(payload, stream, ensure_ascii=False, indent=2)
for language, data in payload.items():
    print(language, {key: value for key, value in data.items() if key not in ('mismatches', 'samples')})
    print('mismatch examples', [(item['source'], item['whole'], item['joined']) for item in data['mismatches'][:12]])
    print('samples', [(item['source'], item['whole'], item['joined'], item['exact']) for item in data['samples']])
