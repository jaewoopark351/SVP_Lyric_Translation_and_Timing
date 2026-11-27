"""Publish immutable raw Qwen unit observations inside project work."""

import json
import math
from pathlib import Path


def _write_observations(path, items, duration, language):
    """Keep official returned spans before our validation, without replacing them."""
    path = Path(path)
    work_root = Path(__file__).resolve().parents[2] / 'work'
    if path.resolve() != path.absolute() or not path.resolve().is_relative_to(work_root.resolve()):
        raise ValueError('Qwen 관측 원시 자료는 프로젝트 work 내부에 저장해야 합니다.')
    def json_number(value):
        # Preserve non-finite failures explicitly without non-standard JSON NaN.
        value = float(value)
        return value if math.isfinite(value) else repr(value)
    raw = [{'text': str(item.text), 'start_time': json_number(item.start_time),
            'end_time': json_number(item.end_time)} for item in items]
    with path.open('x', encoding='utf-8', newline='\n') as output:
        json.dump({'source': 'official-qwen-returned-items-before-project-validation',
                   'duration': duration, 'language': language, 'items': raw},
                  output, ensure_ascii=False, allow_nan=False, indent=2)
