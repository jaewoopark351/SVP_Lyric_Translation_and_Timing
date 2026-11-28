"""Assemble immutable multi-track results and restore their review revisions."""

from copy import deepcopy

from .alignment.general_lyrics import read_words
from .alignment.performed_lyrics import replay_performance
from .alignment.multitrack import MULTITRACK_POLICY
from .alignment.track_review import apply_track_review, restore_tracks
from .alignment.track_selection import normalize_selection, performance_selection
from .general_prepared import GeneralPrepared
from .project import read_project
from .verification.lyrics_only import verify_lyrics_only
from .verification.multitrack import verify_tracks
from .verification.multitrack_reporting import build_track_report
from .verification.preservation import file_hash
from .verification.observation_consistency import assessment


def _proposed_notes(notes, alignment):
    return [{**note, 'lyrics': alignment['lyric_fields'].get(index, note.get('lyrics', ''))}
            for index, note in enumerate(notes)]


def finish_tracks(document, summary, alignment, provenance, edits=()):
    repeats = provenance.get('stanza_repeats')
    words = replay_performance(read_words(summary['paths'][1]), summary, provenance)
    selection = performance_selection(document, summary, words, repeats, provenance.get('performed_sections'))
    before = document.target_notes(track_indices=selection['track_indices'])
    # Validate ownership and all physical targets before proposing any write.
    verify_tracks(words, alignment, _proposed_notes(before, alignment), selection)
    changes = {before[index]['locator']: {'lyrics': text}
               for index, text in alignment['lyric_fields'].items()}
    updated = document.apply(changes, track_indices=selection['track_indices'])
    verify_lyrics_only(document, updated, track_indices=selection['track_indices'])
    after = document.target_notes(project=updated, track_indices=selection['track_indices'])
    verified = verify_tracks(words, alignment, after, selection)
    provenance = {**deepcopy(provenance), 'placement_policy': MULTITRACK_POLICY,
                  'selection_signature': selection['signature'],
                  'symbol_chains': verified.get('symbol_chains', 'PASS'),
                  'source_accounting': verified.get('source_accounting', 'PASS'),
                  'observation_consistency': assessment(alignment, before),
                  'review_edit_count': len(edits), 'overall': 'NOT_VERIFIED'}
    rows, lyrics, report = build_track_report(before, after, alignment, summary, provenance)
    context = dict(schema=2, input_hashes=list(summary['input_hashes']),
                   model_id=summary['model_id'], placement_policy=MULTITRACK_POLICY,
                   selection=deepcopy(summary['selection']), alignment=deepcopy(alignment),
                   note_locators=[list(note['locator']) for note in before],
                   note_references=[list(note['reference_path']) for note in before],
                   provenance=provenance, edits=deepcopy(list(edits)))
    return GeneralPrepared(document, updated, summary, rows, lyrics, report, provenance,
                           review_context=context)


def restore_selected_song(paths, summary, context, edit=None):
    if (summary.get('operation') != 'lyrics_only'
            or summary.get('placement_policy') != MULTITRACK_POLICY
            or context.get('schema') != 2
            or context.get('placement_policy') != MULTITRACK_POLICY
            or context.get('input_hashes') != summary.get('input_hashes')
            or context.get('model_id') != summary.get('model_id')
            or context.get('selection') != summary.get('selection')):
        raise ValueError('교정 근거의 트랙 선택·입력·모델·정책이 다릅니다. 입력을 다시 검사하세요.')
    hashes = [file_hash(value) for value in paths]
    if hashes != summary['input_hashes']:
        raise ValueError('교정 전에 입력 파일이 변경됐습니다.')
    document = read_project(paths[0], uploaded=True)
    words = read_words(paths[1])
    normalize_selection(document, words, summary['selection'], audio_offset=summary.get('audio_offset', 0.0),
                        input_hashes=hashes)
    repeats = context['provenance'].get('stanza_repeats')
    words = replay_performance(words, summary, context['provenance'])
    selection = performance_selection(document, summary, words, repeats, context['provenance'].get('performed_sections'))
    notes = document.target_notes(track_indices=selection['track_indices'])
    if (context.get('note_locators') != [list(note['locator']) for note in notes]
            or context.get('note_references') != [list(note['reference_path']) for note in notes]):
        raise ValueError('교정 근거의 원래 음표 위치·그룹 참조가 다릅니다.')
    alignment = restore_tracks(context['alignment'])
    edits = deepcopy(context.get('edits', []))
    verify_tracks(words, alignment, _proposed_notes(notes, alignment), selection)
    if edit is not None:
        alignment = apply_track_review(alignment, notes, **edit)
        edits.append(deepcopy(edit))
    prepared = finish_tracks(document, summary, alignment, context['provenance'], edits)
    if [file_hash(value) for value in paths] != hashes:
        raise ValueError('교정 중 입력 파일이 변경됐습니다.')
    return prepared
