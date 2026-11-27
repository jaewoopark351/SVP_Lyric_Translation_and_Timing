"""Prototype narrow recovery of one unowned, onset-containing phrase head."""

from copy import deepcopy
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import run as previous_pilot

ROOT = previous_pilot.ROOT
FOLDER = Path(__file__).resolve().parent
matching = previous_pilot.matching
ORIGINAL_WORD_HEADS = matching._word_heads
OBSERVED_BASES = {'MODEL_CHARACTER_OBSERVATION', 'MODEL_SYLLABLE_OBSERVATION'}


def extending_heads(events):
    def heads(by_word, syllables, notes):
        selected = ORIGINAL_WORD_HEADS(by_word, syllables, notes)
        groups, _ = matching._word_groups(by_word, syllables, notes, selected)
        for word in sorted(selected):
            lead = selected[word]
            previous = lead - 1
            if previous <= 0 or word not in groups:
                continue
            item = syllables[by_word[word][0]]
            if (item.get('column') != 1 or item.get('alignment_unit') == 'word'
                    or item.get('boundary_basis') not in OBSERVED_BASES):
                continue
            owned = {index for group in groups.values() for index in group}
            if previous in owned or previous in selected.values():
                continue
            earlier, current = notes[previous], notes[lead]
            onset = item['word_start']
            if (onset is None or not math.isfinite(onset)
                    or not earlier['start_s'] <= onset < earlier['end_s']
                    or not matching._score_rest(notes, previous)
                    or matching._note_context(earlier) != matching._note_context(current)
                    or earlier['end_s'] > current['start_s'] + 1e-9):
                continue
            candidate = dict(selected, **{})
            candidate[word] = previous
            changed_groups, _ = matching._word_groups(by_word, syllables, notes, candidate)
            if (changed_groups[word] != [previous] + groups[word]
                    or any(changed_groups[other] != group for other, group in groups.items()
                           if other != word)):
                continue
            old_layout, old_cost = matching._syllable_layout(by_word[word], groups[word], syllables, notes)
            layout, cost = matching._syllable_layout(by_word[word], changed_groups[word], syllables, notes)
            if not old_layout or not layout or not math.isfinite(cost):
                continue
            events.append(dict(word_index=word, source=item.get('source'), line=item.get('line'),
                               previous_head=lead, recovered_head=previous,
                               observation_start=onset,
                               recovered_interval=[earlier['start_s'], earlier['end_s']],
                               old_group=groups[word], new_group=changed_groups[word],
                               old_layout=old_layout, new_layout=layout,
                               old_layout_cost=old_cost, new_layout_cost=cost,
                               unrelated_groups_unchanged=True))
            selected, groups = candidate, changed_groups
        return selected
    return heads


def execute_tests(modules, name):
    loader = unittest.TestLoader()
    suite = unittest.TestSuite(loader.loadTestsFromName(module) for module in modules)
    events = []
    path = FOLDER / (name + '.log')
    with path.open('x', encoding='utf-8') as log:
        with patch.object(matching, '_word_heads', extending_heads(events)):
            result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    return dict(tests=result.testsRun, successful=result.wasSuccessful(),
                failures=[dict(test=str(test), detail=detail) for test, detail in result.failures],
                errors=[dict(test=str(test), detail=detail) for test, detail in result.errors],
                skipped=[dict(test=str(test), reason=reason) for test, reason in result.skipped],
                extension_events=events, log=str(path.relative_to(ROOT)))


