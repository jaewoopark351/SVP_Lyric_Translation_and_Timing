Separate tail review draft published successfully through the existing correction/restoration and artifact publication APIs. This is a partial, unconfirmed candidate, not a normality or pronunciation PASS.

Job: `0aaebdf3-4c20-4906-b2e2-85df98c826e6`.

Output folder: `outputs/0aaebdf3-4c20-4906-b2e2-85df98c826e6`.

The four standard artifacts use the original source title followed by `_TAIL_REVIEW_DRAFT`; the SVP ends in `_LYRICS_FILLED.svp`. Root JobManager recovery, export, and recovery from a fresh manager all passed. The manager correctly reports `COMPLETED` as technical publication and stage `부분 초안 저장 완료`; `placement_complete=false`, `overall=NOT_VERIFIED`, and normality remains FAIL.

| Original note number | Previous candidate | New candidate | Timing |
| --- | --- | --- | --- |
| 620 | DNA, source260 | Previous source259 continuation `-` | 229.440-229.900 unchanged |
| 621 | Unassigned original `la` | Source260 DNA word start | 230.400-230.595 unchanged |
| 622 | Unassigned original `la` | Next source260 syllable `+`, part1 | 230.595-230.855 unchanged |
| 623 | Unassigned original `la` | Next source260 syllable `+`, part2 | 230.855-231.305 unchanged |
| 624 | Unassigned original `la` | Source260 A continuation candidate `-` | 231.305-231.890 unchanged |
| 625 | Unassigned original `la` | Source260 A continuation candidate `-` | 231.890-233.720 unchanged |

All six actions remain `UNKNOWN` and `NEEDS_REVIEW`; user-confirmed count is0. The original heads for source words257,258,259 were preserved, including their unresolved timing issues. The624/625 reasons explicitly state that the long actual-vowel tail and release have not been verified.

Unassigned original notes decrease28→23. Missing source words remain17, placed244/261, symbol risks0, review-required notes601, unknown notes624, unknown words260. All261source tokens remain in order in the word ledger; source order/accounting and symbol chains pass.

`agent_model_review` in the immutable review context and exported Markdown preserves native Korean two-context raw paths/hashes, Echora candidate hash, acoustic DTW evidence hash, actor=`agent`, user_confirmed=`false`, the original source job, limitations and original model provenance. No native/Echora/DTW timestamp or confidence was inserted into the MMS observations. All621original syllable-evidence records and the original MMS result JSON hash are unchanged. This job reports `analysis=CACHED`, `fresh_analysis=NOT_RUN`.

Independent leaf comparison and existing lyrics-only verification confirm all625note records/order, note IDs, onsets/durations/pitches/detune, group/reference/track/audio settings, every nonlyrics project field and SVP suffix are unchanged. The3external originals,3managed immutable inputs, prior4published artifacts, prior4draft artifacts, context, manifest and rawMMS result retained their hashes. All4new artifacts were read back and revalidated. Process return_code0; no production code, model default or dependencies changed.

Actual Studio opening, synthesis and listening were NOT_RUN. Computer use remains stopped at the user's request.

| Before owner/source | Responsibility and placement | After owner/path | State/write/lifetime | Callers/compatibility/verification | Remaining responsibility and status |
| --- | --- | --- | --- | --- | --- |
| Existing `restore_song`, `finish_tracks`, ArtifactStore and JobManager | Reversible unconfirmed review proposal and standard publication | `work/dna-tail-candidate-20261120/publish.py`; production owners unchanged | New UUID draft/context/4outputs only; old artifacts protected | Four confirmed=False edits; existing semantic/source/nonlyrics validation and fresh-manager recovery | Cohesive publication script; NO_SPLIT_REQUIRED |
