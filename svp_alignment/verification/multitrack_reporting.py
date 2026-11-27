"""Render lane-local evidence with original global note and TXT identities."""

from .general_reporting import lyric_rows, markdown, note_rows


def _evidence(alignment, count):
    result = [dict(start_reference=None, end_reference=None,
                   start_basis='ORIGINAL_UNCONFIRMED', end_basis='ORIGINAL_UNCONFIRMED')
              for _ in range(count)]
    for index, ids in alignment['assignments'].items():
        first = alignment['syllables'][ids[0]]
        last = alignment['syllables'][ids[-1]]
        word_only = first.get('alignment_unit') == 'word'
        result[index] = dict(start_reference=first['onset'], end_reference=last['end'],
                             start_basis='MODEL_WORD_WINDOW_ONLY' if word_only else 'FRESH_CTC_CHARACTER_CANDIDATE',
                             end_basis='MODEL_WORD_WINDOW_ONLY' if word_only else 'FRESH_CTC_CHARACTER_CANDIDATE')
    return result


def build_track_report(before, after, bundle, summary, provenance):
    names = {item['track_index']: item['name'] for item in summary['vocal_tracks']}
    rows, lyrics = [], []
    for lane in bundle['lanes']:
        indices = lane['global_note_indices']
        sources = lane['source_word_indices']
        alignment = lane['alignment']
        local_before, local_after = ([items[index] for index in indices] for items in (before, after))
        local_rows = note_rows(local_before, local_after, alignment, _evidence(alignment, len(indices)))
        for local, row in enumerate(local_rows):
            global_index = indices[local]
            track = before[global_index]['track_index']
            local_word = row['word_index']
            row.update(note=global_index + 1, track_index=track, track_number=track + 1,
                       track_name=names.get(track, ''), flow_id=lane['flow_id'], lane_id=lane['lane_id'],
                       lane_note_number=local + 1, lane_word_index=local_word,
                       word_index=sources[local_word] if local_word != '' else '',
                       source_word_index=sources[local_word] if local_word != '' else '',
                       placement_policy=bundle['placement_policy'])
            owner = row['owner_note_number']
            if owner != '':
                row['owner_note_number'] = indices[owner - 1] + 1
            rows.append(row)
        local_lyrics = lyric_rows(alignment['words'], alignment, local_after, model_id=provenance['model_id'])
        for local_word, row in enumerate(local_lyrics):
            owned = alignment.get('word_spans', {}).get(local_word, [])
            tracks = sorted({local_before[index]['track_index'] for index in owned})
            if not tracks:
                tracks = sorted({note['track_index'] for note in local_before})
            row.update(word_index=sources[local_word], source_word_index=sources[local_word],
                       lane_word_index=local_word, flow_id=lane['flow_id'], lane_id=lane['lane_id'],
                       track_index=' / '.join(map(str, tracks)),
                       track_number=' / '.join(str(track + 1) for track in tracks),
                       track_name=' / '.join(names.get(track, '') for track in tracks),
                       note_numbers=' / '.join(str(indices[index] + 1) for index in owned),
                       placement_policy=bundle['placement_policy'])
            lyrics.append(row)
    rows.sort(key=lambda row: row['note'])
    report = markdown(rows, lyrics, summary, provenance)
    selection = summary['selection']
    details = ['## 보컬 트랙 선택과 성부별 대응', '',
               f"- 처리 방식: `{selection['mode']}`. 선택 트랙: "
               + ', '.join(f"{index + 1}번 {names.get(index, '')}" for index in selection['track_indices']) + '.',
               f"- TXT 원문 {summary['word_count']}단어, 성부별 대응 검사 {len(lyrics)}건. 같은 가사의 동시 성부는 의도된 원문 재사용으로 계수합니다.",
               '- 트랙·그룹 경계의 불확실한 단어는 원래 가사를 유지하고 UNKNOWN으로 남깁니다. 다른 트랙을 소유자로 하는 +·-는 생성하지 않습니다.',
               '- 트랙 간 기존 겹침과 전체 음표 시각은 보존합니다. 실제 발음·전체 청취·Studio 확인은 별도입니다.', '']
    report += '\n' + '\n'.join(details)
    return rows, lyrics, report
