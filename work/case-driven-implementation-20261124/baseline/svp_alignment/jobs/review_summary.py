"""Describe result quality separately from job state and file publication."""

from svp_alignment.verification.placement_quality import summarize_quality


def summarize_review(job, prepared, rows, lyrics):
    provenance = getattr(prepared, 'provenance', {})
    consistency = provenance.get('observation_consistency', {})
    fresh = (job.input_summary.get('mode') == 'general'
             and not provenance.get('cache_reused'))
    summary = {
        'note_count': len(rows), 'word_count': len(lyrics),
        'unknown_notes': sum(row['assignment'] == 'UNKNOWN' for row in rows),
        'unknown_words': sum(row['status'] == 'UNKNOWN' for row in lyrics),
        'unplaced_words': sum(not row['note_numbers'] for row in lyrics),
        'parse': 'PASS', 'preservation': 'PASS', 'operation': 'lyrics_only',
        'lyrics_only_preservation': 'PASS', 'timing': 'UNCHANGED',
        'model_choice': job.input_summary['model_choice'],
        'model_id': job.input_summary['model_id'],
        'analysis': 'FRESH' if fresh else 'CACHED',
        'fresh_analysis': 'COMPLETED' if fresh else 'NOT_RUN',
        'provenance': provenance,
        'observation_consistency': consistency,
        'export_blocked': consistency.get('status') == 'BLOCKING',
        'placement_policy': job.input_summary.get('placement_policy', ''),
        'draft_revision': job.draft_revision,
        **summarize_quality(rows, lyrics),
        'listening': 'NOT_RUN', 'studio': 'NOT_RUN', 'synthesis': 'NOT_RUN',
        'overall': 'NOT_VERIFIED',
    }
    if 'selection' in job.input_summary:
        summary.update(source_word_count=job.input_summary['word_count'],
                       placement_word_count=len(lyrics),
                       selected_track_count=len(job.input_summary['selection']['track_indices']),
                       track_mode=job.input_summary['selection']['mode'])
    return summary
