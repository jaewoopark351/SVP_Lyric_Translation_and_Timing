# 한국어 가사 지원과 검증

2026-11-19. 한국어 및 한글·영어 혼합 TXT를 자동 감지하며, 기본 모델은 대형 다국어 `MMS_FA`다. 영어 기본 Large, 명시한 다른 지원 언어의 Qwen, 기타 언어의 MMS와 Counting Stars 전용 경로는 유지한다. Qwen 단독 및 ASR 1.7B 조합도 직접 선택할 수 있다. 기존 의존성을 사용하고 MMS 가중치는 프로젝트 `work/models/torchaudio/model.pt`에 내려받는다.

## 원인과 변경

기존 자동 선택은 한글을 MMS로 보냈다. 별도로 한국어를 지정해 Qwen을 실행해도 가사 대응 코드는 비라틴 단어 전체를 한 음절로 취급했다. 여러 글자의 한글 단어가 한 음표와 지속음으로 배치되던 원인이다.

한글 표기 음절과 NFD 자모 블록의 원문 범위를 보존해 나눈다. 후속 배치 수정에서는 알려진 약어 `DNA`를 세 글자명 음절 후보로, `DNA가`를 `D`·`N`·`A`·`가`로 나눈다. 한글 음표에는 실제 원문 조각을 넣는다. 영어의 기존 단어·`+` 규칙은 유지한다. 원문 단어·순서·반복은 검증 자료에서 원래 TXT 위치로 역추적할 수 있다. 후속 변경과 구절별 모델 비교는 [타이밍 증상과 가사 배치 수정](korean-placement-timing-fix.md)에 별도로 기록한다.

한국어 기본 MMS 경로는 Uroman의 실제 source edge를 사용해 한글 원문과 로마자 정규화 문자의 범위를 정확히 연결한다. NFD 원문도 모델용 NFKC 위치가 원문으로 안정적으로 복원될 때만 사용한다. 전체 정규화 문자열이 일치하는 경우 실제 CTC 문자 관측을 해당 원문 음절로 모으며, 첫 문자 시작·마지막 문자 끝과 실제 문자 점수 평균을 사용한다. 타이밍이나 점수를 보간하지 않는다. 캐시를 읽을 때도 원문·정규화 범위와 CTC 문자에서 다시 구한 음절 관측이 같은지 검증한다.

한국어 MMS는 전체 SVP 보컬 그룹의 시간 범위에 앞뒤 0.75초 여유를 더해 검색 범위를 정한다. 전체 TXT를 분석하므로 선택한 일부 트랙만으로 범위를 줄이지 않는다. 오디오 오프셋을 빼 WAV 시각으로 바꾸고 실제 샘플 인덱스로 자른다. 원본 WAV의 전체 길이·해시는 보존하며, 반환된 문자 시각에 실제 샘플 오프셋을 한 번만 적용하고 단어·음절을 다시 집계한다. 요청 범위·정책은 캐시 서명에, 실제 적용 샘플과 오프셋은 provenance에 기록한다. 이는 원본 악보를 사용한 검색 제한이며 악보 밖의 발음 부재를 확인한 결과가 아니다.

한국어 Qwen 입력은 한글 음절 사이에 공백을 넣어 실제 음절별 관측을 요청한다. ASR 조합은 SDK가 나누는 짧은 음원 구간마다 인식한 문장에 같은 정책을 적용한다. ASR 인식문으로 제공 TXT를 교체하지 않는다. 반환된 전체 단위가 정확히 TXT 단어와 대응하고 시각이 유효한 경우에만 사용한다. 누락·반복 모호성·0초 길이·역전·겹침은 `UNKNOWN`이다. Qwen 신뢰도 점수는 생성하지 않는다.

MMS의 실제 문자에서 모은 음절은 `MODEL_CTC_SYLLABLE_OBSERVATION`, Qwen 음절은 `MODEL_SYLLABLE_OBSERVATION`, 단어 관측만 있는 경우는 `MODEL_WORD_WINDOW`로 구분한다. 자동 음절 관측도 실제 가창과 지속음 종료를 확정하지 않는다. 음표의 시작·길이·음높이·개수·순서와 기타 SVP 설정은 유지하고 `lyrics`만 바꾼다. Synthesizer V 음성 자체의 한국어 합성 지원을 추가하는 기능은 아니다.

