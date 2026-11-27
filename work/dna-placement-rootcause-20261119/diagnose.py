"""Read-only production diagnostic; cached evidence and isolated cost ablations."""

from copy import deepcopy
import json
import inspect
import math
from pathlib import Path
from statistics import median
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from svp_alignment.alignment.general_lyrics import read_words, syllable_evidence
from svp_alignment.alignment import general_matching as matching
from svp_alignment.alignment.general_timing import time_notes
from svp_alignment.project import read_project
from svp_alignment.verification.general_lyrics import verify_placement


summary = json.loads((ROOT / 'work/korean-validation-dna-mms-20261119/final-input-summary.json')
                     .read_text(encoding='utf-8'))
cache = json.loads((ROOT / 'work/korean-validation-dna-mms-20261119/audio/result.json')
                   .read_text(encoding='utf-8'))
words = read_words(summary['paths'][1])
notes = read_project(summary['paths'][0], uploaded=True).target_notes()
before_notes, before_spans = deepcopy(notes), deepcopy(cache['words'])
evidence = syllable_evidence(words, cache['words'], notes)
by_word = [[index for index, item in enumerate(evidence) if item['word'] == word]
           for word in range(len(words))]


def metrics(alignment):
    rendered = [dict(note, lyrics=alignment['lyric_fields'].get(index, note['lyrics']))
                for index, note in enumerate(notes)]
    verified = verify_placement(words, alignment, rendered)
    lines = {}
    for index, ids in alignment['assignments'].items():
        for sid in ids:
            item = alignment['syllables'][sid]
            if item['onset'] is not None:
                lines.setdefault(item['line'], []).append(notes[index]['start_s'] - item['onset'])
    return dict(placed=len(alignment['word_spans']), unplaced=alignment['unplaced'],
                attack_notes=len(alignment['assignments']),
                compressed_notes=sum(len(ids) > 1 for ids in alignment['assignments'].values()),
                sustain_notes=len(alignment['continuations']), verification=verified,
                line_candidate_residuals=[dict(line=line, count=len(values),
                                               signed_median_ms=round(1000 * median(values), 3),
                                               maximum_absolute_ms=round(1000 * max(map(abs, values)), 3))
                                          for line, values in sorted(lines.items())])


baseline = matching.match_words_to_notes(words, cache['words'], notes)
original_layout = matching._syllable_layout
original_heads = matching._word_heads


head_namespace = dict(vars(matching))
head_source = inspect.getsource(original_heads).replace('cost - sustain_fee', 'cost')
exec(head_source, head_namespace)
try:
    matching._word_heads = head_namespace['_word_heads']
    with_fee = matching.match_words_to_notes(words, cache['words'], notes)
finally:
    matching._word_heads = original_heads

diagnostics = []
for word in sorted(baseline['unplaced']):
    ids = by_word[word]
    next_group = baseline['word_spans'].get(word + 1)
    stop = next_group[0] if next_group else len(notes)
    candidates = []
    for lead, note in enumerate(notes):
        head_cost = matching._head_cost(evidence[ids[0]], note)
        if not math.isfinite(head_cost) or lead >= stop:
            continue
        group, rejected = matching._word_group(word, lead, stop, by_word, evidence, notes,
                                               bool(next_group))
        layout, cost = original_layout(ids, group, evidence, notes)
        candidates.append(dict(note_number=lead + 1, head_cost=head_cost,
                               group_note_numbers=[index + 1 for index in group],
                               layout_cost=cost, sustain_fee=.12 * sum(not ids for ids in layout),
                               selected_owners=[baseline['note_actions'][index]['word_index'] for index in group],
                               observation_start=evidence[ids[0]]['word_start'],
                               head_start=note['start_s']))
    diagnostics.append(dict(word_index=word, source=words[word]['source'], line=words[word]['line'],
                            skip_cost=3 + 1.4 * (len(ids) - 1),
                            with_sustain_fee_head=with_fee['word_spans'].get(word), candidates=candidates,
                            nearby=[dict(word_index=i, source=words[i]['source'], line=words[i]['line'],
                                         observation={key: cache['words'][i].get(key)
                                                      for key in ('start', 'end', 'p', 'status')},
                                         owned_note_numbers=[n + 1 for n in baseline['word_spans'].get(i, [])])
                                    for i in range(max(0, word - 1), min(len(words), word + 2))]))

times, time_evidence, unknown = time_notes(notes, baseline, summary['duration'])
result = dict(purpose='Candidate-cost diagnostic, not acoustic accuracy assessment; no model inference or timing output writes.',
              current=metrics(baseline), with_sustain_fee_in_head_objective=metrics(with_fee),
              skip_diagnostics=diagnostics,
              legacy_time_notes_changed=sum(tuple(t) != (n['start_s'], n['end_s']) for t, n in zip(times, notes)),
              production_inputs_unchanged=before_notes == notes and before_spans == cache['words'])
out = Path(__file__).with_suffix('.json')
out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps({key: value for key, value in result.items() if key not in ('current', 'with_sustain_fee_in_head_objective', 'skip_diagnostics')}, ensure_ascii=True))
print(json.dumps({name: {key: len(value) if key == 'unplaced' else value
                        for key, value in result[name].items()
                        if key not in ('line_candidate_residuals', 'verification')}
                  for name in ('current', 'with_sustain_fee_in_head_objective')}, ensure_ascii=True))
print(out)
