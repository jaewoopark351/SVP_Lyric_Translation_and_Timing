# 사례 기반 가사 보완·저장 구현 — 변경 전 책임 검토

기준 루트: `C:\Vtuber_Souorce_Code\SVP_Lyric_Translation_and_Timing`.
변경 전 상태는 `baseline_manifest.json`과 `baseline/`에 보존했다. 원본 세 파일과 기존 결과는 읽기 전용이다.
AGENTS.md, 프로젝트 SKILL, docs/lyrics-placement-improvement-plan.md §9, gradio-gui-plan.md, korean-alignment.md, korean-placement-timing-fix.md, dna-end-to-end-validation.md를 검토했다.

| 변경 전 담당자와 소스 근거 | 책임과 배치 | 변경 후 담당자와 실제 경로 | 상태·쓰기·수명 이전 | 호출자·호환성·검증 | 남은 책임과 판정 |
| --- | --- | --- | --- | --- | --- |
| audio/alignment.py의 기존 모델 worker와 HEAVY provenance | 전곡 인식문과 원시 증거의 획득·검사 | 새 `svp_alignment/audio/lyrics_recognition.py` | 모델 수명은 기존 worker 유지. 인식용 작업 폴더만 위임받음 | 기존 align_words API 유지, offset 중복 적용 금지·취소·원시 증거 테스트 | 음향 관측만 소유. 구현 후 판정 |
| 수동 phrases.json/전곡 TXT와 원본 TXT의 대조 | 인식 순서에 원문 철자를 참조한 후보 제안 | 새 `svp_alignment/alignment/lyrics_reconciliation.py` | 변경 가능한 전역 상태·파일 쓰기 없음 | 반복·누락·낮은 지지·다른 곡 반례. 곡명/가사/음표번호 하드코딩 금지 | 순수 후보 정책만 소유. 구현 후 판정 |
| `jobs/lyrics_preparation.py`의 `_sessions`, reset/edit/prepare/accept/resolve | 세션별 후보 선택·세대 무효화와 인식→화해→확정 커밋 조합 | 기존 `svp_alignment/jobs/lyrics_preparation.py`의 `LyricsPreparationStore` | lock/generation과 현재 입력 fingerprint 비교·취소 후 활성화 순서는 서비스에 유지. 파일 생성은 새 담당자에 위임 | 공개 prepare/accept/resolve/reset/edit, recognizer 주입, root/storage 및 테스트의 `_inputs` 호출 기점 유지. edit/취소 경쟁 회귀 보존. 새 프로세스의 test_lyrics_preparation 13개와 artifact 4개 PASS | COMPLETE — 세션·진행 조합만 유지. 기존 일반 작업 검사→실행→게시→복구 검증 포함 |
| `jobs/lyrics_preparation.py`의 `_guard`, `_write_json` 및 prepare/accept 내부 mkdir·TXT/JSON 쓰기·fsync·sidecar 생성 | 준비/확정 artifact의 경로·불변 바이트·저장 출처·읽기 재검증 | 새 `svp_alignment/jobs/lyrics_preparation_artifacts.py`의 `LyricsPreparationArtifacts` | 경로 레이아웃과 exclusive write/fsync, preparation.json·accepted-UUID/lyrics.txt·review.json 생성 주체를 새 타입으로 이동. 기존 artifact는 이동/삭제하지 않음 | service→artifacts→verification 의존 방향. 기존 work/lyrics-preparation/ 레이아웃·v1 metadata·반복 확정·원본 보존 유지. fsync 실패·확정 직후 취소에서 이전 선택과 미활성 artifact 보존, 경로 변조 거부 4개 PASS | COMPLETE — 파일 영속화의 독립 책임 분리. 확인된 가사만 서비스가 활성화 |
| 입력 검사에는 보완 TXT 선행 원본의 기록이 없음 | 확정 TXT 출처·해시 재검증 | 새 `svp_alignment/verification/lyrics_review.py`; jobs/processing.py에서 호출 | 쓰기 없음. 확정 sidecar 및 원본 세 파일의 출처 검증 | 기존 일반 TXT는 그대로 지원, 변경·경로 변조는 실패 | 검증 정책만 소유. 구현 후 판정 |
| ui/gradio_app.py와 기존 callbacks는 배치·검토 이벤트만 연결 | 보완 후보 검토 이벤트와 화면 연결 | 새 `svp_alignment/ui/lyrics_preparation_callbacks.py`, 기존 gradio_app.py에서 구성 | UI에는 id/텍스트만 전달, 입력 파일 수명은 jobs 담당 | 기존 19개 작업 출력 계약 유지. stale 후보·파일 교체·검토 미확정 방지 | UI 구성과 이벤트 변환을 분리. 구현 후 판정 |
| job_result.py/manager.py의 품질 BLOCKING을 게시 무결성과 함께 차단 | 품질 진단과 기술적 저장 상태 분리 | 기존 verification/placement_quality.py, observation_reporting.py, job_result.py, jobs/review_summary.py, manager.py | 원시 진단 보존, 최신 보고서는 새 불변 revision. artifacts.py의 원자 게시 유지 | 원본/형식/경로/해시/소유 검증 유지, 경고 초안임을 UI·보고서에 동일 표시 | 품질/상태/파일 담당자는 기존 별도 모듈. 구현 후 판정 |
| docs와 곡별 work에 흩어진 성공·실패 증거 | 이식 가능한 사례 기록과 회귀 | 새 tests/fixtures/case_history/, tests/test_case_history.py | 원본 대형 오디오·SVP 복사 없음. 최소 증거와 출처/버전 분리 | 실제 실패 관측·정상 반례, NOT_RUN과 USER_REPORTED 구분 | 테스트 전용이며 프로덕션 참조 금지. 구현 후 판정 |

기존 파일을 이동/삭제하지 않는다. 위 새 경로는 모두 프로젝트 루트 기준 절대 경로로 확인 후 생성한다. 공개 진입점 app.py/build_app, 입력 종류, 기존 JobManager 호출, 네 결과 파일 형식, lyrics 외 필드 보존을 유지한다.

최초 세 입력으로 후보 생성 → 사람이 인식 오류와 전곡 구성을 검토·확정 → 새 입력 검사/전체 정렬 → 별도 저장/다운로드를 검증한다. ASR 후보를 자동 정답으로 표시하지 않는다. 실제 합성/청취와 개발에 쓰지 않은 곡 전체 평가는 수행 근거 없으면 NOT_RUN/NOT_VERIFIED로 남긴다.
