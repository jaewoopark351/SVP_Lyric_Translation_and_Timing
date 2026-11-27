The whole-word recurrence result is positive and the phonetic-boundary result remains unverified. No production code, source file, dependency, or SVP was changed.

The exact supplied e55 Vocals WAV was processed on CPU. The full-WAV feature grid is10ms with25ms Hann windows; the center is `frame_index*.010+.0125` seconds. Three prior source-word candidate windows from the saved Echora explicit `di/en/ei` hypothesis were compared with the entire final228.1-234.447619 window. The score supplied context only and never constrained DTW.

| Template source | Audio interval | Candidate limitation | Best onset over3feature sets and2DTW penalties |
| --- | --- | --- | --- |
| Word250, line59 DNA | 215.5925-216.5725 | Compact earlier sung-hook candidate; not independently heard. | 230.3625 |
| Word10, line3 DNA prefix of DNA가 | 37.8125-38.5525 | Mixed-script prefix; different musical context. | 230.3525-230.3825 |
| Word220, line49 DNA | 178.6525-179.5525 | Very short modelD/A spans and broadN; weak letter landmarks. | 230.3525 |

All18 DNA-template comparisons select230.3525-230.3825s, close to the original note621 onset230.400s. The compact word250 path extends through231.1625-231.3125s, encompassing the first three terminal note attacks. This is reproducible acoustic recurrence evidence for a segment in that region; it does not independently establish its lyric or justify filling all five later notes.

Equal-duration neighboring nonDNA controls select different regions and have higher costs than the best recurring DNA template. The shifted-after250 control also finds a good match later231.21-232.34s and outperforms template250 in the MFCC comparisons. Repeated vowels, backing vocals, singer characteristics, and matching pitches can contribute strongly to these similarities. No similarity score is an accuracy probability.

The earlier model landmarks were transferred only to real target frames on the measured DTW path. Across templates and features their candidate N onset varies approximately230.3825-230.6225s, and A varies230.8025-231.2025s. Source220's weak modelN begins almost immediately afterD, and that defect survives transfer. These are not credible independent per-letter boundaries. No linear timing allocation, new phonetic labels, or forced syllable placement was performed.

The short template matches do not verify the long last-vowel release or ownership of notes624-625 through233.720s. Listening and pronunciation remain NOT_VERIFIED. The practical outcome is a useful coarse acoustic search candidate around230.35s, with uncertain internal boundaries and tail.

`summary.json` preserves all original source hashes, model-window provenance, score pitch context, all36template/control measurements, the top4alternative matches for each, and every actual DTW frame pair. `measurements.csv` is the compact comparison. `process-result.json` records return_code0. All625note records and all3source hashes were preserved.

| Before owner/source | Responsibility and placement | After owner/path | State/write/lifetime | Callers/compatibility/verification | Remaining responsibility and status |
| --- | --- | --- | --- | --- | --- |
| Existing source/WAV/project readers and saved model candidates | Read-only acoustic recurrence experiment | `work/dna-acoustic-recurrence-cpu-20261120/run.py`; production owners unchanged | CPU arrays and work evidence only | Existing readers; explicit source/hash, frame/path and note-preservation assertions | Cohesive experiment; NO_SPLIT_REQUIRED |
