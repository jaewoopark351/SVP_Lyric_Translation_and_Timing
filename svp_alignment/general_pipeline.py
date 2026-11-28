"""Coordinate immutable song observations, lyric placement, and review rendering."""

from copy import deepcopy
from pathlib import Path

from .general_prepared import GeneralPrepared
from .jobs.song_inputs import inspect_song
from .project import read_project
from .alignment.general_lyrics import read_words
from .alignment.general_matching import match_words_to_notes
from .alignment.performed_lyrics import performed_words, replay_performance, section_words
from .alignment.track_selection import performance_selection
from .audio.repeated_stanzas import repeat_request
from .alignment.score_window import score_observation_window
from .alignment.review_edits import restore_alignment, apply_review_edit, PLACEMENT_POLICY
from .audio.model_catalog import MULTILINGUAL_MODEL, korean_lyrics, resolve_model
from .verification.general_reporting import note_rows, lyric_rows, markdown, placement_evidence
from .verification.general_lyrics import verify_placement
from .verification.lyrics_only import verify_lyrics_only
from .verification.preservation import file_hash
from .verification.observation_consistency import assessment


def _finish(document, summary, alignment, provenance, edits=()):
    before = document.target_notes()
    evidence = placement_evidence(alignment, len(before))
    changes = {before[index]['locator']: {'lyrics': text}
               for index, text in alignment['lyric_fields'].items()}
    updated = document.apply(changes)
    verify_lyrics_only(document, updated)
    after = document.target_notes(project=updated)
    verification = verify_placement(alignment['words'], alignment, after)
    provenance = {**deepcopy(provenance), 'placement_policy': alignment['placement_policy'],
                  'symbol_chains': verification['symbol_chains'],
                  'source_accounting': verification['source_accounting'],
                  'observation_consistency': assessment(alignment, before),
                  'review_edit_count': len(edits), 'overall': 'NOT_VERIFIED'}
    rows = note_rows(before, after, alignment, evidence)
    lyrics = lyric_rows(alignment['words'], alignment, after, model_id=provenance['model_id'])
    report = markdown(rows, lyrics, summary, provenance)
    context = dict(schema=1, input_hashes=list(summary['input_hashes']), model_id=summary['model_id'],
                   placement_policy=alignment['placement_policy'], alignment=deepcopy(alignment),
                   evidence=deepcopy(evidence), provenance=provenance, edits=list(edits))
    return GeneralPrepared(document, updated, summary, rows, lyrics, report, provenance,
                           review_context=context)


