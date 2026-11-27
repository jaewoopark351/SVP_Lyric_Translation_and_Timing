Independent native-model tail review draft published successfully. Job `0b25462f-2205-4913-8bf5-a7da7aa51b92`; four standard artifacts are under `outputs/0b25462f-2205-4913-8bf5-a7da7aa51b92`. The SVP uses `_TAIL_NATIVE_REVIEW_DRAFT_LYRICS_FILLED.svp`.

The candidate was rebuilt from the immutable original MMS job822baseline. Its note choices were derived independently from the primary native Korean fair-context CTC observations, using nearest original onset over all625notes:

| Source260 candidate | Measured primary native onset | Nearest original note | Original onset | Difference |
| --- | --- | --- | --- | --- |
| D | 230.3725 | 621 | 230.400 | 27.5ms |
| N | 230.5725 | 622 | 230.595 | 22.5ms |
| First part of A diphthong | 230.8525 | 623 | 230.855 | 2.5ms |

The second native context agrees on D/A onset but shifts N100ms earlier. The A candidate has low model scores; its diphthong includes a later measured231.0125 onset. Neither model context proves phonetic correctness. All edits use confirmed=False and remain UNKNOWN/NEEDS_REVIEW.

A fresh CPU recurrence probe used exact WAV features and only original-score three-note runs228-230,478-480,575-577. It consumed no model-produced template spans or phonetic labels. Across three feature sets and two DTW penalties the melodic templates match the ending around230.41-230.50s. Shifted controls and all alternative paths are retained in `score-dtw-summary.json`. This is a melodic recurrence diagnostic, not a lexical or letter-boundary proof, and it did not choose the specific word/part note assignments.

Existing correction APIs move source260 DNA from note620 to621-625, with next parts on622/623. Note620 becomes a continuation candidate for source259. Notes624/625 remain unverified A sustain candidates. The original heads for257/258/259 and all note times are unchanged. Only the six620-625actions changed.

Publication and fresh-root-JobManager recovery passed. Unassigned original notes28→23, missing words remain17, placed244/261, symbol risks0, user-confirmed0. The result is explicitly a PARTIAL_REVIEW_DRAFT with normalityFAIL and overallNOT_VERIFIED. The four artifacts contain `agent_model_review`, native evidence hashes, the deterministic derivation, ambiguities and source preservation. The prior experimental0aa job/artifacts remain unchanged and are not used to derive this proposal.

All625note records/order/IDs/onsets/durations/pitches/detune and every nonlyrics project field/suffix passed independent leaf comparison and existing validators. All261TXT tokens remain in source order/accounting. All621original MMS syllable-evidence records and the raw MMS result are unchanged. External3inputs, managed3inputs, original822artifacts and prior0aaartifacts/context/manifest preserved their hashes. All4new artifacts and review context were read back and validated. Process return_code0; CACHED/fresh_analysisNOT_RUN.

No production code, model default, dependencies or original input was changed. Listening, synthesis and Studio opening remain NOT_RUN. No further trials were run after publication.

| Before owner/source | Responsibility and placement | After owner/path | State/write/lifetime | Callers/compatibility/verification | Remaining responsibility and status |
| --- | --- | --- | --- | --- | --- |
| Native saved raw observations, original score/WAV, existing review/publication APIs | Independent derivation and reversible review publication | Work scripts in this folder; production owners unchanged | CPU recurrence sidecar, new UUID draft/context/4outputs only | Existing correction, semantic/source/preservation validation and root recovery; source and old artifacts hash protected | Cohesive evidence/publication orchestration; NO_SPLIT_REQUIRED |
