Localized MMS decoding did not produce a complete or verified repair. This is a CPU-only controlled experiment; no production code or SVP was written.

The full-WAV posterior is bound to the exact supplied e55 WAV by the saved benchmark input/inference manifests. Its SHA256 is `1fc499bcb4e08a5064a60552a850bfafae8af063197f045084bd2f7c693d0c49`, shape11722x28 float32. The current `normalize_words(..., MMS_FA, auto)` tokens exactly match fresh GUI production tokens. Original frame centers and source word identities are retained. The process returned0; all source hashes and all original note records were unchanged.

| Controlled measurement | Full-transcript path | Five localized primary paths |
| --- | --- | --- |
| Placed words | 240/261 | 242/261 |
| Missing words | 21 | 19 |
| Compressed attack notes | 66 | 62 |
| Unassigned original notes | 35 | 34 |

The fresh GUI result is244/261,52compressed,28unassigned. It was inferred after waveform cropping at29.025s, so its frame grid/context differs from this full-WAV posterior. It is retained separately, not treated as the control for segmentation alone.

| Hotspot, original TXT lines | Local baseline missing | Primary localized missing | Candidate limitation |
| --- | --- | --- | --- |
| 1-2 | 0 | 0 | Identical observations under tested bounds; notes11-12 remain unassigned. |
| 23-24 | 1 | 0 | DNA95.8125-96.1525, meanCTC.008895, compressed onto notes215-216. Earlier start90.0 drops source93. |
| 26-29 | 6 | 2 | Source I/want placement recovers, but I-I110 drops and real113 remains missing. Multiple low-score English words persist. |
| 47-48 | 3 | 0 | DNA170.4125-170.5725, meanCTC.003878, all3parts compressed onto note464. Later end174.8 dropsDNA again. |
| 66 | 1 | 1 | DNA234.3325-234.447619 at WAV edge remains unplaced; notes621-625 stay unassigned. |

Trimming the final window to the original score tail233.72s or233.9s places DNA229.3325-229.3925 entirely on note620; the five later notes still remain unused. Its meanCTC increases to.234896. Thus higher CTC score and complete lexical coverage do not verify correct acoustic alignment.

Reinserting all five primary local paths into a global strict match recovers source indices103,106,111,216 but newly loses92,110. The local improvement does not compose into a safe whole-song repair. No localized path is promoted as verified or delivered.

`summary.json` retains all word/part times, original note numbers, all sensitivity variants, low-score/edge diagnostics and source accounting checks. `*-observations.json` preserves every CTC character and normalized source range. Listening and phonetic accuracy are NOT_VERIFIED.

| Before owner/source | Responsibility and placement | After owner/path | State/write/lifetime | Callers/compatibility/verification | Remaining responsibility and status |
| --- | --- | --- | --- | --- | --- |
| Existing audio decoding, lyric matching and source verification modules | Read-only controlled experiment reusing existing policies | `work/dna-localized-mms-cpu-20261120/run.py`; production owners unchanged | Local CPU arrays and work evidence only; no new shared state | Existing `decode_words`, `rebase_ctc_observations`, `match_words_to_notes`, `verify_placement`; all executed | Cohesive experimental orchestration; NO_SPLIT_REQUIRED |
