"""Write the final code-review evidence after the complete suite has passed."""

from hashlib import sha256
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
FOLDER = Path(__file__).resolve().parent
raw = (FOLDER/'final_unittest_run.log').read_bytes()
log = raw.decode('utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig')
match = re.search(r'Ran (\d+) tests in ([\d.]+)s\s+OK\s*$', log)
assert match, 'Final suite has not completed successfully'
count, seconds = int(match[1]), float(match[2])
assert count == 428, count
audit = json.loads((FOLDER/'change-audit.json').read_text(encoding='utf-8'))
real = json.loads((FOLDER/'real-input-final-check.json').read_text(encoding='utf-8'))
assert audit['status'] == real['check'] == 'PASS'
result = dict(status='PASS', tests=count, baseline_tests=389, added_tests=count-389,
              seconds=seconds, command=r'.\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s tests -v',
              modified_existing=audit['modified_existing'], new_files=audit['new_code_tests_fixtures'],
              unrelated_baseline_files_changed=0, originals_unchanged=real['originals_unchanged'],
              existing_corrected_svp_unchanged=real['existing_fixed_unchanged'])
result['source_hashes'] = {name: sha256((ROOT/name).read_bytes()).hexdigest()
                           for name in result['modified_existing'] + result['new_files']}
