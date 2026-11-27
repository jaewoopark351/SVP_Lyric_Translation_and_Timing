"""Measure fresh local MMS candidates for score-bounded, unchanged TXT lines."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.audio.alignment import align_words
from svp_alignment.project import read_project
from svp_alignment.verification.general_lyrics import verify_placement
from svp_alignment.verification.observation_consistency import assessment


def scores(words):
    values = [char['p'] for word in words for char in word.get('chars', [])]
    return dict(characters=len(values), character_mean=sum(values) / len(values))


def summarize(alignment, notes):
    after = [dict(note, lyrics=alignment['lyric_fields'].get(i, note['lyrics']))
             for i, note in enumerate(notes)]
    verified = verify_placement(alignment['words'], alignment, after)
    return dict(assigned_syllables=sum(map(len, alignment['assignments'].values())),
                unplaced=alignment['unplaced'],
                unresolved_note_indices=[i for i, a in alignment['note_actions'].items()
                                         if a['action'] == 'UNASSIGNED_ORIGINAL'],
                consistency=assessment(alignment, notes), verification=verified)


def main():
    folder = Path(__file__).resolve().parent
    job = ROOT / 'work/gradio/880276e9-54dc-4457-86fe-bb1d04365905'
    manifest = json.loads((job / 'manifest.json').read_text(encoding='utf-8'))
    input_paths = [Path(p) for p in manifest['input_summary']['paths']]
    input_hashes = [sha256(p.read_bytes()).hexdigest() for p in input_paths]
    assert input_hashes == manifest['input_summary']['input_hashes']
    raw = json.loads((job / 'audio/result.json').read_text(encoding='utf-8'))
    context = json.loads((job / 'draft/review-context.json').read_text(encoding='utf-8'))
    old_alignment = context['alignment']
    words = old_alignment['words']
    notes = read_project(manifest['input_summary']['paths'][0]).target_notes()
    selected = deepcopy(raw['words'])
    records = []
    # These are diagnostic trigger words from this saved job. The candidate
    # ranges themselves come from TXT line identity and neighboring score heads.
    for trigger in (140, 171):
        line_number = words[trigger]['line']
        indices = [i for i, word in enumerate(words) if word['line'] == line_number]
        first_word, stop_word = indices[0], indices[-1] + 1
        previous, following = first_word - 1, stop_word
        first_note = max(old_alignment['word_spans'][str(previous)]) + 1
        stop_note = min(old_alignment['word_spans'][str(following)])
        window = dict(start_s=max(0., notes[first_note]['start_s'] - .20),
                      end_s=notes[stop_note - 1]['end_s'] + .20)
        workspace = folder / f'line-{line_number}'
        print('LOCAL', line_number, indices, first_note, stop_note, window, flush=True)
        local, provenance = align_words(manifest['input_summary']['paths'][2],
            [words[i] for i in indices], workspace, language='auto', model_choice='auto',
            observation_window=window,
            progress=lambda label, fraction: print(round(fraction, 3), label, flush=True))
        before = deepcopy([selected[i] for i in indices])
        for index, observed, source in zip(indices, local, (words[i] for i in indices)):
            assert observed['source'] == source['source']
            selected[index] = {**deepcopy(observed), 'word_index': index}
        candidate = match_words_to_notes(words, selected, notes)
        report = summarize(candidate, notes)
        record = dict(line=line_number, source_indices=indices,
            first_note=first_note, stop_note=stop_note, window=window,
            previous_anchor=previous, following_anchor=following,
            original_words=before, measured_words=local, provenance=provenance,
            old_scores=scores(before), new_scores=scores(local), after=report,
            local_note_actions={i: candidate['note_actions'][i]
                                for i in range(first_note, stop_note)})
        records.append(record)
        print('SCORES', record['old_scores'], record['new_scores'], flush=True)
        print('AFTER', json.dumps(report, ensure_ascii=False), flush=True)
        print('NOTES', [(i, a['text']) for i, a in record['local_note_actions'].items()], flush=True)
    assert input_hashes == [sha256(p.read_bytes()).hexdigest() for p in input_paths]
    result = dict(original_job=str(job), original_result_sha256=sha256(
        (job / 'audio/result.json').read_bytes()).hexdigest(), repairs=records,
        merged_observations=selected, overall='MODEL_CANDIDATES_NOT_LISTENED',
        original_inputs_unchanged=True)
    target = folder / 'result.json'
    with target.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(result, stream, ensure_ascii=False, allow_nan=False, indent=2)
    print('WROTE', target, flush=True)


if __name__ == '__main__':
    main()
