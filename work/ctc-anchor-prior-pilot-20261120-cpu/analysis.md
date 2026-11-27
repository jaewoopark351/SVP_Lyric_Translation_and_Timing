# Cached MMS CTC timing-prior experiment

**Result: negative; do not integrate.** Both coarse-anchor bands increase missing source words from 21 to 28 on the same cached acoustic emissions. Actual sung timing remains `NOT_VERIFIED`; listening, GPU inference, production edits and SVP export were not run.

The exact supplied SVP/TXT/WAV hashes were checked before and after. WAV hash is `e55c1e4259be717ffcf2ebac4e2cdd34117ada7f44bb8555533cb8937f5890a3`. Every variant retains all 261 source identities and all 1,613 orthographic target characters. Source normalization is byte-identical to the production cache word by word.

## Algorithm and controlled comparison

`pilot.py` uses the cached `../echora-dna-benchmark-20261119-42af/mms-logprobs.npy` only. Native CTC states include blank ID 0, holds, single advances, and skips only between different nonblank target labels. The unconstrained custom NumPy Viterbi matches official TorchAudio forced alignment **exactly**: log probability `-6088.9096249333015`, zero differing label-path frames, and the same collapsed nonblank target sequence. Legal transitions, backtrace score, occupancy of every target state, and constrained-state frame bounds pass.

The source score-window request is 29.025 s. The selected cached emission starts at **absolute frame 1451, center 29.0325 s**, at 20 ms frame steps with 12.5 ms center offset. There are 10,271 selected frames from the full 11,722-frame cache. Character starts and ends use the actual selected state frames; scores are means of the original selected acoustic probabilities. Frame selections are saved in each `*-selected-state-path.npz` and in character first/last-frame fields. No observed timestamp or emission probability is overwritten or interpolated.

For each of the 131 exact-text, adjacent-context Whisper anchors, the entire **first target character state** must occupy frames centered within Whisper start ±0.75 s or ±1.0 s. The other target states remain unconstrained. These anchors are experimental priors, not trusted phonetic boundaries. The 61-anchor MMS-agreement subset was not substituted. Both full-target constrained paths are feasible.

| Same cached emissions and current strict matcher | Missing / 261 | Original unassigned notes / 625 | Compressed attacks | Path log probability |
| --- | ---: | ---: | ---: | ---: |
| Unconstrained | 21 | 35 | 66 | -6088.909625 |
| Whisper ±0.75 s | 28 | 59 | 56 | -6280.258535 |
| Whisper ±1.0 s | 28 | 62 | 57 | -6222.138709 |

All placement source-accounting, source-order, and serialized symbol-chain checks pass in memory. These structural checks and positive forced-target spans do not measure acoustic accuracy. Fewer compressed attacks here accompanies more missing words and unused notes, so it is not evidence of improvement.

The separate fresh production cache reproduces **17 missing words** with this same current matcher. It is recorded in `production-cache-reference-placement.json`, but it is not the acoustic baseline for this ablation: fresh audio cropping and slicing full-song emissions differ in input window/context and frame phase. In particular the benchmark frame centers are `.0125 + .02*k`; production centers differ by 5 ms. The orthographic normalization agrees exactly. Treat 21→28 as the controlled comparison, and 17 as the distinct production reference.

## Requested hotspots

Word indices below are zero-based source identities; note numbers are one-based original SVP array indices.

| Source token | Unconstrained cache | ±0.75 s / ±1.0 s | Interpretation |
| --- | --- | --- | --- |
| First verse, words 0–16 | All start/end times and note spans | Identical for all 17 words in both variants | No first-verse improvement. For example w0 `첫눈에`: 29.6325–30.3925, notes 1–3; w3 `됐어`: 31.6525–33.2125, notes 9–10. |
| w94 `모든` | 92.0125–92.2925, note 203 | 91.9325–92.2925, notes 201–203 in both | Moves 80 ms earlier and receives more notes, but no listening establishes correctness. |
| w93 `이`, immediately before w94 | 91.9925–92.0125, note 202 | 90.7925–90.8125 / 91.1325–91.1525, unplaced in both | Whisper's broad 90.24–91.86 word window supplies an early start prior; the joint phrase still fails. |
| Repeated w212 `모든` | 164.1125–167.9925, note 451 | Unchanged in both | This repeat has no eligible strict Whisper anchor; the long candidate window remains unresolved. |
| w258 `우연이` | 227.4525–228.1525, notes 613–615 | 222.2325–228.1525, unplaced in both | Broad Whisper 222.66–228.08 window pulls the first character 5.22 s earlier. Exact text/context does not validate its start. |
| Last w260 `DNA` | 234.3325–234.447619, p=0.0120624, unplaced | Identical in both | No eligible Whisper anchor and no repair of the ending. The earlier Echora 230.3925 candidate belongs to a separate model experiment. |

No arbitrary further band tuning was attempted. These priors do not justify a production behavior change or a corrected SVP.

## Evidence and scope

- `unconstrained-algorithm-proof.json`: official/custom equality.
- `input-and-policy.json`: exact inputs, cache digest, timing origin and constraints.
- `summary.json`: full before/after checks and placement summaries.
- `*-observations.json`: all 261 words, 591 source units and 1,613 actual target-character spans.
- `*-constraints.json`: all 131 target-state bounds and their absolute frame-center windows.
- `*-placement.json`, `*-word-differences.json`: missing identities and exact note ownership.

| Before owner and evidence | Responsibility and placement | After owner and actual path | State/write/lifetime | Callers/compatibility/validation | Remaining responsibility and judgment |
| --- | --- | --- | --- | --- | --- |
| Cached emissions, existing strict matcher, read-only source inputs | One controlled experimental CTC prior ablation and its evidence | `work/ctc-anchor-prior-pilot-20261120-cpu/pilot.py` | CPU arrays local to one process; unique work artifacts only | Existing matcher/verification API used unchanged; official CTC equivalence and full source identity checks pass | `NO_SPLIT_REQUIRED`; production policies unchanged, acoustic accuracy `NOT_VERIFIED` |
