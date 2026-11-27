"""Translate visible track controls into the server's selection contract."""

from __future__ import annotations

import html
import math

TRACK_MODES = (
    ("순차 분할 · 한 보컬의 앞뒤 구절", "sequence"),
    ("같은 가사 동시 성부 · 화음·더블링", "parallel"),
    ("독립 성부 · 트랙마다 TXT 행 범위 지정", "independent"),
)
RANGE_HEADERS = ["트랙 번호", "TXT 시작 행", "TXT 마지막 행"]


def _line_bound(value):
    """A numeric table may encode an integer as 1.0; keep invalid values intact."""
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    return value


def canonical_selection(selection):
    """Keep user choices only; backend reference/hash bindings are server-owned."""
    if selection is None:
        return None
    if not isinstance(selection, dict):
        raise ValueError("보컬 트랙 선택을 다시 확인하세요.")
    indices = selection.get("track_indices", [])
    if (not isinstance(indices, (list, tuple))
            or any(not isinstance(index, int) or isinstance(index, bool) for index in indices)):
        raise ValueError("보컬 트랙 선택을 다시 확인하세요.")
    indices = sorted(indices)
    mode = selection.get("mode", "sequence")
    if mode not in {"sequence", "parallel", "independent"}:
        raise ValueError("트랙 사이의 가사 관계를 다시 선택하세요.")
    ranges = selection.get("ranges", {}) if mode == "independent" else {}
    if not isinstance(ranges, dict):
        raise ValueError("독립 성부의 TXT 행 범위를 다시 확인하세요.")
    return {"track_indices": indices, "mode": mode,
            "ranges": {str(key): [_line_bound(bound) for bound in value]
                       if isinstance(value, (list, tuple)) else value
                       for key, value in sorted(ranges.items(), key=lambda item: str(item[0]))}}


def range_rows(indices, rows=None):
    """Use one fixed row per selected track and retain any entered line range."""
    existing = {}
    for row in rows or []:
        if len(row) >= 3:
            try:
                existing[int(row[0]) - 1] = row[1:3]
            except (TypeError, ValueError):
                pass
    return [[index + 1, *existing.get(index, [None, None])] for index in sorted(indices or [])]


def control_selection(indices, mode, rows):
    indices = sorted(indices or [])
    selected_rows = range_rows(indices, rows)
    ranges = {str(int(row[0]) - 1): row[1:3] for row in selected_rows} if mode == "independent" else {}
    return canonical_selection({"track_indices": indices, "mode": mode, "ranges": ranges})


def inventory_tracks(inventory):
    return inventory.get("vocal_tracks", []) if isinstance(inventory, dict) else list(inventory or [])


def _track_window(track):
    if track.get("start_s") is None or track.get("end_s") is None:
        return "시각 기록 없음"
    return f"{float(track['start_s']):.3f}–{float(track['end_s']):.3f}초"


def track_choices(inventory):
    return [(f"{int(track['track_index']) + 1}. {track.get('name') or '(이름 없음)'} · "
             f"음표 {track.get('note_count', 0)}개 · "
             f"{_track_window(track)}",
             int(track["track_index"])) for track in inventory_tracks(inventory)]


def inventory_text(inventory):
    tracks = inventory_tracks(inventory)
    if not tracks:
        return "가사를 넣을 보컬 음표 트랙이 없습니다. SVP의 트랙·그룹 참조를 확인하세요."
    lines = ["**보컬 트랙 목록** · 화면 트랙 번호는 원본 순서입니다."]
    for track in tracks:
        name = html.escape(str(track.get("name") or "(이름 없음)"))
        muted = " · 음소거됨" if track.get("muted") else ""
        lines.append(f"- **{int(track['track_index']) + 1}. {name}** · 음표 {track.get('note_count', 0)}개 · "
                     f"{_track_window(track)}{muted}")
        lines.extend("  - " + html.escape(str(warning)) for warning in track.get("warnings", []))
    if isinstance(inventory, dict):
        lines.extend("- " + html.escape(str(warning)) for warning in inventory.get("warnings", []))
    return "\n\n".join(lines)


def saved_controls(information):
    """Restore visible choices without exposing retained input paths."""
    selection = canonical_selection(information.get("selection"))
    if selection is None:
        return None
    rows = [[index + 1, *selection["ranges"].get(str(index), [None, None])]
            for index in selection["track_indices"]]
    inventory = information.get("track_inventory")
    if inventory is None:
        tracks = []
        for original in information.get("vocal_tracks", []):
            track = dict(original)
            groups = [group for group in information.get("target_groups", [])
                      if group.get("track_index") == track.get("track_index")]
            if groups:
                track.setdefault("start_s", min(group["start_s"] for group in groups))
                track.setdefault("end_s", max(group["end_s"] for group in groups))
            tracks.append(track)
        inventory = {"vocal_tracks": tracks}
    choices = track_choices(inventory)
    known = {index for _, index in choices}
    choices.extend((f"{index + 1}. 저장된 대상 트랙", index)
                   for index in selection["track_indices"] if index not in known)
    return selection, rows, inventory, choices


def selection_text(information):
    selection = information.get("selection")
    if not selection:
        return ""
    modes = {"sequence": "순차 분할", "parallel": "같은 가사 동시 성부", "independent": "독립 성부"}
    targets = " · ".join(str(int(index) + 1) for index in selection.get("track_indices", []))
    text = f"**대상 보컬 트랙: {targets}** · {modes.get(selection.get('mode'), '선택 확인 필요')} · 음표 {information.get('note_count', 0)}개"
    excluded = information.get("unselected_tracks", [])
    if excluded:
        text += "\n\n미선택 보컬 트랙: " + " · ".join(str(int(track['track_index']) + 1) for track in excluded)
    if selection.get("mode") == "independent":
        text += "\n\n가사 범위: " + " · ".join(
            f"트랙 {int(index) + 1}: TXT {bounds[0]}–{bounds[1]}행"
            for index, bounds in selection.get("ranges", {}).items())
    text += f"\n\nWAV 기준 위치: 프로젝트 {float(information.get('audio_offset', 0)):.3f}초"
    return text
