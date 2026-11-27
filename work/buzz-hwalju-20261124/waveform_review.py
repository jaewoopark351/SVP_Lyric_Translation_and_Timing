"""Render read-only vocal envelopes and original-note placement for visual QA."""

from pathlib import Path
import json
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import soundfile as sf

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from svp_alignment.project import read_project

folder = Path(__file__).resolve().parent
manifest = json.loads((folder / 'input-manifest.json').read_text(encoding='utf-8'))
output = ROOT / 'outputs/buzz-hwalju-20261124'
notes = read_project(next(output.glob('*.svp'))).target_notes()
audio, rate = sf.read(manifest['paths'][2], dtype='float32', always_2d=True)
mono = audio.mean(axis=1)
font = ImageFont.truetype('C:/Windows/Fonts/malgun.ttf', 18)
small = ImageFont.truetype('C:/Windows/Fonts/malgun.ttf', 14)
windows = [(0, 42), (42, 84), (84, 126), (126, 168), (168, 210), (210, len(mono)/rate)]
image = Image.new('RGB', (1660, 1500), '#fafbfe')
draw = ImageDraw.Draw(image)
draw.text((60, 12), '활주 · 전체 WAV 파형과 원본 음표 위치 (가사만 변경, 합성/청취 검증 아님)', font=font, fill='#15243a')
for panel, (first, stop) in enumerate(windows):
    top, left, right = 55 + panel * 235, 80, 1610
    center = top + 75
    width = right - left
    for column in range(width):
        a = int((first + (stop - first) * column / width) * rate)
        b = max(a + 1, int((first + (stop - first) * (column + 1) / width) * rate))
        value = float(np.max(np.abs(mono[a:b]))) if a < len(mono) else 0
        height = min(65, value * 100)
        draw.line((left + column, center - height, left + column, center + height), fill='#7892a3')
    for second in range(int(first), int(stop) + 1, 5):
        x = left + (second - first) / (stop - first) * width
        draw.line((x, top + 145, x, top + 205), fill='#d8e0e6')
        draw.text((x - 15, top + 210), str(second), font=small, fill='#34445a')
    for note in notes:
        if note['end_s'] < first or note['start_s'] > stop:
            continue
        x0 = left + max(0, note['start_s'] - first) / (stop - first) * width
        x1 = left + min(stop - first, note['end_s'] - first) / (stop - first) * width
        y = top + 200 - (note['pitch'] - 49) * 2.3
        draw.rectangle((x0, y, max(x0 + 1, x1), y + 3), fill='#b34879')
    draw.text((12, top + 68), f'{first:.0f}s', font=small, fill='#34445a')
image.save(folder / 'whole-song-waveform-review.png')

windows = [(90.4, 99.9), (112.4, 115.6), (201.3, 212.8), (218.4, 221)]
image = Image.new('RGB', (1660, 1120), '#fafbfe')
draw = ImageDraw.Draw(image)
draw.text((60, 12), '문제 구간 확대 · 회색: WAV / 분홍: 보존된 음표와 수정 가사', font=font, fill='#15243a')
for panel, (first, stop) in enumerate(windows):
    top, left, right = 60 + panel * 260, 80, 1610
    center = top + 65
    width = right - left
    for column in range(width):
        a = int((first + (stop - first) * column / width) * rate)
        b = max(a + 1, int((first + (stop - first) * (column + 1) / width) * rate))
        height = min(58, float(np.max(np.abs(mono[a:b]))) * 100)
        draw.line((left + column, center - height, left + column, center + height), fill='#7892a3')
    for note in notes:
        if note['end_s'] < first or note['start_s'] > stop:
            continue
        x0 = left + max(0, note['start_s'] - first) / (stop - first) * width
        x1 = left + min(stop - first, note['end_s'] - first) / (stop - first) * width
        y = top + 220 - (note['pitch'] - 49) * 3.5
        draw.rectangle((x0, y, max(x0 + 1, x1 - 1), y + 23), fill='#ffe5f0', outline='#b34879')
        draw.text((x0 + 2, y), note['lyrics'], font=small, fill='#6c1746')
        draw.text((x0, top + 240), f"{note['start_s']:.2f}", font=small, fill='#34445a')
image.save(folder / 'problem-sections-waveform-review.png')
print('WROTE waveform QA images')