모델의 지원 범위는 [MMS_FA 공식 설명](https://docs.pytorch.org/audio/2.8/generated/torchaudio.pipelines.MMS_FA.html), [Qwen 공식 모델 카드](https://huggingface.co/Qwen/Qwen3-ForcedAligner-0.6B), [Qwen SDK](https://github.com/QwenLM/Qwen3-ASR/blob/main/qwen_asr/inference/qwen3_asr.py)를 참고했다.

## 입력과 실제 모델 비교

외부 원본 `E:\동영상_편집\AI_커버\BTS(방탄소년단) - DNA ver 힝구\`의 SVP·TXT·WAV를 직접 읽었다. SVP는 보컬·오디오 2개 트랙, 참조된 `library[0]`의 625개 음표, 120 BPM, 오프셋 0이다. WAV는 234.447619초, 스테레오 44.1 kHz다. TXT는 66행·261개 토큰이며 한글 518음절을 포함한다. 기존 오디오 연결은 실제 존재하는 절대 경로다.

기존 전체 곡 Qwen 단어 정렬은 유효한 단어 57/261개, 음절별 입력으로 바꾼 전체 곡 Qwen은 89/261개였다. 두 경우 모두 많은 0초 길이 관측이 나왔다. 무거운 ASR 조합은 45/261개만 정확히 대응했다. 인식문 불일치 164개, 반복 모호성 14개, 무효 시각 38개로 실제 가창을 잘못 인식하는 문제가 컸다. 이 결과를 임의로 고치거나 무거운 모델을 정확하다고 판정하지 않고, 제공 TXT를 직접 정렬하는 MMS를 기본으로 사용한다. 실행 근거는 프로젝트 `work/korean-validation-dna-*`에 둔다. 최종 실행·결과 보존·회귀 검사 수는 아래 검증 기록에 남긴다.

MMS의 무제한 전체 WAV 실행도 도입부의 잔여 소리에 첫 17개 토큰을 잘못 대응했다. 원본 악보로 정한 29.025초 이후 검색 실험에서는 첫 가사가 29.6375초에 관측되어 기존 음표 시작 29.775초와 가까워졌고, 배치가 234/261개에서 255/261개로 늘었다. 문자 점수의 단어 평균 중앙값은 약 0.160에서 0.244로 높아졌지만, 231개 단어의 점수는 기존 검토 기준 0.55 미만이다. 배치 수는 가창 정확도나 검증 통과 수가 아니다. 여섯 미배치 토큰과 불확실한 구간은 검토 대상으로 남긴다.

## 책임 경계와 호환성

작업 시작 시 `main...origin/main`에 다중 트랙 관련 수정·추가 파일이 있었다. 기존 변경은 보존했고 원본 입력, 기존 출력, 설치 패키지, 고정 모델 스냅샷을 덮어쓰지 않았다. 생성 경로는 프로젝트 루트 기준으로 해석했다. 기존 파일 이동은 없다.

| 변경 전 담당자와 소스 근거 | 책임과 배치 | 변경 후 담당자와 실제 경로 | 상태·쓰기·수명 이전 | 호출자·호환성·검증 | 남은 책임과 판정 |
| --- | --- | --- | --- | --- | --- |
| `audio/model_catalog.py`의 모델·언어 선택 | 동일 선택 정책에 한글 감지 추가 | `svp_alignment/audio/model_catalog.py` | 모델을 읽지 않는 순수 정책, 상태 이전 없음 | 명시 선택·기존 작업 복원 유지, 한국어 모델 검사 | 응집된 선택 책임, `NO_SPLIT_REQUIRED` |
| `audio/transcript.py`의 원문 정규화 | 모델 입력 텍스트와 한글 관측 단위 요청 | `svp_alignment/audio/transcript.py` | 원문 불변, 정책 식별자만 추가 | 단독·ASR Qwen이 공통 입력 정책 사용 | 응집된 입력 준비, `NO_SPLIT_REQUIRED` |
| MMS 원문 정규화와 문자 span | 정확한 source edge와 관측 음절 범위 추적 | 신규 `svp_alignment/audio/mms_normalization.py`, 호출자 `transcript.py`, `inference.py`, `alignment.py` | 원문과 CTC 문자 불변, 순수 범위 매핑 | 정확한 전체 대응·실제 문자 시각에서만 도출, 캐시 재검증 | 별도 정규화 대응 책임, `COMPLETE` |
| SDK ASR의 기본 단어 단위 aligner 호출 | 한국어 정렬 입력 정책만 별도 위임 | 신규 `svp_alignment/audio/korean_aligner.py`, 호출자 `audio/asr_inference.py` | 모델 참조만 보유, 모델 로딩·OOM 재시도·정리는 기존 ASR 담당자 | SDK 원본 수정 없음, scalar/list/언어 방송·출력 객체 유지 | 새 타입 한 파일, `COMPLETE` |
| `audio/asr_inference.py`의 `_raw_number`, `_raw_items`, `_write_observations` | 원시 값 직렬화·파일 게시·해시 | 신규 `svp_alignment/audio/asr_observations.py` | 독점 파일 쓰기만 이전, 모델 수명 이전 없음 | 원래 함수명 import 별칭·인자·직렬화 바이트·작업 내부 경로 검증 유지 | 관측 게시 책임 분리, `COMPLETE` |
| `audio/qwen_inference.py`의 `map_observations`, `_write_observations` | 원문 대응과 원시 관측 게시를 각각 분리 | 신규 `svp_alignment/audio/qwen_reference.py`, `qwen_observations.py` | 대응 정책과 독점 파일 쓰기 이전, 모델 수명은 기존 추론 담당자 | 기존 함수 import 별칭·직렬화 바이트·인자 유지 | 추론·원문 대응·관측 게시 담당자 분리, `COMPLETE` |
| `audio/inference.py`의 `decode_words` | CTC 표적 경로·문자 span 해석 | 신규 `svp_alignment/audio/ctc_decoding.py` | 순수 디코딩만 이전, 모델·텐서 수명과 OOM 처리는 기존 추론 담당자 | 기존 `inference.decode_words` 별칭·worker 호출 유지 | 추론·디코딩 담당자 분리, `COMPLETE` |
| `audio/alignment.py`, `audio/worker.py` | 프로세스·캐시 수명과 기존 담당자 호출 | 동일 실제 경로 | 기존 worker·취소·잠금·정리 유지, 새 단위 정책을 요청 서명·이력에 포함 | 이전 관측과 새 정책 혼용 방지, CTC 유래 음절 재검증 | 기존 담당자에 위임, `NO_SPLIT_REQUIRED` |
| 일반 파이프라인의 음향 검색 범위 선택 | 전체 보컬 악보로 WAV 검색 범위 계산 | 신규 `svp_alignment/alignment/score_window.py`, 호출자 `general_pipeline.py` | 순수 정책, 원본 음표·TXT·SVP 불변 | 모든 보컬 그룹 기준으로 일부 트랙 선택 시 전체 TXT 범위 유지 | 검색 사전 기준 분리, `COMPLETE` |
| 음향 worker의 선택 구간 처리 | 요청 검증·샘플 크롭·실제 관측 시각 복원 | 신규 `svp_alignment/audio/observation_window.py`, 호출자 `audio/alignment.py`, `worker.py` | 원본 WAV 수명 불변, 모델 수명 기존 담당자 유지 | 기본 None 호환, MMS 전용, 요청·캐시·실제 샘플 일치 검증 | 시간 좌표 변환 책임 분리, `COMPLETE` |
| `alignment/general_lyrics.py`, `lyric_symbols.py`, `general_matching.py` | 음절 근거, 음표 가사 직렬화, 대응 비용 | 동일 도메인 담당자 | 기존 원문 위치와 note ownership 유지 | 음절 경계가 실제 모델 단위와 정확히 일치할 때만 사용 | 각각 응집된 책임, `NO_SPLIT_REQUIRED` |
| 일반·다중 트랙 파이프라인의 관측 출력 | 보고용 근거 형식을 기존 보고 담당자로 모음 | `verification/general_reporting.py`, `verification/multitrack_reporting.py` 및 기존 파이프라인 | 출력 형식 정책만 위임, 파일 게시·초안 수명 유지 | 문자·음절·단어 근거 구분, 이전 필드 호환 | 보고 책임 기존 담당자에 집중, `COMPLETE` |
| `ui/gradio_app.py`, `ui/presentation.py` | 화면 조립과 읽기 전용 설명 | 동일 실제 경로 | UI 상태·작업 수명 변경 없음 | 새 한국어 경로와 이전 단어 관측 설명 구분 | 기존 위임 유지, `NO_SPLIT_REQUIRED` |

## 검증 기록

실제 원본 WAV 경로에서 언어·모델을 모두 `auto`로 실행했다. `cuda:0`에서 MMS 관측을 계산했고, 원본 WAV 전체 234.447619초 정보와 SHA-256을 보존한 채 29.025초부터 검색했다. 첫 토큰 후보는 29.6375초, 마지막 후보는 229.5775초다. 한국어 207개 토큰의 source edge 521개가 실제 CTC 문자 관측과 정확히 연결됐다.

결과 작업 ID는 `66c32721-4b83-4918-9267-07fa77561b0f`다. 별도 `outputs/66c32721-4b83-4918-9267-07fa77561b0f/`에 `BTS (방탄소년단) DNA 여자 커버_LYRICS_FILLED.svp`, 음표 비교 CSV, 가사 검증 CSV와 보고서를 저장했다. 기술적 작업 상태 `COMPLETED`는 저장 성공이며, 가창 검증은 `NOT_VERIFIED`다.

| 검사 | 결과 |
| --- | --- |
| 단어 배치 | 261개 중 255개, 미배치 6개 |
| 원문 순서·반복·소유 관계·기호 체인 | `PASS`, 미배치도 원문 위치와 사유 기록 |
| 원본과 결과 파싱 | `PASS` |
| 전체 프로젝트 가사 외 필드 비교 | `PASS`, 음표 625개와 모든 비가사 필드 동일 |
| 가사 변경 | 586개 음표, 미대응 23개 음표는 원문 유지 |
| 원본 세 파일 SHA-256 | 작업 시작·최종 저장·독립 재검사에서 동일 |
| 실제 샘플 구간·시각 복원·캐시 | 실제 worker와 같은 구간 재사용, 변경 구간 재계산·오프셋 변조 거부 검사 통과 |
| 저장 결과 복구 | 새 `JobManager`에서 `COMPLETED`와 네 출력 복구, 파싱·보존 재검사 통과 |
| 프로덕션 구문·이전 함수 경로 | 83개 파일 컴파일, 디코더·Qwen 대응·Qwen/ASR 관측 게시의 네 호환 별칭 동일 |
| 최종 전체 자동 검사 | **354개 통과**, 117.305초. `work/korean-validation-gui-20261119/final-tests.log` |
| GUI 실행 | `http://127.0.0.1:28671/`에서 최종 코드 실행, HTTP 설정의 자동 한글 감지·MMS 선택 확인, 서버 오류 없음 |
| GUI 브라우저 시각 검사·전체 WAV 청취·독립 파형 검토 | `NOT_RUN`, 이번 검증은 모델·파일·콜백·HTTP 인터페이스까지 수행 |
| Studio Pro 실제 열기·보컬 합성 | `NOT_RUN`, Studio 및 합성 엔진은 실행하지 않음 |

624개 음표가 `UNKNOWN`이며, 그중 배치 후 검토 대상은 601개다. 이는 255개 배치를 발음 정확도로 승격하지 않기 위한 상태다. 미배치 원문은 zero-based 단어 인덱스 36 `yuh`, 41 `처`, 94 `모든`, 111 `want`, 113 `real`, 216 `DNA`다. 자동 시각은 가창 정답이 아니며 실제 음절·지속음·반복 후렴의 청취 확인은 남아 있다.

실제 실행에서는 WAV 마지막 시각을 반올림하면서 전체 길이를 약 0.000001초 넘는 기존 결함도 발견했다. `ctc_decoding.py`에서 반올림 후 실제 종료로 제한하도록 고쳤고, 소수 다섯 자리로 나누어지지 않는 WAV 종료 회귀 검사로 검증했다.

입력·비교 실행은 `work/korean-validation-dna-baseline-20261119/experiment-comparison.json`, 최종 파싱·보존·모델·검색 범위·품질 근거는 `work/korean-validation-dna-mms-20261119/final-verification.json`과 `export-result.json`에 있다. 기존 사용자 GUI `28670`은 유지하고 이번 작업에서 새로 띄운 GUI만 최종 코드로 재시작했다.

## Starlight Connect 가사 대조 실패

2026-11-29, 트리니티 자경단의 *Starlight Connect* 여자 커버에서 **입력 검사**는 통과했다. 원본 SVP·TXT·WAV의 SHA-256은 각 업로드본과 일치했다. GUI는 보컬 음표 484개, 한국어 가사 47행(빈 행 제외)·156단어, 보컬 WAV 233.18초를 읽었다.

**기존 음표에 가사 넣기**를 누른 두 실행 모두 진행률 28%에서 `FAILED`로 끝났다. 한국어 기본 정렬 모델인 MMS로 음표를 배치하기 전에, Qwen이 WAV에서 인식한 문장과 TXT의 가사 순서를 대조하는 단계였다. 두 실행의 인식문은 같았고 결과 SVP는 생성되지 않았다.

첫 소절에서 TXT의 ‘수줍게 접어놓은’은 ‘슬쩍 접어놓은’으로, ‘작은 별빛 한 조각이’는 ‘작은 잎이 한 조각이’로 인식됐다. 저장된 인식문으로 판정을 재현했을 때, 원문 행을 건너뛸 수 있게 하고 순서를 유지해 계산한 최소 편집 비용은 153이었다. 이를 정규화한 인식문 385자로 나눈 값은 **39.7%**로, 자동 대조를 계속할 수 있는 **25%**를 넘었다. 이 수치는 두 텍스트의 차이를 측정한다. 실제로 생략한 가사나 반복은 음원을 듣고 확인해야 한다. [가사 대조 판정 코드](../svp_alignment/alignment/performed_sections.py)

마지막 실행의 로컬 기록은 `work/gradio/389654f6-308c-47e0-b3f3-002b1106e193/manifest.json`에 있다. 같은 작업 폴더의 `performance-comparison/audio/` 아래에서 `asr-observations.json`의 `recognized_text`를 확인할 수 있다.

### GUI에서 원본 가사로 이어가기

1. **기존 음표에 가사 넣기**에서 자동 대조가 어려우면 GUI가 **전곡 가사를 확인해 주세요**(`LYRICS_REVIEW_REQUIRED`)를 표시한다. 화면 1번의 **전곡 가사 검토**가 열리며 편집기에 원본 TXT가 표시된다. 위의 예전 실패 작업은 **저장된 작업 불러오기**에 작업 ID를 입력하면 같은 화면에서 시작할 수 있다. 업로드 칸이 비어 있어도 복원된 보관본을 사용한다.
2. **원본 보컬 구간 듣기**에 시작·종료 초를 입력하고 **선택 구간 준비**를 누르면 최대 30초씩 확인할 수 있다. 가사와 후렴 반복을 듣고 차이가 있는 부분만 편집한다.
3. **전곡 가사와 반복을 검토했음**을 체크하고 **검토한 전곡 가사 확정**을 누른다.
4. **입력 검사**를 다시 한 뒤 **기존 음표에 가사 넣기**를 누른다. 확정한 가사가 배치 기준이 되며, 이 곡의 모델 선택은 **자동**으로 두면 된다.

### 실제 GUI 검증

원본 세 파일을 새 로컬 Gradio 세션에 올려 Qwen 대조, 자동으로 열린 검토창, 가사 확정, MMS 재검사·배치, 저장, 작업 ID 복원과 SVP 다운로드까지 실행했다. 테스트가 업로드한 원문을 그대로 확정해 이 경로를 검증했다. 실제 사용자가 청취해 확정한 음표는 0개다. [실파일 GUI 테스트](../tests/test_starlight_gui_recovery.py)

| 검사 | Starlight Connect 결과 |
| --- | --- |
| 가사 검토 | 새 대조 작업 `8231f4b2-d1a8-4c59-8a39-39cf4c7434fc`에서 원본 47행이 열리고 확인란은 비어 있었다. 예전 실패 작업 `389654f6-308c-47e0-b3f3-002b1106e193`도 새 세션에 불러와 파일 재업로드 없이 가사 확정과 재검사를 통과했다. 저장된 보컬 트랙 0과 세 입력의 해시가 일치했다. |
| 음표 배치 | 원문 156단어 중 153단어를 배치했다. 미배치는 TXT 46행 ‘한’, 50행 ‘별들이’, 58행 ‘비밀이야’다. 행 번호는 빈 행을 포함한 원본 TXT 기준이다. |
| 결과 파일 | `outputs/869ee64a-9ca5-46dd-81cf-4bfa9496312c/`에 부분 초안을 저장했다. 다시 받은 SVP 바이트가 저장본과 일치했고, 재파싱 후 원본과 비교해 음표 484개와 가사 외 모든 필드가 보존된 것을 확인했다. |
| 가창 검증 | 467음표에 자동 배치 후보가 있고 17음표에는 원래 표기가 남았다. 전곡 청취와 Synthesizer V Studio Pro 실제 열기는 `NOT_RUN`이며 가창 정렬은 `NOT_VERIFIED`다. |

기본 Python 테스트는 589개 중 586개가 통과했다. 실파일을 지정해야 하는 3개는 기본 실행에서 건너뛰며, 이 중 Starlight Connect 검사는 원본 파일을 지정해 별도로 통과했다. GUI 동작은 로컬 Gradio 서버에 파일을 올리고 화면 컨트롤에 연결된 이벤트를 호출해 검증했다.

같은 검사를 다시 실행하려면 PowerShell에서 `STARLIGHT_INPUT_DIR`에 원본 세 파일이 있는 경로를 지정하고 아래 명령을 실행한다. 프로젝트에 캐시한 Qwen과 MMS 가중치를 사용하며, 기본 실행은 임시 작업 폴더를 사용한다.

```powershell
$env:STARLIGHT_GUI_INTEGRATION = '1'
$env:STARLIGHT_INPUT_DIR = 'E:\동영상_편집\AI_커버\블루 아카이브] 트리니티 자경단 - Starlight Connect MV 힝구'
.\.venv\Scripts\python.exe -B -m unittest tests.test_starlight_gui_recovery
```

### 가사 검토 상태의 책임 경계

| 변경 전 담당자와 소스 근거 | 책임과 배치 | 변경 후 담당자와 실제 경로 | 상태·쓰기·수명 이전 | 호출자·호환성·검증 | 남은 책임과 판정 |
| --- | --- | --- | --- | --- | --- |
| `alignment/performed_sections.py`의 대조 판정과 `audio/performance_comparison.py`의 일반 예외 | 실제 인식 결과의 가사 검토 판정을 작업 관리자에 전달 | `svp_alignment/alignment/lyrics_review_required.py`에 명시적 예외 타입 추가. 기존 대조 함수가 사유와 비용 산출 | 예외는 상태를 보관하지 않음 | 기존 자동 대조 기준과 성공 반환 형식 유지. 음원·모델 검증 오류와 취소를 별도로 검사 | 대조 정책과 작업 상태 전환 분리 · COMPLETE |
| `jobs/manager.py`와 `jobs/state.py`의 실패·복원 처리 | 작업 상태와 저장 기록 관리 | 같은 모듈이 `LYRICS_REVIEW_REQUIRED`를 처리 | 새 상태는 작업 매니페스트에 저장. 기존 실패 기록의 복원 판정은 메모리에 적용 | 검토 대기 시 WAV 미리듣기 가능. 가사 확정 전 실행·내보내기 차단 확인 | 기존 작업 수명 관리 · NO_SPLIT_REQUIRED |
| `jobs/uploads.py`의 보관본 검사와 `jobs/input_selection.py`의 세션별 파일 선택 | 파일 무결성 검사는 보관 담당자, 빈 업로드 칸과 보관본 연결은 선택 담당자에 배치 | 같은 담당자를 `ui/upload_callbacks.py`에서 호출 | 현재 세션에서만 세 파일을 함께 복원. 파일 교체·복원 경쟁에서 새 선택 보존 | 기존 업로드 API 유지. 해시 불일치, 선택 교체·해제, 세션 변경을 검사 | 보관본과 선택 상태의 기존 소유권 유지 · NO_SPLIT_REQUIRED |
| `ui/callbacks.py`의 작업 응답과 `ui/lyrics_preparation_callbacks.py`의 가사 편집기 | 작업 응답에 검토창을 연결하고 TXT 준비·확정을 기존 가사 검토 저장소에 위임 | `ui/gradio_app.py`에서 실행·복원에 편집기 출력을 연결. `jobs/lyrics_preparation.py`가 편집·확정 상태 관리 | 사용자가 확정하면 별도 버전을 저장하고 새 입력 검사에 사용 | 일반 곡 자동 배치와 기존 수동 검토 경로 유지. 실파일 GUI에서 확인란과 저장본 검증 | 화면 연결과 가사 원본 선택의 기존 경계 유지 · NO_SPLIT_REQUIRED |
