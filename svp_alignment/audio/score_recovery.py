"""Run bounded local workers while retaining the immutable full-song evidence."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from svp_alignment.alignment.general_matching import match_words_to_notes
from svp_alignment.alignment.score_recovery_plan import (
    MAX_ATTEMPTS, MAX_TOTAL_DURATION_S, RECOVERY_POLICY, evaluate_recovery, plan_recoveries,
)
from .alignment import align_words
from .model_catalog import MULTILINGUAL_MODEL
from .models import ROOT, digest_file
from .transcript import select_model


def _fingerprint(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                             separators=(',', ':')).encode('utf-8')).hexdigest()


def _workspace(value):
    absolute = Path(value).absolute()
    resolved = absolute.resolve()
    root = (ROOT / 'work').resolve()
    if resolved != absolute or resolved == root or not resolved.is_relative_to(root):
        raise ValueError('복구 관측 자료는 프로젝트 work의 개별 작업 폴더에 저장해야 합니다.')
    return resolved


def _checkpoint(cancelled):
    if cancelled is not None and cancelled():
        raise InterruptedError('음성 관측 복구 작업이 취소됐습니다.')


def _result_evidence(workspace):
    path = workspace / 'audio/result.json'
    if path.resolve() != path.absolute() or path.is_symlink():
        raise ValueError('복구 관측 자료에 링크 경로를 사용할 수 없습니다.')
    return dict(path=str(path), sha256=digest_file(path) if path.is_file() else None)


def _request_evidence(workspace, signature):
    result = []
    for path in sorted((workspace / 'audio').glob('attempt-*/request.json')):
        if path.resolve() != path.absolute() or path.is_symlink():
            raise ValueError('복구 요청 자료에 링크 경로를 사용할 수 없습니다.')
        if json.loads(path.read_text(encoding='utf-8')).get('signature') == signature:
            result.append(dict(path=str(path), sha256=digest_file(path)))
    return result


def recover_score_observations(wav_path, words, observed_words, alignment, notes, provenance, workspace,
                               *, audio_offset=0.0, language='auto', model_choice='auto',
                               progress=None, cancelled=None):
    """Return (refined observations, provenance); never write the original cache.

    Only near-complete single-flow MMS input is eligible. Entire existing TXT
    lines provide local context, but only contradicted/unplaced source tokens
    may adopt new measurements. These candidates remain NOT_VERIFIED.
    """
    _checkpoint(cancelled)
    original = deepcopy(observed_words)
    current, current_alignment, augmented = deepcopy(original), deepcopy(alignment), deepcopy(provenance)
    full_cached = bool(provenance.get('cache_reused', False))
    augmented['full_observation_cache_reused'] = full_cached
    augmented['overall'] = 'NOT_VERIFIED'
    recovery = dict(policy=RECOVERY_POLICY, status='NOT_APPLICABLE', attempts=[],
                    accepted_count=0, total_requested_duration_s=0.,
                    local_fresh_inference_attempted=False, local_fresh_inference_completed=False,
                    original_observations_sha256=_fingerprint(original),
                    refined_observations_sha256=_fingerprint(original),
                    max_attempts=MAX_ATTEMPTS, max_total_duration_s=MAX_TOTAL_DURATION_S,
                    listening='NOT_RUN', overall='NOT_VERIFIED',
                    score_meaning='CTC character model scores, not pronunciation probabilities')
    if provenance.get('model_id') != MULTILINGUAL_MODEL or alignment.get('lanes'):
        augmented['score_recovery'] = recovery
        return current, augmented
    plans = plan_recoveries(words, original, alignment, notes, audio_offset=audio_offset,
                           duration=provenance.get('audio', {}).get('duration'))
    if not plans:
        recovery['status'] = 'NOT_NEEDED_OR_INELIGIBLE'
        augmented['score_recovery'] = recovery
        return current, augmented
    base = _workspace(workspace)
    full_result = _result_evidence(base)
    recovery['full_result'] = full_result
    total_duration = 0.
    progress_fraction = 0.
    attempt_budget = min(len(plans), MAX_ATTEMPTS)
    for plan in plans:
        _checkpoint(cancelled)
        duration = plan['window']['end_s'] - plan['window']['start_s']
        if len(recovery['attempts']) >= MAX_ATTEMPTS or total_duration + duration > MAX_TOTAL_DURATION_S:
            recovery['limit_reached'] = True
            break
        local_words = [words[i] for i in plan['source_indices']]
        if select_model(local_words, language, model_choice) != MULTILINGUAL_MODEL:
            continue  # Preserve the selected backend; never switch on a Latin-only subset.
        local = _workspace(base / 'score-recovery' /
                           f"source-{plan['source_indices'][0]}-{plan['source_indices'][-1]}")
        attempt = dict(plan=deepcopy(plan), status='ERROR', inference_requested=True,
                       inference_completed=False, cache_reused=None, full_result=deepcopy(full_result))
        recovery['attempts'].append(attempt)
        total_duration += duration
        ordinal = len(recovery['attempts']) - 1

        def local_progress(message, fraction):
            nonlocal progress_fraction
            value = max(0., min(1., float(fraction)))
            progress_fraction = max(progress_fraction, (ordinal + value) / attempt_budget)
            if progress is not None:
                progress(message, progress_fraction)

        try:
            refined, local_provenance = align_words(
                wav_path, local_words, local, progress=local_progress, cancelled=cancelled,
                language=language, model_choice=model_choice, observation_window=plan['window'])
            _checkpoint(cancelled)
            attempt.update(inference_completed=True,
                           cache_reused=bool(local_provenance.get('cache_reused', False)),
                           request_signature=local_provenance.get('request_signature'),
                           local_provenance=deepcopy(local_provenance),
                           local_result=_result_evidence(local))
            attempt['local_requests'] = _request_evidence(local, attempt['request_signature'])
            if (local_provenance.get('model_id') != MULTILINGUAL_MODEL
                    or local_provenance.get('model_sha256') != provenance.get('model_sha256')
                    or local_provenance.get('wav_sha256') != provenance.get('wav_sha256')
                    or len(refined) != len(local_words)):
                raise ValueError('복구 관측의 원문 개수·모델·원본 WAV 근거가 다릅니다.')
            candidate = deepcopy(current)
            suspects = set(plan['suspect_indices'])
            for index, observed in zip(plan['source_indices'], refined):
                if index in suspects:
                    candidate[index] = {**deepcopy(observed), 'word_index': index}
            candidate_alignment = match_words_to_notes(words, candidate, notes, audio_offset=audio_offset)
            decision = evaluate_recovery(plan, current, candidate, current_alignment,
                                         candidate_alignment, notes)
            attempt.update(status='ACCEPTED' if decision['accepted'] else 'REJECTED',
                           decision=decision, before_observations_sha256=_fingerprint(current),
                           candidate_observations_sha256=_fingerprint(candidate))
            if decision['accepted']:
                current, current_alignment = candidate, candidate_alignment
        except InterruptedError:
            raise
        except Exception as error:
            attempt.update(status='ERROR', error=str(error)[:1000])
        if _result_evidence(base) != full_result:
            raise ValueError('복구 중 원본 전체 음성 관측 자료가 변경됐습니다.')
        local_progress('지역 발음 관측 검토 완료', 1.)
    _checkpoint(cancelled)
    accepted = sum(item['status'] == 'ACCEPTED' for item in recovery['attempts'])
    recovery.update(status='REFINED' if accepted else 'UNCHANGED', accepted_count=accepted,
                    total_requested_duration_s=total_duration,
                    refined_observations_sha256=_fingerprint(current),
                    local_fresh_inference_attempted=any(not item['cache_reused']
                                                      for item in recovery['attempts']),
                    local_fresh_inference_completed=any(item['inference_completed']
                                                       and not item['cache_reused']
                                                       for item in recovery['attempts']))
    augmented['cache_reused'] = full_cached and all(item['cache_reused'] for item in recovery['attempts']
                                                  if item['inference_completed'])
    augmented['score_recovery'] = recovery
    augmented['overall'] = 'NOT_VERIFIED'
    return current, augmented
