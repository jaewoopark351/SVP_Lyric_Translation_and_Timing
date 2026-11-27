"""Read the supplied DNA inputs and the immutable latest lyric draft."""

from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import gaussian_filter1d
from scipy.signal import find_peaks, resample_poly, stft
import soundfile as sf

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from svp_alignment.alignment.general_lyrics import read_words, syllable_evidence
from svp_alignment.project.document import SvpDocument
from svp_alignment.verification.lyrics_only import verify_lyrics_only


def csv_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        return list(csv.DictReader(stream))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main():
    out = Path(__file__).resolve().parent
    job = ROOT / 'outputs/954ab50c-49ac-4000-af47-14b4c61537ca'
    old_summary = json.loads((ROOT / 'work/korean-validation-dna-mms-20261119/final-input-summary.json').read_text(encoding='utf-8-sig'))
    source = Path(old_summary['input_path'])
    txt = source.parent / 'BTS (방탄소년단) DNA 가사.txt'
    wav = source.parent / '1_BTS (방탄소년단) DNA_(Vocals).wav'
    expected_wav_hash = 'e55c1e4259be717ffcf2ebac4e2cdd34117ada7f44bb8555533cb8937f5890a3'
    starting_wav_hash = sha256(wav)
    assert starting_wav_hash == expected_wav_hash, (wav, starting_wav_hash)
    output = next(job.glob('*.svp'))
    before, after = SvpDocument.read(source), SvpDocument.read(output)
    notes = before.target_notes()
    output_notes = after.target_notes()
    text = txt.read_text(encoding='utf-8-sig')
    words = read_words(txt)
    cache_path = ROOT / 'work/korean-validation-dna-mms-20261119/audio/result.json'
    cache = json.loads(cache_path.read_text(encoding='utf-8'))
    aligned = cache['words']
    rows = csv_rows(next(job.glob('*Note comparison.csv')))
    lyrics = csv_rows(next(job.glob('*Lyric verification.csv')))
    evidence = syllable_evidence(words, aligned, notes)
    assert len(notes) == len(rows) == len(output_notes) == 625
    assert len(words) == len(aligned) == len(lyrics) == 261
    assert verify_lyrics_only(before, after.data)
    assert all(word['source'] == span['source'] == lyric['txt_word']
               and word['word_index'] == span['word_index'] == int(lyric['word_index'])
               for word, span, lyric in zip(words, aligned, lyrics))
    parenthetical = set()
    for word in words:
        prefix = text.splitlines()[word['line'] - 1][:word['column'] - 1]
        if prefix.count('(') > prefix.count(')'):
            parenthetical.add(word['word_index'])
    line_rows = []
    for line_number, line_text in enumerate(text.splitlines(), 1):
        ids = [w['word_index'] for w in words if w['line'] == line_number]
        linked = [row for row in rows if row['word_index'] and int(row['word_index']) in ids]
        attack_ids = [sid for row in linked if row['placement_action'] != 'CONTINUE'
                      for sid in row['syllable_ids'].split()]
        line_rows.append(dict(line=line_number, text=line_text, token_count=len(ids),
                              parenthetical_token_count=sum(i in parenthetical for i in ids),
                              unplaced_words=' / '.join(words[i]['source'] for i in ids
                                                        if lyrics[i]['placement_state'] == 'UNPLACED'),
                              source_word_indices=' '.join(map(str, ids)),
                              ctc_start_s=min(aligned[i]['start'] for i in ids),
                              ctc_end_s=max(aligned[i]['end'] for i in ids),
                              note_count=len(linked), attack_syllable_count=len(attack_ids),
                              note_numbers=' '.join(row['note'] for row in linked),
                              first_note_start_s=min((float(row['new_start_s']) for row in linked), default=None),
                              last_note_end_s=max((float(row['new_end_s']) for row in linked), default=None),
                              compressed_attack_notes=sum(len(row['syllable_ids'].split()) > 1
                                                          and row['placement_action'] != 'CONTINUE' for row in linked)))
    with (out / 'line-to-notes.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(line_rows[0])); writer.writeheader(); writer.writerows(line_rows)
    missing = []
    for lyric in lyrics:
        if lyric['placement_state'] != 'UNPLACED':
            continue
        i = int(lyric['word_index']); span = aligned[i]
        near = [row for row in rows if float(row['new_end_s']) >= span['start'] - .6
                and float(row['new_start_s']) <= span['end'] + .6]
        missing.append(dict(word_index=i, source=words[i]['source'], line=words[i]['line'],
                            parenthetical=i in parenthetical, ctc_start_s=span['start'], ctc_end_s=span['end'],
                            ctc_score=span['p'], reason=lyric['reason'], source_line=text.splitlines()[words[i]['line'] - 1],
                            context=[w['source'] for w in words[max(0, i - 2):i + 3]],
                            nearby_notes=[{key: row[key] for key in ('note', 'new_start_s', 'new_end_s', 'new_lyrics', 'word_index', 'placement_action')}
                                          for row in near]))
    attack_ids = [int(sid) for row in rows if row['placement_action'] != 'CONTINUE'
                  for sid in row['syllable_ids'].split()]
    unassigned_runs, current = [], []
    for row in rows:
        if row['placement_action'] == 'UNASSIGNED_ORIGINAL':
            current.append(row)
        elif current:
            unassigned_runs.append(current); current = []
    if current:
        unassigned_runs.append(current)
    rests = [dict(after_note=i, before_note=i + 1, start_s=left['end_s'], end_s=right['start_s'],
                  duration_s=right['start_s'] - left['end_s'])
             for i, (left, right) in enumerate(zip(notes, notes[1:]), 1)
             if right['start_s'] - left['end_s'] > .35]
    broad = []
    for i, span in enumerate(aligned):
        units = span.get('observed_units', [])
        gaps = [right['start'] - left['end'] for left, right in zip(units, units[1:])]
        if span['end'] - span['start'] >= 1.5 or max(gaps, default=0.) >= .6:
            broad.append(dict(word_index=i, source=span['source'], line=span['line'], start_s=span['start'],
                              end_s=span['end'], duration_s=span['end'] - span['start'], score=span['p'],
                              max_internal_candidate_gap_s=max(gaps, default=None),
                              observed_units=units, status='UNKNOWN'))
    dna = [dict(word_index=i, source=word['source'], line=word['line'], ctc_start_s=aligned[i]['start'],
                ctc_end_s=aligned[i]['end'], ctc_score=aligned[i]['p'],
                placement=lyrics[i]['placement_state'],
                notes=[{key: row[key] for key in ('note', 'pitch', 'new_start_s', 'new_end_s', 'new_lyrics', 'placement_action', 'syllable_ids')}
                       for row in rows if row['word_index'] == str(i)])
           for i, word in enumerate(words) if 'dna' in word['source'].casefold()]

    audio, sample_rate = sf.read(wav, dtype='float32', always_2d=True)
    mono = audio.mean(axis=1)
    stereo_checks = []
    for start, end in [(29.7, 32.5), (32.9, 33.3), (42.3, 45.3), (46.9, 47.4),
                       (55.6, 56.4), (78.9, 80.6), (88.255, 89.13), (91.6, 95.7),
                       (155.3, 156.6), (163.95, 164.93), (167.5, 171.8), (216.74, 219.71),
                       (220., 222.2), (223.9, 225.4), (226., 229.9), (230.4, 232.3)]:
        window = audio[int(start * sample_rate):int(end * sample_rate)]
        left, right = window[:, 0], window[:, 1]
        rms_value = lambda x: float(np.sqrt(np.mean(x.astype('float64') ** 2)))
        levels = dict(left=rms_value(left), right=rms_value(right), mean=rms_value(window.mean(axis=1)),
                      side=rms_value((left - right) / 2))
        stereo_checks.append(dict(start_s=start, end_s=end, rms=levels,
                                  mono_vs_stronger_channel_db=float(20 * np.log10((levels['mean'] + 1e-12) / max(levels['left'], levels['right']))),
                                  channel_correlation=float(np.corrcoef(left, right)[0, 1])))
    write_json(out / 'stereo-cancellation-evidence.json', dict(wav=str(wav), sha256=starting_wav_hash, windows=stereo_checks))
    analysis_rate = sample_rate // 2
    analysis_audio = resample_poly(mono, 1, 2)
    frequency, times, spectrum = stft(analysis_audio, fs=analysis_rate, nperseg=1024,
                                    noverlap=804, boundary=None, padded=False)
    selected = (frequency >= 200) & (frequency <= 5000)
    magnitude = np.abs(spectrum[selected])
    log_magnitude = np.log1p(1000 * magnitude)
    flux = np.maximum(np.diff(log_magnitude, axis=1, prepend=log_magnitude[:, :1]), 0).mean(axis=0)
    flux = gaussian_filter1d(flux, .7)
    rms = np.sqrt(np.mean(magnitude ** 2, axis=0))
    del spectrum, magnitude, log_magnitude
    flux = flux / max(float(np.percentile(flux, 95)), 1e-9)
    peaks, _ = find_peaks(flux, distance=5, prominence=.12)
    peak_times = times[peaks]
    onset_times = np.array([note['start_s'] for note in notes])
    shifts = np.arange(-.30, .301, .01)
    sections = [('first_verse', 29.7, 42.2), ('first_rap', 42.2, 58.6),
                ('first_chorus', 58.6, 88.1), ('first_dna_hooks', 88.1, 103.6),
                ('second_verse_and_rap', 103.6, 133.9), ('second_chorus', 133.9, 162.98),
                ('second_dna_hooks', 162.98, 182.9), ('bridge', 182.9, 200.5),
                ('final_chorus', 200.5, 216.8), ('outro', 216.8, 234.44762)]
    energy_sections = []
    for name, start, end in sections + [('whole_score', notes[0]['start_s'], notes[-1]['end_s'])]:
        onsets = onset_times[(onset_times >= start) & (onset_times < end)]
        support = np.array([np.interp(onsets + shift, times, flux).mean() for shift in shifts])
        nearby = peak_times[(peak_times >= start - .3) & (peak_times <= end + .3)]
        nearest = [float(nearby[np.argmin(np.abs(nearby - onset))] - onset) for onset in onsets]
        top = np.argsort(support)[-5:][::-1]
        energy_sections.append(dict(section=name, start_s=start, end_s=end, note_count=len(onsets),
                                    best_energy_support_shift_ms=round(float(shifts[top[0]]) * 1000, 3),
                                    zero_shift_support=float(support[30]), best_support=float(support[top[0]]),
                                    top_shifts_ms=[round(float(shifts[i]) * 1000, 3) for i in top],
                                    nearest_flux_peak_delta_median_ms=round(float(np.median(nearest)) * 1000, 3),
                                    nearest_flux_peak_absolute_p90_ms=round(float(np.percentile(np.abs(nearest), 90)) * 1000, 3),
                                    limitation='Spectral flux and energy are not phonetic boundaries, syllable identity, or ground-truth timing.'))
    np.savez_compressed(out / 'waveform-energy-observations.npz', times_s=times, band_rms=rms, spectral_flux=flux,
                        note_onsets_s=onset_times, flux_peak_times_s=peak_times)
    reference_rms = float(np.percentile(rms[(times >= notes[0]['start_s']) & (times <= notes[-1]['end_s'])], 95))
    note_energy = []
    for row in rows:
        mask = (times >= float(row['new_start_s'])) & (times <= float(row['new_end_s']))
        values = rms[mask]
        relative_db = 20 * np.log10(max(float(np.max(values)) if len(values) else 0., 1e-12) / reference_rms)
        note_energy.append(dict(note=int(row['note']), start_s=float(row['new_start_s']), end_s=float(row['new_end_s']),
                                lyrics=row['new_lyrics'], action=row['placement_action'],
                                max_band_rms_db_relative_score_p95=round(float(relative_db), 3)))
    with (out / 'note-energy-evidence.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(note_energy[0])); writer.writeheader(); writer.writerows(note_energy)
    font_path = Path('C:/Windows/Fonts/malgun.ttf')
    font = ImageFont.truetype(str(font_path), 18) if font_path.exists() else ImageFont.load_default()
    small_font = ImageFont.truetype(str(font_path), 13) if font_path.exists() else font
    panels = [('Whole song: original score onsets and vocal-stem band energy', 0., 234.44762),
              ('First phrase: remaining original la notes 11-12', 29., 34.),
              ('Rap repeats: compressed or skipped source tokens', 77.5, 81.5),
              ('Long CTC word window over a score rest', 163., 169.),
              ('Last phrase: original la notes 621-625 remain', 227.5, 234.44762)]
    canvas = Image.new('RGB', (2400, 1600), 'white')
    draw = ImageDraw.Draw(canvas)
    for panel, (title, start, end) in enumerate(panels):
        left, right, top, bottom = 90, 2350, panel * 310 + 70, panel * 310 + 280
        xcoord = lambda value: left + (float(value) - start) / (end - start) * (right - left)
        ycoord = lambda value: bottom - min(float(value), 1.5) / 1.5 * (bottom - top)
        draw.text((left, top - 55), title, font=font, fill='#17202a')
        mask = (times >= start) & (times <= end)
        local_rms = rms[mask] / max(float(rms[mask].max()), 1e-9)
        stride = max(1, int(mask.sum()) // (right - left))
        local_times = times[mask][::stride]
        draw.line([(xcoord(t), ycoord(v)) for t, v in zip(local_times, local_rms[::stride])], fill='#2e77a8', width=2)
        draw.line([(xcoord(t), ycoord(v)) for t, v in zip(local_times, np.minimum(flux[mask][::stride], 2.) / 2.)], fill='#d68910', width=1)
        local_rows = [row for row in rows if start <= float(row['new_start_s']) <= end]
        for row in local_rows:
            onset = float(row['new_start_s'])
            unresolved = row['placement_action'] == 'UNASSIGNED_ORIGINAL'
            draw.line([(xcoord(onset), top), (xcoord(onset), bottom)], fill='#c62828' if unresolved else '#d0d0d0', width=2 if unresolved else 1)
            if end - start < 10:
                label = row['note'] + ':' + row['new_lyrics']
                draw.text((xcoord(onset) + 1, top - 20), label, font=small_font, fill='#c62828' if unresolved else '#333333')
        draw.line([(left, top), (left, bottom), (right, bottom)], fill='#555555', width=1)
        for tick in np.linspace(start, end, 9):
            x = xcoord(tick)
            draw.line([(x, bottom), (x, bottom + 4)], fill='#555555')
            draw.text((x - 23, bottom + 7), f'{tick:.2f}', font=small_font, fill='#333333')
    draw.text((900, 1550), 'Blue: 200-5000 Hz band RMS   Orange: spectral flux / 2   Red: unresolved note   Time: WAV seconds', font=font, fill='#333333')
    canvas.save(out / 'whole-song-waveform-review.png')

    report = dict(status='NOT_VERIFIED', latest_job=job.name,
                  inputs=[dict(path=str(path), sha256=sha256(path)) for path in (source, txt, wav)],
                  output=dict(path=str(output), sha256=sha256(output)), cache=dict(path=str(cache_path), sha256=sha256(cache_path)),
                  actual_non_lyrics_preservation=True, notes_before=len(notes), notes_after=len(output_notes),
                  onset_edits=sum(a['onset'] != b['onset'] for a, b in zip(notes, output_notes)),
                  duration_edits=sum(a['duration'] != b['duration'] for a, b in zip(notes, output_notes)),
                  tempo=before.data['time']['tempo'], track_count=len(before.data['tracks']),
                  wav=dict(sample_rate=sample_rate, frames=len(mono), channels=audio.shape[1], duration_s=len(mono) / sample_rate),
                  text_lines=len(text.splitlines()), source_tokens=len(words), source_syllable_candidates=len(evidence),
                  parenthetical_tokens=len(parenthetical),
                  actions=dict(Counter(row['placement_action'] for row in rows)),
                  reviews=dict(Counter(row['review_status'] for row in rows)),
                  placed_words=sum(row['placement_state'] == 'PLACED' for row in lyrics),
                  unplaced_words=missing,
                  duplicate_attack_syllable_ids=[sid for sid, count in Counter(attack_ids).items() if count > 1],
                  assigned_syllable_candidates=len(attack_ids),
                  compressed_attack_notes=sum(len(row['syllable_ids'].split()) > 1 and row['placement_action'] != 'CONTINUE' for row in rows),
                  unassigned_runs=[dict(first_note=run[0]['note'], last_note=run[-1]['note'],
                                        start_s=run[0]['new_start_s'], end_s=run[-1]['new_end_s'],
                                        original_lyrics=[row['old_lyrics'] for row in run],
                                        unchanged_output_lyrics=[row['new_lyrics'] for row in run]) for run in unassigned_runs],
                  broad_ctc_windows=broad, dna_contexts=dna,
                  quiet_note_candidates=[item for item in note_energy if item['max_band_rms_db_relative_score_p95'] < -25],
                  stereo_checks=stereo_checks,
                  score_rests=rests, energy_sections=energy_sections,
                  listening='NOT_RUN', studio_open='NOT_RUN', synthesis='NOT_RUN',
                  caution='No scalar CTC residual, spectral-flux alignment, score prior, or preserved source token proves actual sung phonetic correctness. Parentheses remain exact source tokens; potential backing-vocal ownership is unresolved.')
    ending_wav_hash = sha256(wav)
    assert ending_wav_hash == expected_wav_hash == starting_wav_hash
    report['exact_supplied_wav_hash_assertions'] = dict(start=starting_wav_hash, end=ending_wav_hash, expected=expected_wav_hash, result='PASS')
    write_json(out / 'whole-song-diagnosis.json', report)
    print(json.dumps(dict(report=str(out / 'whole-song-diagnosis.json'), line_csv=str(out / 'line-to-notes.csv'),
                          plot=str(out / 'whole-song-waveform-review.png'), parenthetical_tokens=len(parenthetical),
                          placed_words=report['placed_words'], unplaced=[(item['word_index'], item['source']) for item in missing],
                          compressed=report['compressed_attack_notes'], energy_sections=energy_sections), ensure_ascii=False))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
