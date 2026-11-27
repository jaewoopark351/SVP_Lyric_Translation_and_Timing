"""Record observed final verification and format the delivered review report."""

from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from svp_alignment.verification.preservation import file_hash

folder = Path(__file__).resolve().parent
output = ROOT / 'outputs/buzz-hwalju-20261124'
path = output / '검증_데이터.json'
data = json.loads(path.read_text(encoding='utf-8'))
assert file_hash(data['svp_path']) == data['svp_sha256']
assert [file_hash(p) for p in data['input_paths']] == data['input_sha256']
data.update(studio_open='PASS',
            studio_open_evidence='Synthesizer V Studio 2 Pro: FIXED.svp title visible, linked WAV loaded, Korean notes visible, no load error. File was opened without saving or assigning a singer.',
            waveform_visual_review='PASS: full 0-248.91s envelope and four detailed problem sections inspected',
            independent_file_and_source_audit='PASS: recursive JSON comparison, 477 unique notes, 424 source syllables, 55 sustain chains, exact input hashes',
            file_verification='PASS', continuation_symbol_synthesis='NOT_RUN')
path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2), encoding='utf-8')

lines = [
    '버즈(Buzz) - 활주 (Opening) 나루토 여자 커버 — 수정 및 검증 보고',
    '작업일: 2026-11-24 (Asia/Seoul)', '',
    '결과: 원본 477음표에 전곡 48행·424음절을 배치했다. 변경은 lyrics 453개뿐이다.',
    '원본의 onset, duration, pitch, detune, UUID, 배열 순서, 그룹 참조, 오프셋, 템포, 박자, 트랙·오디오·음성 설정과 다른 모든 필드는 동일하다.',
    '파일 검증: PASS. Synthesizer V Studio 2 Pro 실제 열기: PASS.',
    '가창·합성 청취 검증: NOT_VERIFIED. 원본에 가수가 지정돼 있지 않아 음성 합성과 실제 청취는 NOT_RUN이다.', '',
    '문제와 수정',
    '제공 TXT는 109단어·247음절이며 앞 구절을 그대로 반복한다. WAV에는 다른 후렴, 2절, 브리지가 있어 이 TXT를 전곡에 강제 정렬하면 중반부터 단어가 수십 초로 늘어난다.',
    '기존 동일 입력 결과의 23.66초·19.8초 단어 구간과 5.1975초 빠른 내부 음절 배치를 확인했다.',
    '전체 WAV의 로컬 ASR로 가창 구성을 확인하고, 원본 TXT가 적용되는 구절은 그 표기를 유지했다. TXT에 없는 가창은 별도의 전곡가사 파일로 보완했다. 원본 TXT는 수정하지 않았다.',
    '48개 악보 행 경계 안에서 MMS 문자·음절 관측을 다시 계산했다. 의심 구간은 로컬 Qwen 정렬과 자음/모음 관측을 비교했다.',
    '원본 반복 후렴의 이동량과 독립 음향 상관 이동량 차이는 6–13ms였다. 음표 타이밍은 안정적이어서 모든 onset과 duration을 보존했다.',
    '기존 음표에 두 음절이 필요한 곳은 zero-based note239의 “그런”, note408의 “거친”이다. 원본 evenSyllableDuration=True를 보존했다. 해당 음표의 실제 합성 내부 발음 경계는 UNKNOWN이다.',
    '“나는”은 note209/211, 브리지의 마지막 두 음절은 note395/396에 배치했다. 여러 음표로 이어지는 음절은 55개 지속음(-)으로 처리했다.', '',
    '검사 결과',
    '- 원본과 결과 JSON 파싱 및 저장 후 재파싱: PASS',
    '- 전체 프로젝트 lyrics 외 재귀 비교: PASS',
    '- 477개 음표 ID·개수·멜로디·순서·시작·길이 보존: PASS',
    '- 복원 전곡가사 ↔ 음절 source 범위 ↔ 출력 SVP 순서·반복·누락: PASS (424음절)',
    '- 원문 la, 빈 가사, UNKNOWN 문자열 잔존: 없음',
    '- 지속음 소유·행 시작·0.45초 이상 쉼을 넘는 연결: PASS',
    '- 기존 겹침 증가, 새 겹침, 0 이하 duration: 없음',
    '- 원본 세 파일 SHA-256 작업 전후: 동일',
    '- 절대 오디오 참조 및 실제 WAV 파일 존재: PASS; 출력 위치에서도 같은 파일을 참조',
    '- WAV 전체 파형(첫 발음 이전·간주·마지막 발음 이후 포함) 및 문제 구간 확대 시각 검토: 완료',
    '- Studio Pro 실제 파일 열기: PASS; 제목·한글 음표·연결 오디오 로드 확인',
    '- Studio 가수 지정·음성 합성·실제 청취: NOT_RUN', '',
    '타이밍 관측의 한계',
    'CTC 문자 종료는 실제 지속 모음 종료가 아니다. 실제 발음 종료와 합성 발음은 UNKNOWN으로 남겼다. 음표 duration을 CTC 종료에 맞춰 자르지 않았다.',
    '검토 기준은 모델의 모음 후보와 음표 시작(복수 음절은 원본의 균등 분배 추정값) 차이 0.200초다. 아래는 정답에 대한 오차가 아니라 모델 관측과의 차이이며, 모델 간 불일치·긴 자음·장음/글라이드·낮은 문자 점수가 포함된다.',
    f"모음 후보 차이 평균 절댓값 {data['ctc_vowel_delta_mean_s']:.4f}초, 최대 {data['ctc_vowel_delta_max_s']:.4f}초. 0.200초 초과 {len(data['ctc_vowel_delta_over_200ms'])}음절.",
    '미확정 구간 (zero-based note, 음표 시작, 음절, 모델 모음 후보 차이, 상태):',
]
for row in data['ctc_vowel_delta_over_200ms']:
    lines.append(f"  {row['note_index_zero_based']} | {row['note_start_s']:.3f}s | {row['syllable']} | {row['vowel_delta_s']:+.4f}s | UNKNOWN")
