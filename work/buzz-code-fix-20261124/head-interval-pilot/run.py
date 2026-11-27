"""Read-only score interval head-cost experiment using in-process monkeypatches."""

from copy import deepcopy
from hashlib import sha256
import importlib
import json
import math
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
FOLDER = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from svp_alignment.alignment import general_matching as matching
from svp_alignment.project import read_project
from svp_alignment.verification.general_lyrics import verify_placement
from svp_alignment.verification.observation_consistency import assessment


MODULES = (
    'tests.test_general_alignment', 'tests.test_joint_word_placement',
    'tests.test_korean_lyrics', 'tests.test_observed_syllable_placement',
    'tests.test_multitrack_alignment',
)
EXTRA_MODULES = (
    'tests.test_placement_regression', 'tests.test_repeated_lyrics',
    'tests.test_initialism_lyrics', 'tests.test_multitrack_repeat_compatibility',
    'tests.test_multitrack_dna_compatibility',
)
ORIGINAL_HEAD_COST = matching._head_cost


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def interval_cost(coefficient):
    def cost(item, note):
        original = ORIGINAL_HEAD_COST(item, note)
        if not math.isfinite(original):
            return original
        start = item['word_start']
        outside = max(0., float(note['start_s']) - start,
                      start - float(note['end_s']))
        return original + coefficient * outside / .18
    return cost


def run_tests(coefficient, modules, prefix):
    loader = unittest.TestLoader()
    suite = unittest.TestSuite(loader.loadTestsFromName(name) for name in modules)
    path = FOLDER / f'{prefix}-coefficient-{coefficient:g}.log'
    with path.open('x', encoding='utf-8') as log:
        with patch.object(matching, '_head_cost', interval_cost(coefficient)):
            result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    return dict(coefficient=coefficient, tests=result.testsRun,
                failures=[dict(test=str(test), detail=detail) for test, detail in result.failures],
                errors=[dict(test=str(test), detail=detail) for test, detail in result.errors],
                skipped=[dict(test=str(test), reason=reason) for test, reason in result.skipped],
                successful=result.wasSuccessful(), log=str(path.relative_to(ROOT)))


def summarize(coefficient, words, observed, notes):
    started = time.monotonic()
    with patch.object(matching, '_head_cost', interval_cost(coefficient)):
        alignment = matching.match_words_to_notes(words, observed, notes)
    after = [dict(note, lyrics=alignment['lyric_fields'].get(index, note['lyrics']))
             for index, note in enumerate(notes)]
    verified = verify_placement(words, alignment, after)
    return dict(coefficient=coefficient, elapsed_seconds=time.monotonic() - started,
                head_139=alignment['word_spans'].get(139, [None])[0],
                span_139=alignment['word_spans'].get(139, []),
                unplaced_words=len(alignment['unplaced']),
                assigned_notes=len(alignment['lyric_fields']),
                consistency=assessment(alignment, notes), verification=verified,
                notes_350_361=[dict(index=index, number=index + 1,
                                   start_s=note['start_s'], end_s=note['end_s'],
                                   text=alignment['lyric_fields'].get(index, note['lyrics']),
                                   action=alignment['note_actions'][index]['action'],
                                   source_word=alignment['note_actions'][index].get('word_index'))
                              for index, note in enumerate(notes) if 350 <= index <= 361])


def main():
    output = FOLDER / 'results.json'
    if output.exists():
        raise FileExistsError(output)
    pilot_path = FOLDER.parent / 'bounded-realignment-pilot' / 'result.json'
    pilot = json.loads(pilot_path.read_text(encoding='utf-8'))
    job_folder = Path(pilot['original_job'])
    manifest_path = job_folder / 'manifest.json'
    raw_path = job_folder / 'audio' / 'result.json'
    context_path = job_folder / 'draft' / 'review-context.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    context = json.loads(context_path.read_text(encoding='utf-8'))
    raw = json.loads(raw_path.read_text(encoding='utf-8'))
    paths = [Path(value) for value in manifest['input_summary']['paths']]
    source_files = [pilot_path, manifest_path, raw_path, context_path, *paths,
                    ROOT / 'svp_alignment/alignment/general_matching.py']
    source_files += [ROOT / (name.replace('.', '/') + '.py')
                     for name in MODULES + EXTRA_MODULES]
    hashes_before = {str(path): digest(path) for path in source_files}
    assert [digest(path) for path in paths] == manifest['input_summary']['input_hashes']
    words = context['alignment']['words']
    notes = read_project(paths[0]).target_notes()
    observed = deepcopy(raw['words'])
    line35 = next(item for item in pilot['repairs'] if item['line'] == 35)
    for index, local in zip(line35['source_indices'], line35['measured_words']):
        assert local['source'] == words[index]['source']
        observed[index] = dict(deepcopy(local), word_index=index)
    observations_before = deepcopy(observed)
    notes_before = deepcopy(notes)
    results = []
    for coefficient in (0., 1., 2., 2.5, 2.75, 3., 3.5, 4.):
        item = summarize(coefficient, words, observed, notes)
        results.append(item)
        print('CANDIDATE', coefficient, 'head', item['head_139'],
              'unplaced', item['unplaced_words'], 'assigned', item['assigned_notes'],
              'consistency', item['consistency']['status'], flush=True)
    core_tests = [run_tests(coefficient, MODULES, 'matching-tests')
                  for coefficient in (0., 4.)]
    extra_tests = [run_tests(coefficient, EXTRA_MODULES, 'extra-tests')
                   for coefficient in (0., 4.)]
    # Locate the actual global-matching threshold to hundredth precision.
    low, high = 0., 4.
    if results[-1]['head_139'] == 354:
        for _ in range(9):
            middle = (low + high) / 2
            item = summarize(middle, words, observed, notes)
            if item['head_139'] == 354:
                high = middle
            else:
                low = middle
        threshold = dict(last_nonselecting=low, first_selecting=high)
    else:
        threshold = None
    hashes_after = {str(path): digest(path) for path in source_files}
    report = dict(cwd=str(ROOT), source='Original full MMS observations plus line 35 local observations only',
                  new_model_inference='NOT_RUN', modified_production_files=[],
                  original_head_cost='distance/.18 + word-window-gap/.18',
                  proposed_addition='coefficient * max(0,note.start-word_start,word_start-note.end)/.18',
                  word_139=words[139], local_observation_139=observed[139],
                  coefficient_results=results, core_tests=core_tests, extra_tests=extra_tests,
                  actual_coefficient_threshold=threshold,
                  observed_inputs_unchanged=(observed == observations_before),
                  note_inputs_unchanged=(notes == notes_before),
                  source_files_unchanged=(hashes_before == hashes_after),
                  hashes_before=hashes_before, hashes_after=hashes_after)
    with output.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(report, stream, ensure_ascii=False, allow_nan=False, indent=2)
    print('THRESHOLD', threshold, flush=True)
    print('CORE', [(item['coefficient'], item['tests'], item['successful']) for item in core_tests], flush=True)
    print('EXTRA', [(item['coefficient'], item['tests'], item['successful']) for item in extra_tests], flush=True)
    print('UNCHANGED', report['source_files_unchanged'], report['observed_inputs_unchanged'], report['note_inputs_unchanged'], flush=True)
    print('RESULT', output, flush=True)


if __name__ == '__main__':
    main()
