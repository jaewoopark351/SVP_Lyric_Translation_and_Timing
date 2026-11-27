"""Write the fixed Counting Stars CLI bundle with its historical contract."""

from pathlib import Path

from svp_alignment.profiles.counting_stars import TARGET, NOTES, LYRICS, REPORT, UNPLACED
from svp_alignment.svp import write_svp
from svp_alignment.verification.lyrics import verify_lyrics
from svp_alignment.verification.preservation import verify_svp
from svp_alignment.verification.reporting import lyric_rows, markdown, note_rows, write_csv


NAMES = (TARGET, NOTES, LYRICS, REPORT)


def write_bundle(prepared, folder, studio_status='검증 대기.'):
    """Write one new legacy-compatible bundle; caller owns publication."""
    folder = Path(folder)
    for name in NAMES:
        if (folder / name).exists():
            raise FileExistsError(folder / name)
    folder.mkdir(parents=True, exist_ok=True)
    write_svp(folder / TARGET, prepared.updated, prepared.suffix)
    before, after = verify_svp(
        prepared.original, prepared.suffix, folder / TARGET, prepared.duration)
    placed = verify_lyrics(after, prepared.assignments, prepared.continuations,
                           prepared.syllables, prepared.words, UNPLACED)
    if placed != 515:
        raise ValueError('Counting Stars 가사 배치 수가 기존 프로필과 다릅니다.')
    rows = note_rows(before, after, prepared.assignments, prepared.continuations,
                     prepared.syllables, prepared.evidence, prepared.unknown)
    lyrics = lyric_rows(prepared.words, prepared.syllables, prepared.assignments,
                        after, prepared.unknown, UNPLACED)
    write_csv(folder / NOTES, rows)
    write_csv(folder / LYRICS, lyrics)
    report = markdown(rows, lyrics, prepared.inputs[-1], prepared.audio, UNPLACED, studio_status)
    with (folder / REPORT).open('x', encoding='utf-8') as stream:
        stream.write(report)
    return rows, lyrics, report
