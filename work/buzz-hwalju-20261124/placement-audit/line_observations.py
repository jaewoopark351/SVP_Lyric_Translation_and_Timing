"""Re-decode cached MMS emissions inside reviewed lyric-line score windows."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import torch


ROOT = Path(__file__).resolve().parents[3]
FOLDER = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from svp_alignment.alignment.general_lyrics import parse_words, syllable_evidence
from svp_alignment.audio.ctc_decoding import decode_words
from svp_alignment.audio.transcript import normalize_words
from svp_alignment.project import read_project


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def observe_line(notes, posterior, labels, phrase_index, line_index, first, stop,
                 text, source, variant="reviewed_phrase_text"):
    start_frame = max(0, int((notes[first]["start_s"] - .20) * 50))
    stop_frame = min(len(posterior), int((notes[stop - 1]["end_s"] + .20) * 50) + 1)
    offset = start_frame / 50
    words = parse_words(text)
    normalized = normalize_words(words, "MMS_FA", "kor")
    local = decode_words(posterior[start_frame:stop_frame].copy(), labels, normalized,
                         "MMS_FA", (stop_frame - start_frame) / 50)
    aligned = deepcopy(local)
    for word in aligned:
        for item in [word, *word.get("chars", []), *word.get("observed_units", [])]:
            for key in ("start", "end"):
                if item.get(key) is not None:
                    item[key] = round(item[key] + offset, 8)
    syllables = syllable_evidence(words, aligned)
    probabilities = [char["p"] for word in aligned for char in word.get("chars", [])]
    return dict(phrase_index=phrase_index, line_index=line_index, first=first,
                stop=stop, note_index_base=0, text=text, source=source, variant=variant,
                score_start_s=notes[first]["start_s"], score_end_s=notes[stop - 1]["end_s"],
                margin_s=.20, start_frame=start_frame, stop_frame=stop_frame,
                window_start_s=offset, window_end_s=stop_frame / 50,
                time_coordinate="absolute_project_seconds; audio_offset=0",
                words=words, aligned_words=aligned, syllables=syllables,
                character_mean_score=float(np.mean(probabilities)),
                geometric_character_mean_score=float(np.exp(np.mean(np.log(
                    np.maximum(probabilities, 1e-9))))),
                status="MODEL_CTC_SYLLABLE_CANDIDATES; NOT_VERIFIED",
                note_mapping="NOT_ASSIGNED")


def main():
    torch.set_num_threads(1)
    tracked = [FOLDER / name for name in ("phrases.json", "line_ranges.json",
               "mms-emissions.npy", "mms-emissions.json", "input-manifest.json")]
    hashes = {str(path): digest(path) for path in tracked}
    manifest = json.loads(tracked[-1].read_text(encoding="utf-8"))
    document = read_project(manifest["paths"][0])
    notes = document.target_notes()
    metadata = json.loads((FOLDER / "mms-emissions.json").read_text(encoding="utf-8"))
    posterior = np.load(FOLDER / "mms-emissions.npy")
    phrases = json.loads((FOLDER / "phrases.json").read_text(encoding="utf-8"))["phrases"]
    ranges = json.loads((FOLDER / "line_ranges.json").read_text(encoding="utf-8"))
    lines, alternatives = [], []
    if len(phrases) != len(ranges):
        raise ValueError("Phrase and line-range counts differ.")
    for phrase_index, (phrase, boundaries) in enumerate(zip(phrases, ranges)):
        texts = phrase["text"].splitlines()
        if (len(boundaries) != len(texts) + 1 or boundaries[0] != phrase["first"]
                or boundaries[-1] != phrase["stop"]
                or any(left >= right for left, right in zip(boundaries, boundaries[1:]))):
            raise ValueError(f"Invalid reviewed line ranges for phrase {phrase_index}.")
        for line_index, (text, first, stop) in enumerate(zip(texts, boundaries, boundaries[1:])):
            record = observe_line(notes, posterior, metadata["labels"], phrase_index,
                                  line_index, first, stop, text, phrase["source"])
            lines.append(record)
            print(phrase_index, line_index, first, stop, len(record["syllables"]),
                  round(record["character_mean_score"], 4), text, flush=True)
            if phrase_index == 6 and line_index == 0:
                alternate = text.replace("그렇게", "그런 게", 1)
                alternatives.append(observe_line(notes, posterior, metadata["labels"],
                    phrase_index, line_index, first, stop, alternate,
                    "Candidate spelling alternative; separate from reviewed final text",
                    variant="geureon_ge_alternative"))
    if hashes != {str(path): digest(path) for path in tracked}:
        raise ValueError("An input changed during this observation audit.")
    result = dict(schema=1, method="CPU forced alignment of existing cached MMS emissions",
                  original_note_count=len(notes), line_count=len(lines),
                  margin_s=.20, source_hashes=hashes, model_provenance=metadata,
                  lines=lines, alternatives=alternatives,
                  overall="NOT_VERIFIED", listening="NOT_RUN",
                  note_timing="UNCHANGED; observation generation only")
    target = Path(__file__).resolve().parent / "line-observations.json"
    with target.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, ensure_ascii=False, allow_nan=False, indent=2)
    restored = json.loads(target.read_text(encoding="utf-8"))
    assert restored["line_count"] == 48
    assert all(line["window_start_s"] <= item["onset"] < item["end"] <= line["window_end_s"]
               for line in restored["lines"] + restored["alternatives"]
               for item in line["syllables"])
    print("WROTE", target, "lines", len(lines), "alternatives", len(alternatives), flush=True)


if __name__ == "__main__":
    main()
