"""Validate persisted result semantics independently of artifact publication."""

from ..alignment.general_lyrics import read_words
from ..alignment.multitrack import MULTITRACK_POLICY
from ..alignment.track_review import restore_tracks
from ..alignment.track_selection import normalize_selection
from ..alignment.review_edits import restore_alignment
from ..project import read_project
from ..profiles.counting_stars import UNPLACED
from .general_lyrics import verify_placement
from .lyrics import verify_lyrics
from .lyrics_only import verify_lyrics_only
from .multitrack import verify_tracks
from .preservation import file_hash, verify_svp
from .observation_consistency import assessment
from .observation_reporting import blocking_message


def result_observation_assessment(summary, context):
    """Recompute review/publication policy from persisted source and note evidence."""
    if (summary.get('mode') != 'general' or summary.get('operation') != 'lyrics_only'
            or context is None):
        return dict(status='NOT_ASSESSED', blocking_issues=[], diagnostics={})
    paths, hashes = summary.get('paths', []), summary.get('input_hashes', [])
    if len(paths) != 3 or len(hashes) != 3 or [file_hash(path) for path in paths] != hashes:
        raise ValueError('발음 관측 검사에 연결된 원본 SVP·TXT·WAV가 변경됐습니다.')
    if (context.get('input_hashes') != hashes
            or context.get('model_id') != summary.get('model_id')):
        raise ValueError('발음 관측 검사의 입력·모델과 저장된 교정 근거가 다릅니다.')
    document = read_project(paths[0], uploaded=True)
    selection = summary.get('selection')
    if selection is not None:
        alignment = restore_tracks(context['alignment'])
        notes = document.target_notes(track_indices=selection['track_indices'])
    else:
        alignment = restore_alignment(context['alignment'])
        if alignment['words'] != read_words(paths[1]):
            raise ValueError('발음 관측 검사의 원문이 현재 TXT와 다릅니다.')
        notes = document.target_notes()
    return assessment(alignment, notes)


def validate_job_result(summary, project, suffix, *, prepared=None, context=None,
                        result_path=None, result_policy=None, for_publication=False):
    selection = summary.get('selection')
    multi = (selection is not None or summary.get('placement_policy') == MULTITRACK_POLICY
             or result_policy == MULTITRACK_POLICY
             or (context is not None and context.get('schema') == 2))
    if multi and (summary.get('operation') != 'lyrics_only'
                  or summary.get('mode') != 'general'
                  or summary.get('placement_policy') != MULTITRACK_POLICY
                  or not isinstance(selection, dict)):
        raise ValueError('다중 트랙 결과의 작업 종류·정책·선택 기록이 손상됐습니다.')
    options = {'track_indices': selection['track_indices']} if selection is not None else {}
    document = None
    if summary.get('operation') == 'lyrics_only':
        paths = summary.get('paths', [])
        hashes = summary.get('input_hashes', [])
        if len(paths) != 3 or len(hashes) != 3 or file_hash(paths[0]) != hashes[0]:
            raise ValueError('가사 전용 결과의 원본 SVP 기록 또는 해시가 다릅니다.')
        document = read_project(paths[0], uploaded=True)
        if suffix != document.suffix:
            raise ValueError('가사 전용 결과의 SVP 접미 데이터가 원본과 다릅니다.')
        verify_lyrics_only(document, project, **options)
        if selection is not None:
            if [file_hash(value) for value in paths] != hashes:
                raise ValueError('다중 트랙 결과의 원본 가사 또는 WAV 해시가 다릅니다.')
            words = read_words(paths[1])
            normalize_selection(document, words, selection,
                                audio_offset=document.inspect()['audio_offset'], input_hashes=hashes)
            if (context is None or context.get('schema') != 2
                    or context.get('input_hashes') != hashes
                    or context.get('selection') != selection
                    or context.get('model_id') != summary.get('model_id')
                    or context.get('placement_policy') != summary.get('placement_policy')):
                raise ValueError('다중 트랙 결과의 교정 근거와 선택 기록이 다릅니다.')
            alignment = restore_tracks(context['alignment'])
            before = document.target_notes(**options)
            after = document.target_notes(project=project, **options)
            if (context.get('note_locators') != [list(note['locator']) for note in before]
                    or context.get('note_references') != [list(note['reference_path']) for note in before]):
                raise ValueError('다중 트랙 결과의 원래 음표 위치·그룹 참조가 다릅니다.')
            for index, (old, new) in enumerate(zip(before, after)):
                if new.get('lyrics', '') != alignment['lyric_fields'].get(index, old.get('lyrics', '')):
                    raise ValueError('다중 트랙 결과의 원문 유지 또는 가사 변경 기록과 저장된 음표가 다릅니다.')
            verify_tracks(words, alignment, after, selection)
    if for_publication:
        if (summary.get('mode') == 'general' and summary.get('operation') == 'lyrics_only'
                and context is None):
            raise ValueError('저장 전 발음 관측을 다시 검사할 교정 근거가 없습니다. 입력을 다시 검사하세요.')
        result = result_observation_assessment(summary, context)
        if result.get('status') == 'BLOCKING':
            raise ValueError(blocking_message(result))
    if prepared is None:
        return True
    if getattr(prepared, 'mode', None) == 'general':
        if (project, suffix) != (prepared.updated, prepared.document.suffix):
            raise ValueError('저장된 SVP가 이 작업의 계산 결과와 다릅니다.')
        prepared.document.verify(project, **options)
        context = getattr(prepared, 'review_context', None)
        if context is not None and selection is None:
            verify_placement(context['alignment']['words'], context['alignment'],
                             prepared.document.target_notes(project=project))
    else:
        if (project, suffix) != (prepared.updated, prepared.suffix):
            raise ValueError('저장된 SVP가 이 작업의 계산 결과와 다릅니다.')
        if result_path is None:
            raise ValueError('기존 결과 보존 검사에는 저장 경로가 필요합니다.')
        _, after = verify_svp(prepared.original, prepared.suffix, result_path, prepared.duration)
        verify_lyrics(after, prepared.assignments, prepared.continuations,
                      prepared.syllables, prepared.words, UNPLACED)
    return True
