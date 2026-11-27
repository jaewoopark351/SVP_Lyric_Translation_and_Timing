import json
import re
from pathlib import Path
from uroman import Uroman
from svp_alignment.alignment.source_lyrics import read_words
from svp_alignment.audio.transcript import normalize_words
from svp_alignment.audio.model_catalog import MULTILINGUAL_MODEL

p = Path('work/korean-validation-dna-mms-20261119')
summary = json.loads((p / 'input-summary.json').read_text(encoding='utf-8'))
words = read_words(summary['paths'][1])
normalized = normalize_words(words, MULTILINGUAL_MODEL, 'kor')
romanizer = Uroman()
examples = []
exact = hangul = 0
for word in normalized:
    if not any(0xac00 <= ord(char) <= 0xd7a3 for char in word['source']):
        continue
    hangul += 1
    parts = [re.sub("[^a-z']", '', romanizer.romanize_string(char, lcode='kor').lower()).strip("'")
             for char in word['source']]
    supported = ''.join(parts) == word['normalized']
    exact += supported
    if len(examples) < 6 or not supported:
        examples.append({'source': word['source'], 'normalized': word['normalized'],
                         'parts': parts, 'exact': supported})
result = {'hangul_tokens': hangul, 'exact_per_character_romanization': exact, 'examples': examples}
(p / 'romanization-mapping.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(result, ensure_ascii=False, indent=2))
