from pathlib import Path
import json
import collections
import traceback
import sys

from svp_alignment.audio.alignment import align_words
from svp_alignment.audio.models import get_model_status
from svp_alignment.audio.model_catalog import HEAVY_MODEL, MULTILINGUAL_MODEL, resolve_model
from svp_alignment.alignment.source_lyrics import read_words
from svp_alignment.alignment.general_lyrics import source_syllable_parts
from svp_alignment.jobs.song_inputs import inspect_song

root = Path.cwd().resolve()
kind = sys.argv[1]
assert kind in ('revised', 'heavy', 'mms')
workspace = (root / 'work' / f'korean-validation-dna-{kind}-20261119').resolve()
assert workspace.is_relative_to(root / 'work') and not workspace.exists()
workspace.mkdir()
folder = Path(r'E:\동영상_편집\AI_커버\BTS(방탄소년단) - DNA ver 힝구')
paths = [folder / 'BTS (방탄소년단) DNA 여자 커버.svp',
         folder / 'BTS (방탄소년단) DNA 가사.txt',
         folder / '1_BTS (방탄소년단) DNA_(Vocals).wav']
words = read_words(paths[1])
choice = MULTILINGUAL_MODEL if kind == 'mms' else 'auto'
language = 'kor' if kind == 'mms' else 'auto'
model_id = resolve_model(words, language, choice)
if kind == 'heavy':
    assert model_id == HEAVY_MODEL, 'Heavy comparison verifies the exact auto default'
status = get_model_status(model_id)
assert status['cached'] or kind == 'mms', 'Only MMS download is specifically authorized'
summary = inspect_song(*paths, language=language, model_choice=choice)
summary['syllabification'] = dict(collections.Counter(
    source_syllable_parts(word['source'])[2] for word in words))
summary['syllable_count'] = sum(len(source_syllable_parts(word['source'])[0])
                               for word in words)
summary['model_status'] = status
(workspace / 'input-summary.json').write_text(
    json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({'workspace': str(workspace), 'notes': summary['note_count'],
                  'words': len(words), 'duration': summary['duration'],
                  'syllabification': summary['syllabification'], 'model': model_id},
                 ensure_ascii=False), flush=True)
try:
    aligned, provenance = align_words(
        paths[2], words, workspace, language=language, model_choice=choice,
        progress=lambda label, fraction: print(json.dumps(
            {'label': label, 'fraction': fraction}, ensure_ascii=False), flush=True))
    timed = [word for word in aligned if word.get('start') is not None
             and word.get('end') is not None and word.get('status') != 'UNKNOWN']
    result = {'timed_count': len(timed), 'unknown_count': len(aligned) - len(timed),
              'word_count': len(aligned),
              'timed_range': [min(word['start'] for word in timed),
                              max(word['end'] for word in timed)] if timed else None,
              'unknown_words': [{key: word.get(key) for key in ('word_index', 'source', 'reason')}
                                for word in aligned if word not in timed],
              'provenance': provenance}
    (workspace / 'summary.json').write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({key: value for key, value in result.items()
                      if key not in ('provenance', 'unknown_words')},
                     ensure_ascii=False), flush=True)
except BaseException as error:
    (workspace / 'error.json').write_text(json.dumps(
        {'error': str(error), 'traceback': traceback.format_exc()},
        ensure_ascii=False, indent=2), encoding='utf-8')
    raise