def prepare_song(paths, summary, workspace, progress=None, cancelled=None):
    from .audio.alignment import align_words

    if summary.get('operation') != 'lyrics_only':
        raise ValueError('기존 타이밍 수정 작업을 가사만 입력하는 작업으로 재계산할 수 없습니다. '
                         '세 입력 파일을 새로 검사하세요.')

    def checkpoint(label, fraction):
        if cancelled is not None and cancelled():
            raise InterruptedError('작업이 취소됐습니다.')
        if progress is not None:
            progress(label, fraction)

    checkpoint('업로드한 곡의 입력 재검사', 0.0)
    if 'model_choice' not in summary:
        raise ValueError('모델을 선택하고 입력을 다시 검사하세요.')
    options = {'selection': summary['selection']} if 'selection' in summary else {}
    current = inspect_song(*paths, language=summary.get('language', 'auto'),
                           model_choice=summary['model_choice'], **options)
    if (any(current.get(key) != summary.get(key) for key in
            ('paths', 'input_hashes', 'group_id', 'model_choice', 'model_id', 'placement_policy'))
            or current.get('selection') != summary.get('selection')):
        raise ValueError('입력 파일이 검사 이후 변경됐습니다. 다시 검사하세요.')
    document = read_project(paths[0], uploaded=True)
    before = (document.target_notes(track_indices=summary['selection']['track_indices'])
              if 'selection' in summary else document.target_notes())
    words = read_words(paths[1])
    observation_options = repeat_request(summary)
    sections = None
    alignment_start = 0.05
    alignment_model = summary['model_choice']
    if summary.get('compare_performance'):
        from .audio.performance_comparison import compare_performance
        checkpoint('WAV 전곡 인식과 TXT 가창 구간 대조', .05)
        sections = compare_performance(
            paths, words, summary, workspace, allow_extra_stanzas='repeat_text' in observation_options,
            progress=lambda label, fraction: checkpoint(label, .05 + .30 * fraction), cancelled=cancelled)
        words = section_words(words, sections)
        alignment_start = .35
        if sections['excluded_lines']:
            observation_options.pop('repeat_text', None)
            # A bilingual TXT may retain only Latin words after comparison.
            # Keep the acoustic model resolved at input inspection.
            if resolve_model(words, summary['language'], alignment_model) != summary['model_id']:
                alignment_model = summary['model_id']
    if current['model_id'] == MULTILINGUAL_MODEL and korean_lyrics(words):
        window = score_observation_window(current.get('target_groups'),
                                          current.get('audio_offset'), current.get('duration'))
        if window is not None:
            observation_options['observation_window'] = window
    aligned, provenance = align_words(
        paths[2], words, workspace,
        progress=lambda label, fraction: checkpoint(label, alignment_start + (.75 - alignment_start) * fraction),
        cancelled=cancelled, language=summary.get('language', 'auto'),
        model_choice=alignment_model, **observation_options)
    if provenance.get('model_id') != summary['model_id']:
        raise ValueError('실행된 AI 모델이 검사한 선택 모델과 다릅니다.')
    if sections is not None:
        provenance = {**provenance, 'performed_sections': sections}
    repeats = provenance.get('stanza_repeats')
    words = performed_words(words, repeats, summary['duration'])
    checkpoint('발음 관측과 연속된 기존 음표 대응', 0.78)
    local_alignment = None
    local_offset = float(summary.get('audio_offset', 0.0))
    if 'selection' in summary:
        from .alignment.multitrack import match_tracks
        from .multitrack_pipeline import finish_tracks
        selection = performance_selection(document, summary, words, repeats, sections)
        alignment = match_tracks(words, aligned, before, selection)
        lanes = alignment['lanes']
        if (len(lanes) == 1 and len(lanes[0]['track_indices']) == 1
                and lanes[0]['source_word_indices'] == list(range(len(words)))
                and lanes[0]['global_note_indices'] == list(range(len(before)))):
            local_alignment = lanes[0]['alignment']
            local_offset = float(summary['selection']['lanes'][0]['audio_offset'])
    else:
        alignment = match_words_to_notes(words, aligned, before, audio_offset=local_offset)
        local_alignment = alignment
    if current['model_id'] == MULTILINGUAL_MODEL and local_alignment is not None:
        from .audio.score_recovery import recover_score_observations
        refined, provenance = recover_score_observations(
            paths[2], words, aligned, local_alignment, before, provenance, workspace,
            audio_offset=local_offset, language=summary.get('language', 'auto'), model_choice=alignment_model,
            progress=lambda label, fraction: checkpoint(label, 0.78 + 0.18 * fraction),
            cancelled=cancelled)
        if refined != aligned:
            alignment = (match_tracks(words, refined, before, selection)
                         if 'selection' in summary else
                         match_words_to_notes(words, refined, before, audio_offset=local_offset))
    if 'selection' in summary:
        prepared = finish_tracks(document, summary, alignment, provenance)
    else:
        prepared = _finish(document, summary, alignment, provenance)
    checkpoint('가사 연결·원본 음표 전체 보존 확인', 1.0)
    if summary['input_hashes'] != [file_hash(value) for value in paths]:
        raise ValueError('분석 중 입력 파일이 변경됐습니다. 다시 검사하세요.')
    return prepared


def restore_song(paths, summary, context, edit=None):
    """Rebuild a validated review revision without re-running acoustic inference."""
    if 'selection' in summary:
        from .multitrack_pipeline import restore_selected_song
        return restore_selected_song(paths, summary, context, edit=edit)
    if (context.get('schema') != 1 or context.get('placement_policy') != PLACEMENT_POLICY
            or context.get('input_hashes') != summary.get('input_hashes')
            or context.get('model_id') != summary.get('model_id')
            or summary.get('operation') != 'lyrics_only'):
        raise ValueError('교정 근거의 입력·모델·배치 정책이 다릅니다. 입력을 다시 검사하세요.')
    if summary['input_hashes'] != [file_hash(value) for value in paths]:
        raise ValueError('교정 전에 입력 파일이 변경됐습니다.')
    document = read_project(paths[0], uploaded=True)
    alignment = restore_alignment(context['alignment'])
    words = replay_performance(read_words(paths[1]), summary, context['provenance'])
    if alignment['words'] != words:
        raise ValueError('교정 근거와 TXT 원문 토큰이 다릅니다.')
    evidence = context.get('evidence')
    if not isinstance(evidence, list) or len(evidence) != len(document.target_notes()):
        raise ValueError('교정 근거의 음표 관측 기록이 다릅니다.')
    edits = deepcopy(context.get('edits', []))
    if edit is not None:
        alignment = apply_review_edit(alignment, document.target_notes(), **edit)
        edits.append(deepcopy(edit))
    prepared = _finish(document, summary, alignment, context['provenance'], edits)
    if summary['input_hashes'] != [file_hash(value) for value in paths]:
        raise ValueError('교정 중 입력 파일이 변경됐습니다.')
    return prepared
