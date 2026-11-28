"""Describe measured correspondence conflicts without treating models as truth."""


def blocking_message(result):
    """Describe an unresolved observation warning without withholding a draft."""
    if not isinstance(result, dict) or result.get('status') != 'BLOCKING':
        return ''
    issues = result.get('blocking_issues', [])
    lines = ['가사와 음원·악보의 대응에 큰 불일치가 있는 검토용 초안입니다.',
             '경고와 미확정 항목을 유지한 채 저장·다운로드할 수 있습니다. '
             '저장 완료는 가사 대응 또는 실제 가창의 확인을 뜻하지 않습니다.',
             'TXT에 전곡 가사와 후렴 반복이 포함됐는지, WAV와 SVP가 같은 곡·구간인지 확인하세요. '
             '표와 원본 보컬을 검토해 잘못된 대응을 교정할 수 있습니다.']
    for item in issues[:5]:
        source = str(item.get('source', '')).replace('\n', ' ')
        if item.get('code') == 'SYLLABLE_OUTSIDE_NOTE':
            lines.append(f"- 음표 {item['note_index'] + 1}, {source}: 음절 관측이 음표 구간에서 "
                         f"{item['gap_s']:.3f}초 벗어났습니다.")
        elif item.get('code') == 'WORD_HEADS_IN_SCORE_REST':
            source = ' '.join(item.get('sources', []))
            lines.append(f"- {item['interval_start_s']:.3f}–{item['interval_end_s']:.3f}초 악보 쉼에 "
                         f"연속된 원문 단어 관측이 있습니다: {source}.")
    lines.append('모델 관측은 실제 가창의 정답이 아니므로 가사를 자동으로 추가하거나 음표를 이동하지 않습니다.')
    return '\n'.join(lines)


def markdown_lines(result):
    if not isinstance(result, dict) or not result.get('policy'):
        return []
    diagnostics = result.get('diagnostics', {})
    lines = ['', '## 발음 관측과 악보의 일관성', '',
             f"- 검사 정책: `{result['policy']}`. 상태: `{result.get('status', 'NOT_ASSESSED')}`.",
             f"- 배정 음절의 음표 구간 이탈: {diagnostics.get('unconfirmed_outside_note_count', 0)}건, "
             f"내부 쉼의 연속 단어 관측: {diagnostics.get('interior_rest_run_count', 0)}구간."]
    if result.get('status') == 'BLOCKING':
        lines.extend(['', '```text', blocking_message(result).replace('```', "'''"), '```'])
    else:
        lines.append('- 이 검사 통과는 가사 누락·실제 발음·지속음 종료·합성 품질의 확인이 아닙니다.')
    return lines + ['']


def recovery_message(provenance):
    recovery = provenance.get('score_recovery', {})
    count = recovery.get('accepted_count', 0)
    parts = []
    if count:
        parts.append(f'발음 관측이 어긋난 {count}개 구절을 원래 보컬 구간에서 다시 분석해 복구했습니다. '
                     'TXT 원문과 주변 구절의 대응을 유지해 채택한 자동 후보이며, 실제 가창은 청취 확인이 필요합니다.')
    errors = sum(item.get('status') == 'ERROR' for item in recovery.get('attempts', []))
    if errors:
        parts.append(f'추가 국소 재관측 {errors}건을 완료하지 못해 해당 구절의 기존 관측을 유지했습니다. '
                     '자동 복구하지 못한 구절은 검토가 필요합니다.')
    return ' '.join(parts)


def repeat_message(provenance):
    copies = (provenance.get('stanza_repeats') or {}).get('insertions', [])
    if not copies:
        return ''
    ranges = ', '.join(f"TXT {item['first_line']}–{item['last_line']}행 ({item['start_s']:.2f}초)"
                       for item in copies)
    return f'WAV에서 후렴 반복 {len(copies)}회를 추가로 찾아 배치했습니다. {ranges}.'


def performed_section_message(sections):
    text = (f"원본 TXT {sections['original_word_count']}단어 중 음원 대조로 "
            f"{sections['selected_word_count']}단어 선택 · {sections['excluded_word_count']}단어 제외")
    if sections['excluded_lines']:
        text += " (원본 TXT 행 " + ", ".join(map(str, sections['excluded_lines'])) + ")"
    return text


def recovery_markdown_lines(provenance):
    recovery = provenance.get('score_recovery')
    if not recovery:
        return []
    return ['', '## 악보 범위의 국소 재관측', '',
            f"- 정책: `{recovery['policy']}`, 상태: `{recovery['status']}`, "
            f"채택 구절: {recovery.get('accepted_count', 0)}개.",
            '- ' + (recovery_message(provenance) or '국소 재관측으로 채택한 변경이 없습니다.'),
            '- 원래 전체 관측과 국소 관측·요청의 경로·해시·채택 근거는 아래 분석 이력에 기록합니다. '
            'CTC 문자 점수는 발음 정확도의 확률이 아닙니다.', '']