(FOLDER/'final-validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
report = f'''활주 재발 방지 코드 수정 및 검증 — 2026-11-24

결과
프로젝트 프로덕션 코드 변경 완료. 전체 {count}개 테스트 PASS({seconds:.3f}초), 기존 389개에서 39개 추가.
기존 입력 3개와 작업 시작 시점의 교정 SVP는 변경하지 않았다. 이 작업의 새 추론 두 건은 모두 모순 관측 때문에 저장 보류됐으며 새 결과 SVP를 공개하지 않았다.

원인과 수정
1. 제공 TXT는 실제 전곡의 일부 구절이 빠지고 2절 대신 1절이 반복됐다. 전체 WAV에 이 가사를 강제 정렬하면 관측이 다른 구절과 간주까지 늘어날 수 있다.
2. 기존 _attack_cost는 내부 음절 오차 비용을 min(4., distance/.18)로 제한했다. 몇 초의 오차도 후보에서 배제되지 않아 '끝이'의 '이'가 관측보다 5.1975초 이른 음표 시작에 배치됐다(음표 구간과의 간격은 3.0275초).
3. general_matching.py는 관측된 내부 음절의 허용 범위를 넘는 후보를 배제한다. 적합한 전체 대응이 없으면 단어 전체를 보류하고 원문과 다음 단어의 경계를 보존한다. 단일 음표 안에서 실제로 발음되는 '그런'·'거친'의 복수 음절 대응은 유지한다.
4. 독립 검사 observation_consistency.py는 배정 음절의 관측 시작이 원래 음표 구간에서 0.55초 넘게 벗어나면 BLOCKING으로 판정한다. 원문상 연속한 두 단어 이상의 시작이 3초 이상인 악보 내부 쉼의 양쪽 경계에서 0.55초 넘게 떨어져 있으면 미배치 단어도 검사해 BLOCKING으로 판정한다.
5. 검사 결과는 초안·보고서·GUI에 기록된다. 저장 보류 중에도 표·교정·미리듣기를 유지한다. 일반 저장과 ArtifactStore 직접 공개는 저장된 원시 근거와 원본 입력에서 다시 계산한다. 요약 PASS 조작이나 context 제거로 우회할 수 없다.
6. 같은 가사를 공유하는 parallel flow의 쉼은 선택 음표 합집합으로 한 번 검사하고, 배정 음절 검사는 실제 소유 lane에서 수행한다. 한 성부만 쉬는 정상 구간은 공통 WAV만으로 차단하지 않는다.

실제 입력 새 추론
- 원래 TXT: 작업 e62985e8-a953-4e7e-8c90-501e1d9e76ad. MMS 새 CUDA 추론, 캐시 재사용 false. 156.660–189.510초 악보 쉼에 '테니 누군가 앞서 달린' 관측이 들어갔다. BLOCKING, REVIEW_READY, 공개 결과 없음. 새 matcher에서 배정 음절의 0.55초 초과 구간 이탈은 0건이다.
- 전곡 TXT: 작업 880276e9-54dc-4457-86fe-bb1d04365905. MMS 새 CUDA 추론, 캐시 재사용 false. 모델이 '지켜 봐'를 같은 쉼의 178.7375/180.3975초에 대응했다. BLOCKING, REVIEW_READY, 공개 결과 없음. 전체 TXT가 있어도 모델 오정렬이 남을 수 있어 보류하는 동작을 확인했다.
- 두 작업을 새 JobManager로 복원하고 저장을 다시 요청해 같은 보류 결과를 확인했다. 이 복원 확인에서는 align_words를 호출하면 실패하도록 검사했다.
- 정상 DNA 2개·Run Boy Run 8개 저장 사례, 화음·독립·순차 성부, 정상 부분 초안 저장, 실제 복수 음절 배치, 수동 확인, 구 v1 초안 복원은 회귀 검사로 확인했다.

책임 경계 검토
기준 루트: C:\\Vtuber_Souorce_Code\\SVP_Lyric_Translation_and_Timing
모든 아래 경로는 위 루트 기준 실제 경로다. 프로덕션 파일 이동·이전 경로 삭제·새 패키지 폴더 생성·의존성 변경·커밋·푸시는 없다. 작업 증거만 work/buzz-code-fix-20261124에 추가했다.

| 변경 전 담당자와 소스 근거 | 책임과 배치 | 변경 후 담당자와 실제 경로 | 상태·쓰기·수명 이전 | 호출자·호환성·검증 | 남은 책임과 판정 |
| general_matching.py의 head/group/layout 및 lyric_symbols 위임 | 연속 원문과 음표의 대응 선택 | svp_alignment/alignment/general_matching.py | 순수 대응 계산, 원시 관측·음표 쓰기 없음 | general_pipeline/multitrack 호출, word_note_groups_v1와 반환 형식 보존, 실제 실패와 복수 음절 회귀 8개 | 내부 후보 계산은 같은 소유 정책. NO_SPLIT_REQUIRED |
| 기존 verification은 원문·기호·보존을 확인했으나 관측 모순은 확인하지 않음 | 별도의 관측-악보 일관성 정책 | 신규 svp_alignment/verification/observation_consistency.py | 상태·모델·파일 자원 없음, 입력 변경 없음 | 단일/다중 트랙 pipeline 및 job_result 호출, 17개 집중 검사 | 대응 탐색과 공개 수명은 소유하지 않음. COMPLETE |
| GUI/보고서에 새 판정의 설명이 필요 | 일관된 저장 보류 설명의 표현 | 신규 svp_alignment/verification/observation_reporting.py | 변경 가능한 상태 없음 | ui/presentation.py, verification/general_reporting.py, verification/job_result.py에서 위임 호출 | 판정은 observation_consistency가 소유. COMPLETE |
| general_pipeline.py와 multitrack_pipeline.py가 준비 결과 조립을 담당 | 기존 결과 조립에 검증 결과 포함 | svp_alignment/general_pipeline.py, svp_alignment/multitrack_pipeline.py | 기존 준비 객체·context 생성 수명 보존 | 일반 prepare/restore, 트랙 prepare/restore, context schema1/2와 공개 API 보존 | 정책 구현은 독립 검증 담당자에 위임. NO_SPLIT_REQUIRED |
| verification/job_result.py의 저장 의미 검증 | 신뢰된 원본·context로 공개 가능성 재평가 | svp_alignment/verification/job_result.py | 파일 읽기만, 원시 근거와 해시 계약 보존 | ArtifactStore와 JobManager 호출, optional for_publication=False로 기존 읽기 호환 | 음향 추론·공개 트랜잭션은 소유하지 않음. NO_SPLIT_REQUIRED |
| jobs/artifacts.py의 불변 초안·검증·원자 공개 | 공개 전 도메인 검증을 위임 | svp_alignment/jobs/artifacts.py | 기존 저장/스테이징/rename/오류 정리 소유 유지 | 직접 publish도 검사, 구 context 비교는 재계산 가능한 assessment 키만 제외, 나머지 원시 근거·edits·identity 완전 비교 | 판정은 검증 담당자에 위임. NO_SPLIT_REQUIRED |
| jobs/manager.py의 상태/취소/복원과 review_summary.py의 요약 | BLOCKING을 편집 가능한 REVIEW_READY로 유지, 요약 제공 | svp_alignment/jobs/manager.py, svp_alignment/jobs/review_summary.py | 기존 잠금·revision·취소·manifest 수명 유지 | run/correct/recover/export 검사, 완료 결과 읽기는 기존대로, 정상 부분 초안 저장 회귀 | 검증과 저장은 기존 담당자에 위임. NO_SPLIT_REQUIRED |
| ui/callbacks.py와 ui/presentation.py의 이벤트·표현 | 저장 보류 버튼/설명과 검토 기능 제공 | svp_alignment/ui/callbacks.py, svp_alignment/ui/presentation.py | 기존 세션·출력 개수19·교정/미리듣기 계약 유지 | UI 회귀 4개, 판정/설명 구현은 검증 담당자에 위임 | 별도 정책·자원 소유 없음. NO_SPLIT_REQUIRED |
| general_reporting.py의 기존 보고서, README 사용법 | 새 검증 결과와 저장 보류 사용법 | svp_alignment/verification/general_reporting.py, README.md | 보고서 조립과 문서 외 상태 변경 없음 | 공통 markdown_lines 호출로 단일/다중 트랙 보고서 호환 | 새 독립 책임 없음. NO_SPLIT_REQUIRED |

검증 근거
- final_unittest_run.log 및 final-validation.json: 전체 테스트 결과와 최종 코드 해시.
- change-audit.json 및 code-fix.diff: 작업 전 134개 파일 중 11개 관련 파일 변경, 123개 그대로, 무관한 기존 파일 변경 0개. 새 프로덕션 모듈 2개·테스트 4개·fixture 2개.
- real-input-validation.json: 새 추론과 원본 해시. 최초 시험의 전곡 TXT 자동 통과 예상은 실제 모델 모순으로 충족되지 않았고, 최종 기대 계약은 모순 결과 저장 차단으로 검증했다.
- real-input-final-check.json: 두 새 추론 결과의 복원·보류와 원본/기존 교정 SVP 해시 보존 PASS.
- observation-review.txt 및 ../buzz-hwalju-20261124/matching-responsibilities.txt: 별도 담당자의 정책·책임 검토.
- git diff --check PASS. general_lyrics.py의 기존 CRLF 경고는 이 작업의 변경 대상이 아니다.

한계와 앱 실행
관측 시작과 악보의 모순을 검출하는 방어이며 가사 누락·철자·발음·지속음 종료를 모두 판정하지 않는다. 모델 관측은 정답이 아니며 충분한 증거가 없으면 UNKNOWN/보류로 남긴다. 관측이 단어 범위뿐인 내부 음절에는 시각을 만들어 넣지 않는다. ±0.55초 및 압축 내부 음절의 0.18초 여유는 보수적 기준이므로 실제 긴 자음 선행 발음은 검토가 필요하다.
이 코드 작업의 새 GUI 브라우저 조작·Studio 열기·합성 재생: NOT_RUN. 새 공개 SVP가 없고 GUI는 자동 콜백/작업 통합 검사로 검증했다. 기존 교정 SVP의 앞선 열기 검증은 해당 결과의 기존 보고서에 별도로 남아 있다. 실제 가창 전체 판정: NOT_VERIFIED.
'''
(FOLDER/'code-fix-review.txt').write_text(report, encoding='utf-8')
print(f'PASS: {count} tests; final-validation.json and code-fix-review.txt written.')
