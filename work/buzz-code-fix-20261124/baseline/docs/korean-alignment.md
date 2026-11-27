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
