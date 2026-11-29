"""Connect user file selections to durable project input copies."""

from pathlib import Path

import gradio as gr

from ..jobs.input_selection import INPUT_KINDS as KINDS

LABELS = {"svp": "SVP", "txt": "TXT", "wav": "WAV"}


def browser_session(request):
    identity = getattr(request, "session_hash", None)
    if not identity:
        raise ValueError("브라우저 세션을 확인할 수 없습니다. 화면을 새로고침하세요.")
    return identity


def resolve_uploaded_inputs(store, selections, svp, txt, wav, request):
    """Only inspect copies bound to the three currently displayed selections."""
    paths = selections.resolve(browser_session(request), (svp, txt, wav))
    if not all(store.managed(path, kind) for path, kind in zip(paths, KINDS)):
        raise ValueError("보관한 입력 파일이 없거나 변경됐습니다. 파일을 다시 업로드하세요.")
    return paths


def resolve_uploaded_svp(store, selections, svp, request):
    """Discover tracks only from the immutable copy bound to this SVP upload."""
    path = selections.resolve_one(browser_session(request), "svp", svp)
    if not store.managed(path, "svp"):
        raise ValueError("보관한 SVP가 없거나 변경됐습니다. SVP를 다시 업로드하세요.")
    return path


def restore_review_inputs(store, selections, identity, snapshot, *, current):
    """Recover only the three managed uploads inspected for this lyric review."""
    summary = snapshot.get("input_summary", {})
    paths, hashes = summary.get("paths"), summary.get("input_hashes")
    if (snapshot.get("status") != "LYRICS_REVIEW_REQUIRED" or not summary.get("compare_performance")
            or not isinstance(paths, (list, tuple)) or len(paths) != len(KINDS)
            or not isinstance(hashes, (list, tuple)) or len(hashes) != len(KINDS)
            or not all(isinstance(digest, str) and store.managed(path, kind, expected_sha256=digest)
                       for path, kind, digest in zip(paths, KINDS, hashes))):
        raise ValueError("검사 당시의 보관 파일을 확인할 수 없습니다. 원본 세 파일을 다시 업로드하세요.")
    selections.restore(identity, paths, current=current)


def make_upload_callbacks(manager, store, selections, reset_view, skip_view, reset_tracks=None,
                          reset_preparation=None):
    """Delegate selection generations, persistence, and job state to their owners."""
    callbacks = {}

    def skipped():
        return (skip_view() + ((gr.skip(),) * 5 if reset_tracks is not None else ())
                + ((gr.skip(),) * 5 if reset_preparation is not None else ()))

    def reset(message, kind, preparation):
        controls = (() if reset_tracks is None else reset_tracks() if kind == "svp" else (gr.skip(),) * 5)
        return reset_view(message) + controls + preparation

    for kind in KINDS:
        def make_upload(selected_kind):
            def upload_file(value, request: gr.Request):
                identity = browser_session(request)
                manager.invalidate_session(identity)
                preparation = reset_preparation(identity) if reset_preparation is not None else ()
                revision = manager.session_revision(identity)
                token = selections.begin(identity, selected_kind, value)
                try:
                    destination = store.save(value, selected_kind)
                    if not selections.bind(identity, selected_kind, token, destination):
                        return skipped()
                    message = (
                        f"**{LABELS[selected_kind]} 파일 보관 완료:** {Path(destination).name}\n\n"
                        "파일 3개를 모두 올린 뒤 입력 검사를 실행하세요. "
                        "교체 전 파일도 프로젝트 내부에 보관됩니다."
                    )
                except Exception as exc:
                    message = f"**{LABELS[selected_kind]} 업로드 실패**\n\n{exc}"
                if manager.session_revision(identity) != revision:
                    return skipped()
                return reset(message, selected_kind, preparation)
            upload_file.__name__ = f"upload_{selected_kind}"
            return upload_file

        def make_clear(selected_kind):
            def clear_file(request: gr.Request):
                identity = browser_session(request)
                manager.invalidate_session(identity)
                preparation = reset_preparation(identity) if reset_preparation is not None else ()
                selections.clear(identity, selected_kind)
                return reset(
                    f"{LABELS[selected_kind]} 선택을 해제했습니다. 파일을 다시 올리고 입력 검사를 실행하세요. "
                    "이미 보관한 파일은 유지됩니다.", selected_kind, preparation
                )
            clear_file.__name__ = f"clear_{selected_kind}"
            return clear_file

        callbacks[f"upload_{kind}"] = make_upload(kind)
        callbacks[f"clear_{kind}"] = make_clear(kind)
    return callbacks
