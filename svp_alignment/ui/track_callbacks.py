"""Bind track discovery and visible selection events to the current session."""

import gradio as gr

from .presentation import fenced
from .track_selection import (
    control_selection, inventory_text, inventory_tracks, range_rows, saved_controls, track_choices,
)
from .upload_callbacks import browser_session


def empty_track_controls():
    return (gr.update(choices=[], value=[]), "sequence",
            gr.update(value=[], visible=False), "SVP를 올린 뒤 **보컬 트랙 찾기**를 누르세요.", None)


def update_track_visibility(model_choice):
    """Also follow programmatic model restoration without invalidating its job."""
    cached = model_choice == "cached_counting_stars"
    return gr.update(interactive=not cached), gr.update(visible=not cached), gr.update(visible=not cached)


def make_track_callbacks(manager, resolve_svp, reset_view, skip_view):
    """The backend validates targets; UI owns only presentation and event binding."""

    def discover_tracks(svp, request: gr.Request):
        identity = browser_session(request)
        manager.invalidate_session(identity)
        revision = manager.session_revision(identity)
        try:
            inventory = manager.discover_tracks(resolve_svp(svp, request))
            if manager.session_revision(identity) != revision:
                return skip_view() + (gr.skip(),) * 5
            tracks = inventory_tracks(inventory)
            indices = [int(tracks[0]["track_index"])] if len(tracks) == 1 else []
            message = ("보컬 트랙을 확인했습니다. 대상 트랙과 처리 방식을 선택한 뒤 입력 검사를 실행하세요."
                       if tracks else "가사를 넣을 보컬 음표 트랙이 없습니다.")
            return reset_view(message) + (
                gr.update(choices=track_choices(inventory), value=indices), "sequence",
                gr.update(value=range_rows(indices), visible=False), inventory_text(inventory),
                control_selection(indices, "sequence", []))
        except Exception as exc:
            if manager.session_revision(identity) != revision:
                return skip_view() + (gr.skip(),) * 5
            return reset_view("보컬 트랙을 찾지 못했습니다. " + fenced(exc)) + empty_track_controls()

    def change_selection(indices, mode, rows, request: gr.Request):
        manager.invalidate_session(browser_session(request))
        rows = range_rows(indices, rows)
        return reset_view() + (
            gr.skip(), gr.skip(), gr.update(value=rows, visible=mode == "independent"), gr.skip(),
            control_selection(indices, mode, rows))

    def restore_selection(job_id, request: gr.Request):
        if not job_id:
            return (gr.skip(),) * 5
        identity = browser_session(request)
        revision = manager.session_revision(identity)
        if manager.current_session_job(identity) != job_id:
            return (gr.skip(),) * 5
        snapshot = manager.snapshot(job_id)
        restored = saved_controls(snapshot.get("input_summary", {}))
        if manager.session_revision(identity) != revision or manager.current_session_job(identity) != job_id:
            return (gr.skip(),) * 5
        if restored is None:
            return empty_track_controls()
        selection, rows, inventory, choices = restored
        description = inventory_text(inventory) if inventory_tracks(inventory) else "저장된 작업의 대상 트랙과 가사 범위를 복원했습니다."
        return (gr.update(choices=choices, value=selection["track_indices"], visible=True),
                gr.update(value=selection["mode"], visible=True),
                gr.update(value=rows, visible=selection["mode"] == "independent"), description, selection)

    def change_model_selection(model_choice, request: gr.Request):
        manager.invalidate_session(browser_session(request))
        cached = model_choice == "cached_counting_stars"
        controls = (gr.update(choices=[], value=[], visible=not cached),
                    gr.update(value="sequence", visible=not cached), gr.update(value=[], visible=False),
                    "Counting Stars 기존 관측 재사용은 검증된 단일 보컬 트랙을 사용합니다."
                    if cached else "SVP를 올린 뒤 **보컬 트랙 찾기**를 누르세요.", None)
        return reset_view() + controls + (gr.update(interactive=not cached),)

    return {"discover": discover_tracks, "change": change_selection, "restore": restore_selection,
            "model": change_model_selection}