def main():
    output = FOLDER / 'phrase_extension_results.json'
    if output.exists():
        raise FileExistsError(output)
    pilot_path = FOLDER.parent / 'bounded-realignment-pilot/result.json'
    pilot = json.loads(pilot_path.read_text(encoding='utf-8'))
    job = Path(pilot['original_job'])
    manifest_path = job / 'manifest.json'
    raw_path = job / 'audio/result.json'
    context_path = job / 'draft/review-context.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    paths = [Path(value) for value in manifest['input_summary']['paths']]
    context = json.loads(context_path.read_text(encoding='utf-8'))
    observed = json.loads(raw_path.read_text(encoding='utf-8'))['words']
    words = context['alignment']['words']
    notes = previous_pilot.read_project(paths[0]).target_notes()
    line = next(item for item in pilot['repairs'] if item['line'] == 35)
    for index, local in zip(line['source_indices'], line['measured_words']):
        observed[index] = dict(deepcopy(local), word_index=index)
    read_paths = [pilot_path, manifest_path, raw_path, context_path, *paths,
                  ROOT / 'svp_alignment/alignment/general_matching.py']
    read_paths += [ROOT / (name.replace('.', '/') + '.py')
                   for name in previous_pilot.MODULES + previous_pilot.EXTRA_MODULES]
    hashes = {str(path): previous_pilot.digest(path) for path in read_paths}
    original_observed, original_notes = deepcopy(observed), deepcopy(notes)
    baseline = matching.match_words_to_notes(words, observed, notes)
    events = []
    with patch.object(matching, '_word_heads', extending_heads(events)):
        recovered = matching.match_words_to_notes(words, observed, notes)
    restored_notes = [dict(note, lyrics=recovered['lyric_fields'].get(index, note['lyrics']))
                      for index, note in enumerate(notes)]
    verified = previous_pilot.verify_placement(words, recovered, restored_notes)
    changes = [dict(note_index=index, before=baseline['lyric_fields'].get(index, note['lyrics']),
                    after=recovered['lyric_fields'].get(index, note['lyrics']))
               for index, note in enumerate(notes)
               if baseline['lyric_fields'].get(index, note['lyrics'])
               != recovered['lyric_fields'].get(index, note['lyrics'])]
    core = execute_tests(previous_pilot.MODULES, 'phrase-extension-core')
    extra = execute_tests(previous_pilot.EXTRA_MODULES, 'phrase-extension-extra')
    report = dict(cwd=str(ROOT), production_changes=[], model_inference='NOT_RUN',
                  source='Original full MMS plus local line 35 observations',
                  baseline=dict(head139=baseline['word_spans'].get(139),
                                unplaced_words=len(baseline['unplaced']),
                                assigned_notes=len(baseline['lyric_fields'])),
                  recovered=dict(head139=recovered['word_spans'].get(139),
                                 unplaced_words=len(recovered['unplaced']),
                                 assigned_notes=len(recovered['lyric_fields']),
                                 consistency=previous_pilot.assessment(recovered, notes)),
                  recovery_events=events, changed_lyrics=changes,
                  unrelated_word_groups_unchanged=all(
                      baseline['word_spans'].get(word) == recovered['word_spans'].get(word)
                      for word in range(len(words)) if word not in {event['word_index'] for event in events}),
                  verification=verified, core_tests=core, extra_tests=extra,
                  observed_inputs_unchanged=(observed == original_observed),
                  notes_unchanged=(notes == original_notes),
                  source_files_unchanged=(hashes == {str(path): previous_pilot.digest(path) for path in read_paths}),
                  input_hashes=hashes)
    with output.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(report, stream, ensure_ascii=False, allow_nan=False, indent=2)
    print('BASELINE', report['baseline'], flush=True)
    print('RECOVERED', report['recovered']['head139'], report['recovered']['unplaced_words'],
          report['recovered']['assigned_notes'], report['recovered']['consistency']['status'], flush=True)
    print('EVENTS', ascii([(event['word_index'], event['source'], event['recovered_head']) for event in events]), flush=True)
    print('CHANGES', ascii(changes), flush=True)
    print('CORE', core['tests'], core['successful'], len(core['failures']), len(core['errors']), flush=True)
    print('EXTRA', extra['tests'], extra['successful'], len(extra['failures']), len(extra['errors']), flush=True)
    print('UNCHANGED', report['unrelated_word_groups_unchanged'], report['source_files_unchanged'],
          report['observed_inputs_unchanged'], report['notes_unchanged'], flush=True)
    print('RESULT', output, flush=True)


if __name__ == '__main__':
    main()
