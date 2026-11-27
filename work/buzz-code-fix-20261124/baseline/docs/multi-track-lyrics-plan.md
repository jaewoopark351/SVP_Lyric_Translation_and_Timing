# 여러 보컬 트랙 가사 입력 지원 계획

작성일·구현일: 2026-11-15. 상태: **다중 트랙 지원 구현, 자동 검사·Hall of Fame 실제 GPU 실행 검증 완료. 전체 가창 대응은 NOT_VERIFIED.** 초기 요청에서는 문서만 작성했고, 이후 사용자의 구현 요청에 따라 아래 계약을 구현했다. 실제 선택 필드·책임 배치·검증 근거와 미실행 항목은 [구현 진행 기록](#10-구현-진행-기록)을 따른다. 원본 SVP·TXT·WAV와 기존 결과는 보존한다.

기준은 [AGENTS.md](../AGENTS.md)와 [프로젝트 스킬](../.agents/skills/svp-vocal-alignment/SKILL.md)이다. 현재 사용법은 [README](../README.md), 기존 화면·작업 수명은 [GUI 계획](gradio-gui-plan.md), 현행 가사 대응·교정·품질 계약은 [가사 배치 개선 기록](lyrics-placement-improvement-plan.md)을 따른다. 구현 이력은 [GUI 구현·검증 기록](gradio-gui-implementation.md)과 구분한다.

## 1. 확인한 실패와 지원 목표

Hall of Fame 입력의 [실패 기록](../work/gradio/479e5a6b-bf4f-48d9-98cd-23303b76bc80/manifest.json)에 다음 오류가 저장됐다.

```text
Multiple vocal tracks contain notes ([0, 2]); select track_index explicitly.
```

대상은 `The Script - Hall of Fame 여자 커버.svp`이며, 업로드 보관본의 SHA-256은 `5b22ad0d3f1927ab5d485e8fdab49fcd0cc57ff1a33a60939e0926c9fda344a7`이다. 원본을 변경하지 않고 실제 참조 그룹을 읽어 확인한 구성은 다음과 같다. 작업 기록·보관본은 로컬 생성 자료이므로 다른 환경에서는 같은 입력을 별도로 확보해야 한다.

| 내부 트랙 인덱스 | 화면 순번·이름 | 참조된 보컬 음표 | 프로젝트 기준 범위 |
| --- | --- | --- | --- |
| 0 | 1번 · 제목 없는 트랙 | 543개 | 22.170–191.445초 |
| 1 | 2번 · 제목 없는 트랙 1 | 없음 · 연결 WAV 트랙 | 가사 적용 대상에서 제외 |
| 2 | 3번 · 제목 없는 트랙 2 | 7개 | 191.243–194.405초 |

추가 트랙 첫 음표와 첫 트랙 마지막 음표는 0.202초 겹친다. 나머지 추가 음표 6개는 첫 트랙 음표와 겹치지 않는다. 한 보컬의 마지막 구절을 다른 트랙에 나눈 구성으로 추정할 수 있지만, 같은 발음의 연장인지 별도 성부인지 실제 WAV 청취로 확정하지 않았다.

구현 전 [song_inputs.py](../svp_alignment/jobs/song_inputs.py)의 `inspect_song`은 트랙을 지정하지 않고 `target_notes()`를 호출했다. 당시 [document.py](../svp_alignment/project/document.py)의 `target_notes`는 음표가 있는 보컬 트랙이 둘 이상이면 명시적인 단일 `track_index`를 요구했다. 따라서 당시 실패는 입력 검사에서 발생했고 모델 실행과 WAV 발음 분석에 도달하지 않았다. 명시적으로 각각 선택해 읽었을 때 543개·7개 음표를 반환하는 것도 확인했다. 현재는 복수 `track_indices`를 지원한다.

지원 목표는 **트랙 수 때문에 입력을 거절하지 않고, 사용자가 선택한 여러 보컬 트랙에 관계에 맞는 가사를 배치하는 것**이다. 파일에 여러 트랙이 존재하는 것과 이번 작업에서 수정할 트랙을 구분한다. 가장 많은 음표를 가진 트랙이나 첫 트랙만 자동으로 고르면 말미 7개가 빠질 수 있다.

## 2. 범위와 보존 계약

- 일반 곡 GUI의 가사 전용 경로를 확장한다. 선택한 기존 음표의 `lyrics`만 변경한다.
- 모든 음표의 `onset`, `duration`, `pitch`, `detune`, ID·개수·배열 순서, 그룹·참조·트랙 설정, 템포·박자, 기존 오디오 경로와 나머지 프로젝트 필드는 보존한다. 미선택 음표의 `lyrics`도 보존한다.
- 트랙·그룹을 실제로 합치거나 이동하지 않는다. 대응 계산에 사용할 가상 목록과 원래 저장 위치를 구분한다. 서로 다른 트랙의 기존 겹침은 유지한다.
- TXT의 단어·순서·반복과 원문 위치를 추적한다. 여러 트랙 때문에 의도된 가사 재사용과 실수로 생긴 중복·누락을 구분한다.
- 원본·업로드 보관본·기존 결과는 덮어쓰지 않는다. 새 결과는 기존 `outputs/<작업 ID>/<원본 이름>_LYRICS_FILLED.svp`와 비교 CSV 두 개·보고서 형식을 유지한다.
- 공유 라이브러리 그룹의 다중 참조 편집, 참조 범위로 잘린 음표, 정렬되지 않은 원본 음표의 기존 거절 정책은 유지한다. 여러 트랙 지원이 공유 그룹의 개별 참조 편집까지 허용하는 것은 아니다.
- 기존 Counting Stars 타이밍 CLI와 검증된 기존 분석 옵션의 입력·결과·실패 계약은 보존한다. 일반 곡의 새 다중 트랙 선택을 고정 프로필에 임의로 적용하지 않는다.

## 3. 트랙 관계에 따른 처리 방식

| 방식 | 사용자가 지정할 관계 | 가사 대응·계수 단위 |
| --- | --- | --- |
| 순차 분할 | 한 보컬의 앞·뒤 구절을 여러 트랙에 나눔 | 선택 트랙을 하나의 가사 흐름으로 대응한다. 원문 토큰은 전체 흐름에서 한 번 소비한다. |
| 같은 가사의 동시 성부 | 화음·더블링처럼 같은 구절을 동시에 부름 | 트랙별로 대응한다. 같은 원문 토큰을 성부별로 한 번씩 사용할 수 있으며 의도된 재사용으로 기록한다. |
| 서로 다른 가사의 독립 성부 | 듀엣·응답·다른 코러스처럼 가사나 적용 구절이 다름 | 성부별 가사 흐름을 만들고 TXT 또는 원문 토큰 범위를 명시한다. 각 흐름을 별도로 대응·검증한다. |

트랙 이름·음표 수·시간 겹침만으로 관계를 확정하지 않는다. 후보 관계는 제안할 수 있지만 사용자가 선택한 방식으로 작업을 바인딩한다. 서로 다른 성부를 시간순 목록 하나로 섞으면 한 단어의 음절을 트랙들이 나눠 가져갈 수 있다.

동일 WAV·TXT·모델·설정의 관측은 재사용할 수 있다. 같은 가사의 화음도 실제 발음 시작이 다를 수 있으므로 공통 관측을 각 성부의 확정 시각으로 간주하지 않는다. 서로 다른 가사가 겹치는 혼합 WAV는 성부별 근거가 충분한지 확인하고, 부족하면 성부별 WAV 또는 적합한 구간 자료를 연결하거나 해당 대응을 `UNKNOWN`으로 남긴다. 가수 분리·자동 전사·새 가사 작성은 이 계획의 필수 기능이 아니다.

## 4. 화면과 입력 선택

1. SVP 업로드 후 전체 트랙·실제 그룹 참조를 먼저 조사한다. 대상 선택이 끝나기 전에도 트랙 목록은 표시할 수 있어야 한다.
2. 보컬 트랙마다 화면 순번·이름, 음표 수, 구간, 음소거 상태와 구조 경고를 표시한다. 이름이 같아도 구분되게 한다. 오디오 트랙과 음표 없는 트랙은 가사 적용 대상에서 제외한다.
3. 보컬 트랙을 여러 개 선택하고 가사 흐름과 처리 방식을 지정한다. 단일 보컬이면 기존처럼 자동 선택할 수 있다. 여러 후보에서는 첫 트랙·최대 음표 트랙·음소거 여부만으로 선택을 확정하지 않는다.
4. 기본 SVP·TXT·WAV 업로드 흐름은 유지한다. 독립 성부는 기존 TXT의 구절·토큰 범위를 연결하거나 성부별 TXT·WAV 보관본을 추가 연결할 수 있도록 확장한다. 각 성부에 전체 가사를 묵시적으로 다시 배치하지 않는다.
5. 검사 결과에 선택·미선택 트랙, 처리 방식, 트랙별·전체 음표 수, 가사 범위, WAV 원점과 경고를 표시한다. 선택하지 않은 트랙은 결과에도 그대로 남는다.
6. 입력 파일·언어·모델뿐 아니라 트랙·처리 방식·가사 범위·오디오 기준이 바뀌면 이전 검사·실행·교정 연결을 무효화하고 다시 검사한다.

트랙 수가 여러 개라는 사실은 실패 사유가 아니다. 선택이 비었거나 대상·방식이 모순되면 실행을 시작하지 않고 필요한 선택을 안내한다. 파일 손상이나 미지원 참조 구조는 해당 트랙·그룹과 이유를 명시한다.

## 5. 작업에 보관할 선택 계약

아래 표는 문서화 시점의 설계 항목이다. 구현에서는 `input_summary.selection`에 정규화한 계약을 저장하며, 확정한 이름과 버전은 [구현 기록](#10-구현-진행-기록)에 명시한다.

| 제안 항목 | 의미와 검증 |
| --- | --- |
| `selection_schema` | 선택 기록의 버전. 버전을 모르는 미완료 작업을 새 정책으로 재해석하지 않는다. |
| `alignment_groups` | 가사 흐름의 목록. 흐름별 안정적인 `flow_id`, 처리 방식, 대상 트랙·그룹 참조, TXT·WAV 연결을 가진다. 독립 성부는 각각 별도 흐름으로 둔다. |
| `track_indices`와 참조 식별자 | 내부 0기준 인덱스, 원본 그룹·참조 UUID/경로를 입력 SVP 해시와 함께 보관한다. 화면은 1기준 순번을 쓴다. 한 물리 트랙은 한 작업에서 하나의 선택 그룹에만 속하도록 검사한다. |
| 원문 범위 | TXT 보관본·해시, 원문 행·문자 위치, 반복을 구분하는 토큰 인덱스와 적용 범위. 독립 성부나 부분 후렴의 검증 분모를 식별한다. |
| 오디오 기준 | WAV 보관본·해시, 관측 요청 식별자, `audio_offset`, 원점 근거·경고. 흐름별 자료가 다르면 각각 기록한다. |
| 원래 음표 식별 | 원본 `locator`, 그룹·참조 식별자, 원본 음표 ID 또는 배열 인덱스. 가상 정렬 번호는 계산·화면 표시용으로만 쓴다. |
| 배치 식별·정책 | 흐름·성부·원문 토큰·음절·원래 음표의 대응, 의도된 가사 재사용, 기호 연결 소유자, 배치 정책 버전. |
| `selection_signature` | 정규화한 선택 계약과 입력 식별자의 서명. 트랙 선택 순서만 바뀐 경우와 실제 대상·방식이 바뀐 경우를 구분한다. |

`input_summary`·manifest·UI 입력 서명·초안의 `review-context.json`에 동일한 선택 계약을 연결한다. 검사·실행·초안 복원·교정·저장·결과 재검증에서 해시와 선택 서명을 확인한다. 화면 상태만으로 선택을 전달하지 않는다. 교정 요청은 현재 초안 버전과 흐름·성부·원래 음표를 식별해야 한다.

음향 관측 캐시의 WAV·TXT·모델·설정 서명과 가사 배치의 선택 서명을 구분한다. 트랙 선택만 바뀌면 입력이 같은 관측은 재사용할 수 있지만 배치는 다시 계산해야 한다. TXT 범위·WAV·모델·관측 설정이 달라지면 해당 관측의 재사용 조건을 다시 확인한다.

## 6. 대응·기호·저장 절차

### 순차 분할

1. 선택 트랙에서 실제 참조 음표를 수집하고 원래 저장 위치를 보관한다. 선택한 물리 음표가 가상 목록에 중복되지 않게 한다.
2. 프로젝트 템포 맵·`startTimeSeconds`·그룹 `blickOffset`을 적용한 절대 시각으로 가상 목록을 만든다. WAV 시각은 흐름의 `audio_offset`을 한 번 적용해 비교한다. 원본 `onset`·`duration`은 수정하지 않는다.
3. 같은 가사 흐름의 원문을 한 번 대응하고 트랙 경계·그룹 경계·겹침을 함께 기록한다. 시작 시각이 같거나 근접한 후보는 정렬의 임의 우선순위만으로 발음 소유자를 확정하지 않는다.
4. 트랙 전환에서 연결 가능한 단어·음절과 새로 발음을 시작해야 하는 위치를 구분한다. 애매한 구간은 원래 가사를 유지하고 `UNKNOWN` 사유와 관련 원문 범위를 남긴다.

### 동시 성부와 독립 성부

- 성부별 음표 목록에서 대응한다. 같은 가사의 동시 성부는 원문을 성부마다 계수하며, 전체 원문을 한 번만 소비하는 순차 분할 검사와 구분한다.
- 독립 성부는 지정한 원문 범위·자료로 대응한다. 예를 들어 7개 음표의 말미 트랙에 곡 전체 가사를 따로 소비하도록 요구하지 않는다.
- 원문 토큰은 문자열이 같아도 원래 위치·반복 회차로 구분한다. 동일 토큰의 의도된 성부별 사용을 기록하고, 범위 밖 가사·누락·실수로 생긴 중복을 따로 검증한다.

### 기호 연결과 원문 계수

`+`·`-`의 소유자는 다른 트랙의 음표가 될 수 없다. 그룹 경계도 자동으로 연결 가능하다고 가정하지 않고 해당 Synthesizer V 버전에서 확인한 문맥에만 허용한다. 최소한 트랙이 바뀌면 기호 연결 문맥을 초기화한다.

같은 단어가 트랙 전환에 걸치더라도 새 트랙의 첫 음표에 앞 트랙을 소유자로 한 지속 기호를 쓰지 않는다. 새 트랙에서 발음할 명시적인 원문 조각을 근거와 함께 표현할 수 있는지 검토하고, 미확정이면 원래 가사와 검토 상태를 유지한다. 원문 조각의 의미상 소비와 새 트랙에서의 재발음 표기를 구분해 기록해야 하며, 재발음 때문에 TXT 토큰을 추가하거나 단어를 완료로 이중 계수하지 않는다.

가상 목록에서 이웃한 음표라는 이유만으로 같은 단어의 기호 체인으로 만들지 않는다. 원문 계수는 가사 흐름·성부 단위로, 최종 기호 연결은 실제 트랙과 확인된 그룹 문맥 단위로 검증한다. 현재 한 목록을 순회하는 기호 검증을 그대로 전체 트랙에 적용하면 안 된다.

### 결과 적용과 부분 초안

모든 트랙의 가사 변경을 원래 `locator` 기준으로 모아 원본의 한 복사본에 적용한다. 트랙별로 원본에서 결과를 새로 만들다가 앞 트랙 변경을 잃지 않도록 전체 변경을 함께 검증하고 한 SVP로 저장한다. 선택 범위 밖의 쓰기와 같은 물리 음표에 상충하는 쓰기는 거부한다.

구조적으로 유효하지만 발음 대응이 부족한 구간은 원문 유지·`UNKNOWN`과 함께 부분 초안으로 남길 수 있다. 깨진 기호 연결·원본 보존 위반·손상된 선택 기록은 저장을 차단한다. 부분 초안의 기술적 `COMPLETED`와 가사 배치 완료·실제 가창 검증을 구분하고, 근거 부족을 자동 완료로 승격하지 않는다.

보고서와 비교표에는 트랙 순번·이름·참조, 흐름·성부, 원문 위치, 배치·미배치·검토 사유를 표시한다. 원문 토큰 수와 성부별 배치 수를 구분한다. 내부 중복 식별자를 사용자용 가사 텍스트에 넣지 않는다.

## 7. 책임 경계와 구현 순서

다음은 초기 설계 시점의 책임 배치다. 이후 실제 생성·이전 경로와 호출자·검증 결과는 [구현 기록](#10-구현-진행-기록)에 별도 기록했다. 아래 표의 미구현·미확정 표시는 당시 계획이며 현재 구현 판정과 구분한다.

| 현재 담당자와 소스 근거 | 책임과 배치 | 향후 담당자·경로 | 상태·쓰기·수명 | 호출자·호환성·검증 | 남은 책임과 판정 |
| --- | --- | --- | --- | --- | --- |
| [project/document.py](../svp_alignment/project/document.py) | SVP 참조·원래 음표 식별·선택 범위 적용·전체 보존 | 기존 `project/document.py`; 복수 대상 계약을 확장 | 원본 문서·변경 복사본 소유. 가사 흐름 정책·모델 추론은 소유하지 않음 | 단일 `track_index` 호출의 기존 의미 유지. apply·verify·write·재읽기에 같은 대상 전달 | 형식 경계의 일관성. 확장 미구현 |
| [jobs/song_inputs.py](../svp_alignment/jobs/song_inputs.py), [ui/gradio_app.py](../svp_alignment/ui/gradio_app.py), [ui/callbacks.py](../svp_alignment/ui/callbacks.py) | 전체 트랙 조사, 사용자 선택, 입력 바인딩 | 기존 입력·UI 담당자. 관계 판단은 alignment 담당자에 위임 | UI 선택과 서버 검증·복구 기록 구분 | 대상 선택 전 inventory 제공. 입력 변경·세션·서명·복원 연결 검증 | 화면·입력 계약 확장 미구현 |
| [general_pipeline.py](../svp_alignment/general_pipeline.py), [alignment/general_matching.py](../svp_alignment/alignment/general_matching.py), [lyric_symbols.py](../svp_alignment/alignment/lyric_symbols.py), [review_edits.py](../svp_alignment/alignment/review_edits.py) | 처리 조합, 흐름·성부별 배치, 문맥 내 기호, 교정 | pipeline은 조합 유지. 흐름 선택 정책은 alignment 안의 독립 담당자로 검토 | 대응 후보·소유 정보 반환. 원본 파일 쓰기·worker 수명은 소유하지 않음 | 단일 트랙 결과 유지, 순차·동시·독립 계수, 경계 기호·교정 반례 검증 | 정책 분리 경로·타입은 구현 전에 확정 |
| [jobs/manager.py](../svp_alignment/jobs/manager.py), [jobs/artifacts.py](../svp_alignment/jobs/artifacts.py) | 작업 상태·불변 초안·게시·재검증 | 기존 jobs 담당자 | 선택 계약·초안 버전·해시를 작업 기록에 보관. 전체 결과를 함께 게시 | 실행·복구·교정·내보내기에서 선택 일치 검사. 기존 완료 결과 보존 | 수명 계약 유지, 선택 전달 확장 미구현 |
| [verification/general_lyrics.py](../svp_alignment/verification/general_lyrics.py), [lyrics_only.py](../svp_alignment/verification/lyrics_only.py), [general_reporting.py](../svp_alignment/verification/general_reporting.py) | 원문 계수·실제 기호 연결·가사 외 보존·결과 전달 | 기존 verification 담당자 | 읽기 전용 판정과 보고. 대응을 임의 교정하지 않음 | 흐름·성부 계수와 실제 트랙 문맥을 구분하고 CSV·보고서에 표시 | 새 검증·표시 미구현 |

구현 순서는 ① 트랙 조사와 선택 계약 ② 원래 음표 식별·복수 대상 보존 ③ 순차 분할 대응과 경계 기호 ④ 동시·독립 성부 대응 ⑤ 교정·복구·게시·보고의 전체 연결 ⑥ 자동 검사와 실제 앱·음원 검증이다. 단계별 구현 범위를 표시하며 순차 분할만 확인한 상태를 모든 성부 지원 완료로 표시하지 않는다.

## 8. 완료 기준과 검증 계획

아래 표는 완료 기준이다. 실제로 수행한 자동 검사·모델 실행과 미실행 Studio 검증의 판정은 [구현 기록](#10-구현-진행-기록)을 따른다.

| 검증 대상 | 완료 조건 |
| --- | --- |
| 단일 보컬 회귀 | 기존 자동 선택·가사 대응·교정·결과 형식과 기본 호출의 동작을 보존 |
| 순차 분할 | 둘 이상의 트랙·그룹에 나뉜 원문을 한 흐름에서 계수하고 트랙 전환 때문에 누락·이중 소비하지 않음 |
| Hall of Fame 실제 입력 | 선택한 보컬 543+7=550개 음표 전부를 배치 또는 원문 유지·사유로 계수. 말미 트랙을 제외하지 않고 대응 가사를 검토. 0.202초 겹침의 소유·발음 근거와 검토 결과 기록 |
| 같은 가사의 동시 성부 | 같은 시각의 음표를 성부별로 대응. 의도된 원문 재사용을 허용하면서 서로의 음절을 나눠 가지거나 다른 성부를 소유자로 쓰지 않음 |
| 독립 성부 | 성부별 원문 범위·WAV 근거를 적용. 다른 가사가 겹치는 혼합 WAV의 불충분한 근거는 UNKNOWN으로 표시 |
| 경계 기호 | 트랙 첫 음표·트랙을 넘는 단어·독립 그룹·공백·같은 시각의 후보를 검사. 다른 트랙 소유자의 `+`·`-`와 끊긴 체인 거부 |
| 시간·원점 | 가변 템포, `startTimeSeconds`, 그룹·오디오 오프셋, 여러 오디오 참조의 원점 모호성 검사. 오프셋 중복 적용과 음표 이동 없음 |
| 선택·물리 식별 | 빈 선택·오디오 선택·없는 인덱스·중복 대상·공유 그룹·잘린 참조를 안내. 원본 해시와 참조가 다른 선택 기록 거부 |
| 전체 보존 | 선택된 lyrics 외 JSON 전체 동일, 미선택 가사 동일, 음표·그룹·트랙·오디오 경로 보존. 실제 저장·재파싱 후에도 확인 |
| 초안·교정·복구 | 새로고침·서버 재시작 뒤 같은 선택 복원. 오래된 선택·초안 버전·변조된 context의 실행·교정·내보내기 거부 |
| 자원·실패·취소 | 같은 근거의 불필요한 모델 재실행 방지, 기존 worker/GPU 직렬화·취소 수명 유지. 일부 처리 실패 시 미검증 결과를 완료로 공개하지 않음 |
| 호환성 | 이전 COMPLETED와 Counting Stars 기존 결과·CLI 계약 유지. 기존 operation·model_choice·배치 정책 검사를 통과하는 미완료 작업에 한해, 선택 기록이 없고 단일 대상이 명백하면 버전 명시 후 복원할 수 있음. 모호하거나 기존 필수 기록이 없으면 재검사 요구 |
| 실제 사용자 흐름 | 브라우저에서 업로드→여러 트랙 선택→검사→실행→트랙별 검토·교정→저장·다운로드와 선택 변경의 무효화 확인 |
| 실제 가창 | 전체 WAV·말미·경계·반복을 청취하고 파싱·Studio Pro 열기·합성 재생을 각각 기록. 미실행 항목은 NOT_RUN, 가창 판정은 NOT_VERIFIED |

자동 검사는 기존 `tests/` 배치를 우선한다. 실제 입력 원본과 기존 결과는 읽기 전용이며 재현 자료가 필요하면 `work/`, 새 전달 결과는 `outputs/`의 새 위치를 사용한다. 테스트 자료·출력·검증 로그는 실제 파일이 필요할 때 생성한다.

## 9. 초기 문서화의 확인 상태

| 항목 | 상태·근거 |
| --- | --- |
| 실패 원인·입력 구조 | 확인 — 저장된 manifest 오류, 실제 참조 트랙·543/7개 음표·구간, 명시적 단일 트랙 조회와 무선택 오류 재현. WAV 실제 청취는 포함하지 않음 |
| 다중 트랙 기능·코드 구조 구현 | 미구현. 새 코드 생성·이동 없음. 구조 검증은 NOT_VERIFIED |
| 새 기능 자동 테스트·모델 실행 | NOT_RUN — 문서화 요청 범위 |
| 실제 브라우저·Studio Pro·합성·전체 청취 | NOT_RUN — 문서화 요청 범위. 가창 대응 NOT_VERIFIED |
| 문서 경로·링크·변경 범위 | PASS — 변경한 네 문서의 로컬 링크 160개에 대해 실제 경로·앵커 확인, diff와 공백 검사 통과. 변경 범위는 Markdown 문서만 해당하며 과거 단일 트랙 검사 통과 이력을 새 기능의 근거로 사용하지 않음 |

## 10. 구현 진행 기록

2026-11-15 사용자 구현 요청에 따라 작업을 시작했다. 시작 브랜치는 `main`, 업스트림은 `origin/main`, 기준 커밋은 `ca2db7c`이며 이전 문서화의 README·GUI 문서 수정과 이 계획 문서를 보존했다. 아래 경로는 프로젝트 루트 기준의 실제 생성·이전 위치다.

| 변경 전 담당자 | 변경 후 경로와 책임 | 이전·호환 계약 |
| --- | --- | --- |
| `project/document.py`, `verification/lyrics_only.py` | 같은 경로에서 명시적 `track_indices`로 복수 대상 조회·적용·보존 검사 | 기존 단일 `track_index`·무선택 단일 보컬 호출의 의미 유지 |
| 새 선택·성부 정책 | `svp_alignment/alignment/track_selection.py`, `multitrack.py`, `track_review.py` | 각각 선택 정규화·서명, 성부별 배치, 교정·복원 담당. 기존 단일 matcher·renderer·review API 유지 |
| 새 다중 성부 검증·표현 | `svp_alignment/verification/multitrack.py`, `multitrack_reporting.py` | 성부별 원문 계수·기호 검증과 비교표·보고 형식 분리 |
| `general_pipeline.py`의 단일 배치 결과 조합 | `svp_alignment/multitrack_pipeline.py` | 선택 작업의 복수 성부 결과·교정 근거 조합 담당. 일반 파이프라인의 관측·취소 수명 유지 |
| `jobs/artifacts.py`의 고정 Counting Stars 묶음 생성 | `svp_alignment/jobs/legacy_bundle.py` | `write_bundle` 구현 이전, 이전 import 경로에서 재노출. 일반 파일 저장 수명과 고정 곡 정책 분리 |
| `jobs/artifacts.py`의 결과 의미·보존 판단 | `svp_alignment/verification/job_result.py` | 결과 검증 정책 담당. 파일 저장·게시·잠금은 ArtifactStore에 유지 |
| `JobManager._review_summary`의 결과 요약 | `svp_alignment/jobs/review_summary.py` | 작업 상태 제어와 결과 품질 집계 분리. 기존 요약 키·상태 의미 유지 |
| 새 화면 선택·입력 바인딩 | `svp_alignment/ui/track_selection.py`, 기존 UI와 `jobs/input_selection.py` | 사용자용 선택 표현과 서버 업로드 보관본 확인. 기존 콜백·세션 계약 유지 |
| 검증 | `tests/test_multitrack_project.py`, `test_multitrack_alignment.py`, `test_multitrack_jobs.py`, `test_multitrack_ui.py` | 기존 tests 폴더에 도메인별 회귀 추가. 외부 원본·기존 결과 변경 없음 |

### 구현한 선택·저장 계약

- GUI에서 **보컬 트랙 찾기 → 복수 트랙 선택 → 가사 관계 선택 → 입력 검사**로 진행한다. 트랙 목록을 읽기 위해 TXT·WAV나 AI 모델은 필요하지 않다. 조회는 해당 브라우저 세션에 보관된 SVP만 허용한다.
- `input_summary.selection`의 버전은 `schema=1`이다. `mode`는 `sequence`·`parallel`·`independent`, `track_indices`는 원본의 0기준 인덱스다. 독립 성부의 `ranges`는 트랙 인덱스 문자열을 키로 하는 1기준 TXT 시작·끝 행이다. 기본 세 파일과 공통 WAV를 사용하며, 성부별 추가 WAV 업로드는 이번 구현에 포함하지 않았다.
- 정규화한 선택에는 `alignment_groups`, `lanes`, 실제 그룹·참조를 담은 `references`, 세 입력의 `input_hashes`, 원문 토큰의 `source_signature`, 전체 선택의 `signature`가 포함된다. 모든 저장 선택 필드를 JSON 자료형까지 다시 계산·대조한다. 빈 대상·오디오 트랙·중복 대상·불명확한 독립 범위는 실행 전에 거절한다.
- 새 배치 정책은 `multi_track_flows_v1`, 교정 context는 `schema=2`다. 성부별 원문·음표 대응과 전체 적용 기록을 함께 보관하며, 원래 음표의 `note_locators`·`note_references`도 저장한다. 기존 단일 트랙 정책과 context schema 1은 보존한다.
- 교정 화면의 음표 번호와 TXT 토큰 인덱스는 원본 기준이다. 교정 담당자가 해당 성부의 내부 인덱스로 변환하며 다른 성부·트랙·그룹을 넘는 기호 소유와 범위를 거절한다. 복구·저장 때 선택 서명, 원문 음절의 출처·행·열·표기와 부분 문자열 범위, 원문 유지 대상, 최종 필드 전체를 재검사한다.
- 작업 결과의 정책·operation·선택 일부가 사라져도 기존 완료 작업으로 우회하지 못하게 한다. 해시로 바인딩된 context를 선택 필드 유무와 관계없이 확인하고 다중 트랙의 필수 계약을 검증한다. 기존 `write_bundle` import와 단일 `track_index` API는 호환 경로로 유지한다.
- 트랙 경계를 넘는 단어는 자동으로 분할해 재발음시키지 않고 단어 전체를 미배치·UNKNOWN으로 남긴다. 같은 WAV를 사용하는 동시·독립 성부 후보도 성부별 발음의 독립 확인 전에는 검토 상태다. TXT 원문 단어 수와 성부별 대응 건수를 화면·보고서에서 구분한다.

### 최종 책임 배치와 구조 판정

| 변경 전 담당자와 소스 근거 | 책임과 배치 | 변경 후 담당자와 실제 경로 | 상태·쓰기·수명 이전 | 호출자·호환성·검증 | 남은 책임과 판정 |
| --- | --- | --- | --- | --- | --- |
| `project/document.py`, `verification/lyrics_only.py` | 원본 포맷·참조·선택 범위와 엄격한 가사 외 보존 | 같은 경로, keyword-only `track_indices` 추가 | 기존 원본 소유·복사본 적용·저장 수명 유지 | 단일 API·복수 조회·실제 550개·미선택 가사·재파싱 검증 | NO_SPLIT_REQUIRED — 응집된 기존 포맷·보존 경계 |
| 기존 무선택 입력 검사 | 사용자 관계·원문 범위·입력/참조 서명 정책 | [alignment/track_selection.py](../svp_alignment/alignment/track_selection.py) | 정규화한 불변 JSON 반환. 파일 쓰기·worker 없음 | song_inputs·pipeline·job_result가 같은 계약 재검사. 잘못된 선택·자료형 변조 검사 | COMPLETE — 선택 정책 분리 |
| 단일 `general_matching` | 순차·동시·독립 성부 분할과 전체 적용 계수 | [alignment/multitrack.py](../svp_alignment/alignment/multitrack.py) | 기존 local matcher에 위임, 성부별 후보·UNKNOWN·전역 대응표 반환 | 단일 matcher 보존. 전체 음표 계수·원문 반복·트랙/그룹 경계 회귀 | COMPLETE — 성부 배치 정책 분리 |
| 단일 `review_edits` | 성부별 교정·JSON 복원과 전역 번호 변환 | [alignment/track_review.py](../svp_alignment/alignment/track_review.py) | 기존 교정기를 복사본에 적용. 파일·manifest 쓰기 없음 | manager→restore_selected_song→교정→전체 검증. 다른 성부 범위·오래된 초안 검사 | COMPLETE — 교정 정책 분리 |
| 단일 `verify_placement` | 성부별 계수·음절 출처·물리 문맥 검증 | [verification/multitrack.py](../svp_alignment/verification/multitrack.py) | 읽기 전용. 공용 원문 음절 계산을 general_lyrics와 공유 | 원문 메타데이터·기호·변조 반례, 유니코드·단일 정책 회귀 | COMPLETE — 새 의미 검증 분리. general_lyrics는 기존 음절 근거 책임 유지 |
| `general_pipeline`의 단일 결과 조합 | 관측 후 복수 성부 결과·교정 근거 조합과 형식 표현 분리 | [multitrack_pipeline.py](../svp_alignment/multitrack_pipeline.py), [verification/multitrack_reporting.py](../svp_alignment/verification/multitrack_reporting.py) | 모델/취소는 기존 경로, 결과 복사본·context 조합과 표·보고 담당 구분 | 기존 general_pipeline 진입점 유지. 교정·재시작·서명·저장 전후 일치 검사 | COMPLETE — 조합·표현의 독립 경계 |
| `jobs/artifacts.py`의 legacy 묶음 생성과 결과 의미 검사 | 고정 곡 정책·검증을 파일 게시 수명과 분리 | [jobs/legacy_bundle.py](../svp_alignment/jobs/legacy_bundle.py), [verification/job_result.py](../svp_alignment/verification/job_result.py), 기존 ArtifactStore | 기존 파일 잠금·manifest·불변 초안·전체 폴더 게시 수명 유지 | 이전 `artifacts.write_bundle` 재노출 동일성 확인. 기존 CLI·완료 결과·새 context 변조 검사 | COMPLETE — 고정 곡 생성·결과 판단 분리 |
| `JobManager._review_summary` | 결과 품질·성부별 집계를 작업 상태 제어와 분리 | [jobs/review_summary.py](../svp_alignment/jobs/review_summary.py), 기존 JobManager | JobManager는 상태·취소·복구, 요약 담당자는 읽기 전용 집계 | 기존 요약 키 유지, 원문 수·성부별 대응 수 추가. 수명·취소·교정 회귀 | COMPLETE — 결과 전달 정책 분리 |
| 기존 UI 콜백과 입력 레지스트리 | 선택 제어 표현·발견 이벤트·서버 경로 확인 | [ui/track_selection.py](../svp_alignment/ui/track_selection.py), [track_callbacks.py](../svp_alignment/ui/track_callbacks.py), 기존 UI·InputSelectionRegistry | 선택 이벤트는 세션 무효화와 서버 위임, 보관본 경로는 레지스트리가 소유 | 기존 콜백 기본 인자·19개 출력 유지. 실제 Gradio 업로드·검색·교정·복구·입력 교체 검사 | COMPLETE — UI 담당자 분리. resolve_one은 기존 선택 레지스트리의 응집된 책임 |

### 실제 실행과 검증 결과

| 항목 | 결과와 근거 |
| --- | --- |
| 전체 회귀 | PASS — 290개, 103.484초. [전체 로그](../work/multitrack-validation/implementation-a62866b97bc34ec6b6a01d05f4ecb5ab/suite-final.log). 이전 첫 실행도 285개 통과 |
| 후속 보강 집중 검사 | PASS — 저장 선택의 JSON 자료형·원문 메타데이터·직접 prepare 정책 검사 등을 포함한 정렬·작업·배치 회귀 115개. [집중 로그](../work/multitrack-validation/implementation-a62866b97bc34ec6b6a01d05f4ecb5ab/focused-final.log). UI 숫자 정규화 후 관련 47개, 원문/성부별 집계 표시 후 관련 14개 통과. 묶음은 서로 중복되므로 합산하지 않음 |
| 구조·실제 진입점 | PASS — 프로덕션/app Python 75개 구문 검사, 파일당 공개 최상위 클래스 기준, 최상위 import 순환 없음, 이동한 write_bundle 재노출 동일성, 실제 앱 81개 컴포넌트의 트랙 선택 등록. [구조 결과](../work/multitrack-validation/implementation-a62866b97bc34ec6b6a01d05f4ecb5ab/structure-check.json) |
| Hall of Fame 전체 새 분석 | PASS — 작업 `755861f6-04c1-4e40-b158-2c92326d1555`. 영어 Large, CUDA, WAV 201.3016초·408단어, 새 관측 후 두 트랙 총 550개 음표 처리·저장, 약 34.80초. [실행 결과](../work/multitrack-validation/implementation-a62866b97bc34ec6b6a01d05f4ecb5ab/hall-result.json) |
| 실제 결과 파싱·멜로디 보존·복구 | PASS — 선택한 543+7개 계수, 입력 세 파일 해시 불변, `lyrics` 외 JSON 전체 동일, 접미 데이터·음표·그룹·트랙·오디오 경로 보존. 최신 코드의 새 JobManager로 완료 결과를 다시 복구·검증. [재검증 결과](../work/multitrack-validation/implementation-a62866b97bc34ec6b6a01d05f4ecb5ab/hall-latest-verification.json) |
| 실제 가사 대응 품질 | 부분 초안 — 408단어 중 391배치·17미배치, 550개 중 원문 유지 15음표·배치 후 검토 412음표, 기호 위험 0. 말미 트랙 7개 모두 계수했고 처음 2개는 원래 `la`를 유지. 0.202초 경계 겹침을 발음으로 확정하지 않음. 가창 대응 NOT_VERIFIED |
| 새 결과 | [LYRICS_FILLED SVP](../outputs/755861f6-04c1-4e40-b158-2c92326d1555/The%20Script%20-%20Hall%20of%20Fame%20여자%20커버_LYRICS_FILLED.svp), [검증 보고서](../outputs/755861f6-04c1-4e40-b158-2c92326d1555/The%20Script%20-%20Hall%20of%20Fame%20여자%20커버%20-%20Verification.md). 같은 폴더에 비교 CSV 두 개 저장. 기존 결과 덮어쓰기 없음 |
| 실제 브라우저 화면·Studio 열기·합성·전체 청취 | NOT_RUN — Computer Use가 Windows에서 현재 Chrome URL을 충분히 확인하지 못해 UI 조작을 중단. 다른 UI 경로로 우회하지 않았고 Studio 조작도 수행하지 않음. 프로그램상의 실제 Gradio 전송·콜백 경로 검증과 화면·가창 검증을 구분 |

개발용 로컬 서버는 검증 시에만 별도 포트에서 실행하고 종료했다. 이미 실행 중이던 사용자 서버는 교체하지 않았으므로 새 화면을 사용하려면 기존 GUI 프로세스를 재시작한다. 의존성·도구 설정·원본·기존 결과·기존 Counting Stars CLI 파일은 변경하지 않았다. 커밋·푸시는 수행하지 않았다.
