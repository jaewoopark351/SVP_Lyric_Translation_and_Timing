"""Check whether Uroman's raw-source edges exactly recover MMS normalization."""

import json
from pathlib import Path
import re
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from uroman import Uroman, RomFormat
from svp_alignment.alignment.general_lyrics import read_words, source_syllable_parts

romanizer = Uroman()
source_path = Path(r'e:\동영상_편집\AI_커버\BTS(방탄소년단) - DNA ver 힝구\BTS (방탄소년단) DNA 가사.txt')
records = []
sources = [word['source'] for word in read_words(source_path)] + [unicodedata.normalize('NFD', '첫눈에'), '별-빛']
for source in sources:
    if not any('가' <= char <= '힣' for char in unicodedata.normalize('NFC', source)):
        continue
    whole = re.sub("[^a-z']", '', romanizer.romanize_string(unicodedata.normalize('NFKC', source), lcode='kor').lower()).strip("'")
    edges = romanizer.romanize_string(source, lcode='kor', rom_format=RomFormat.EDGES)
    units = [dict(source_start=edge.start, source_end=edge.end, text=source[edge.start:edge.end],
                  normalized=re.sub("[^a-z']", '', edge.txt.lower()).strip("'")) for edge in edges]
    records.append(dict(source=source, whole=whole, units=units,
                        exact=''.join(unit['normalized'] for unit in units) == whole))
out = ROOT / 'work' / 'korean-ctc-edge-prototype.json'
with out.open('x', encoding='utf-8') as stream:
    json.dump(records, stream, ensure_ascii=False, indent=2)
print('words', len(records), 'exact', sum(record['exact'] for record in records))
print('mismatches', [(record['source'], record['whole'], record['units']) for record in records if not record['exact']][:10])
print('examples', [(record['source'], record['units']) for record in records[:3] + records[-2:]])