lines += [
    'note211은 Qwen 시작96.860초와 음표96.830초가 근접하고, note395는 Qwen209.390초와 음표209.445초가 근접한다. MMS와의 큰 차이만으로 음표를 이동하지 않았다.',
    '424음절의 실제 가창 정확도를 수치 인증하지 않는다. 자동 관측과 파일 검사 성공은 청취 검증을 대신하지 않는다.', '',
    '입력과 보존',
]
for source, digest in zip(data['input_paths'], data['input_sha256']):
    lines.extend([source, '  SHA-256: ' + digest])
lines += [
    '출력 SVP SHA-256: ' + data['svp_sha256'],
    'WAV 길이 248.910초, 악보 음표 범위 2.295–244.465초, 프로젝트 120 BPM/4분의4박자. 오디오 메타데이터 BPM 후보는 변경하지 않았다.', '',
    '자료와 재현',
    '음표_비교.csv: 원본 음표 ID와 수정 전후 가사/타이밍/음높이 및 지속음 소유.',
    '가사_음절_대응.csv: 424음절의 원문 범위·모델 관측·출력 note 및 UNKNOWN.',
    '활주_음원기준_전곡가사.txt: 실제 음원의 구성에 대응한 별도 전곡가사.',
    '검증_데이터.json: 기계 판독 가능한 최종 검사 상태.',
    '재현·원시 관측: ' + str(folder),
    '전체 파형: ' + str(folder / 'whole-song-waveform-review.png'),
    '문제 구간 파형: ' + str(folder / 'problem-sections-waveform-review.png'),
    '가사 표기 교차 참고(가창은 제공 WAV가 기준): https://music.bugs.co.kr/track/31790546 / https://www.akbobada.com/musicDetail.html?musicID=14671', '',
    '코드·구조 검토',
    '프로덕션 코드와 기존 사용자 변경은 보존했다. 기존 입력·SVP 포맷·음향 모델/자원 수명·음절 관측 담당자를 재사용했다.',
    '새 작업 코드는 work 안에서 관측 생성, 순수 음절 배치, 결과 게시, 보고 및 파형 검토로 분리했다. 기존 공개 API·설정·실패/정리 계약 변경 없음. 구조 판정 NO_SPLIT_REQUIRED/COMPLETE.',
    '저장 파일·원문 복원·독립 비교는 위의 실제 검사를 수행했다. 프로덕션 변경이 없어 저장소 전체 테스트 재실행은 NOT_RUN이다.',
]
with (output / '검증_보고서.txt').open('x', encoding='utf-8') as stream:
    stream.write('\n'.join(lines) + '\n')
print('FINAL', data['file_verification'], 'STUDIO', data['studio_open'], 'SHA256', data['svp_sha256'])
