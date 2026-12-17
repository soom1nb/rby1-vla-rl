# 작업 일지

> 목적: 세션마다 한 일, 결정, 다음 할 일을 남겨 다음 세션이 바로 이어받게 한다.
> 세션을 끝낼 때 맨 아래에 추가한다. 결정이 바뀌었으면 `docs/12`도 고친다.

- 상태: 운영 중
- 마지막 수정: 2026-12-14

## 템플릿

```
## YYYY-MM-DD (요일) — 세션 n
### 한 일
-
### 결정
- (ADR 번호가 있으면 함께 적는다)
### 다음 할 일
- [ ]
### 메모 (측정값, 문제, 링크)
-
```

## 2026-12-14 (월) — 세션 1 (문서·설정 기반 구축)

### 한 일
- 공식 레포 4개, ResFiT 코드, rby1-dev 문서를 탐색했다. 결과는 `docs/02`에 있다.
- 설계 결정을 바탕으로 문서 00~12와 실행 안내를 작성했다.
- `rby1-openpi`에 학습 config 2개를 추가했다(승인). diff는 `docs/02` §10에 있다.
- `third_party/lerobot_conversion`을 clone했다(승인, commit 6b74d7f).
- CPU에서 SDK FK, Jacobian, 변환 1회를 측정했다. 약 4 µs가 걸렸다.

### 결정
- ADR-001~019(`docs/12`): 작업 변경, 동기 실행기, 자동 규칙, 녹화 래퍼, config 등록, 변환기, 토크 sidecar, LPF 유지, hold 1 s, sim 미사용, 30 Hz, F/T 없음, 깊이 표시선, 시연 80+20, 머신 배치, EE Δx+J⁺, 미터 단위 action_scale, critic 행동, 학습 코드 범위

### 다음 할 일
- [x] Q1~Q4 결정(`insert_hand`, 지시문, position/임피던스, 단계 키 장치) → 세션 2에서 결정됨
- [ ] 환경 고정, 카메라 시리얼 입력, 텔레옵 시험, 포트 캘리브레이션(`docs/11` 12/14 행)
- [ ] 녹화 래퍼와 Rby1 서브클래스(단계 키, 토크 sidecar) 작성 후 시험 녹화 2개
- [ ] 옆PC와 GPU서버에서 openpi `uv sync`, 이후 `pi05_rby1_connector` config 로드 확인

### 메모
- Step D 자체 검증
  - 문서의 `경로:줄` 인용을 모두 레포에서 다시 확인했고, 어긋난 줄 번호 5곳을 고쳤다.
  - CLI 플래그, 함수, 클래스 이름 37개를 grep으로 확인했다. 모두 레포에 있다.

## 2026-12-14 (월) — 세션 2 (결정 반영, 녹화 래퍼, 파일럿 준비)

### 한 일
- 결정 Q1~Q4, Q13, Q14를 `docs/12`에 ADR-020~025로 반영했다. 녹화 래퍼 방식은 ADR-026으로 남겼다.
  - 관련 문서 00, 03, 04, 05, 07, 08, 09, 11을 갱신했다.
- `docs/08` §4를 힘 보호 3중 구조로 다시 썼다: 토크·전류 임계, 포트 근처 속도, residual 크기. 임계값은 [결정 필요]이고, 파일럿 로그로 시작값을 정하는 절차를 넣었다.
- 녹화 래퍼를 구현했다(`rby1_resfit/data`, `robot`, `tools`, `configs/robot.yaml`). 공식 레포는 고치지 않았다.
- `docs/05`를 다시 썼다. 파일럿 체크리스트 P0~P10(§7), 학습 파이프라인 관통(§8), rsync(§9)를 넣었다.
- 개발PC scratch venv(lerobot 0.5.1, rby1-sdk 0.10.2)에서 mock 검증을 했다. 로봇에는 접속하지 않았다.
  - 전체 모드 3 에피소드: 키 13/13 PASS
  - parquet, npz, JSON의 프레임 수 일치. 프레임당 관측 호출 1회. 29.9 Hz
  - 정렬 전용 `--resume=true` 자동 기록, 거부 조건 3종, `edit_stage_meta`, `pilot_report` 모두 PASS

### 결정
- ADR-020 손 A = 오른손, 손 B = 왼손(`insert_hand: left`)
- ADR-021 지시문 하나로 통일
- ADR-022 position 모드와 힘 보호 3중 구조
- ADR-023 단계 키는 보조자 키보드
- ADR-024 Claude는 mock만 직접 실행
- ADR-025 실행 예시의 기준 경로
- ADR-026 녹화 래퍼 = 같은 프로세스 런타임 래핑
- Q15를 새로 열었다: 힘 보호 최종 임계, 12/18 승인

### 다음 할 일
- [ ] [UPC] 코드 rsync, P0(버전·래핑 지점 grep, mock 녹화)
- [ ] 카메라 시리얼을 `rby1_resfit/configs/robot.yaml`에 입력
- [ ] 파일럿 5개(전체 4 + 정렬 전용 1) → `pilot_report` → P0~P10 표 채우기
- [ ] [GPU서버] 파일럿 관통: 변환 → norm stats → train 30스텝(full, LoRA)
- [ ] 본 수집: 전체 80 + 정렬 전용 20
- [ ] 이전 세션에서 넘어온 항목: 환경 고정, 텔레옵 시험, 포트 캘리브레이션

### 메모
- [미확인] 항목
  - 변환기와 lerobot 0.5.x로 만든 v3 데이터셋의 호환
  - openpi tyro 플래그 `--num-train-steps`, `--log-interval`
  - UPC에 설치된 lerobot의 정확한 버전
  - `--dataset.streaming_encoding` 지원 여부
  - hold 만료 동작
- 마지막 에피소드는 저장 직후 프로세스가 끝나서 `f`/`n` 키를 받을 수 없다. 이때는 `edit_stage_meta`로 고친다.
- headless에서 pynput traceback이 출력되는데, lerobot 자체 출력이라 무해하다.

## 2026-12-14 왼손 삽입 통합

검토 후 녹화 판정과 파일럿 격리, 검수 데이터 변환, OpenPI 설정, 왼팔 ResFiT와 블라인드 평가를 연결했다. [운영 순서](../rby1_resfit/README.md)와 [검증 내역 및 현장 작업](13_integration.md)을 참고한다. 로봇 접속 없이 모의 데이터와 SDK 로컬 모델을 사용했다.

## 2026-12-14 (월) — 세션 3 (전면 검토)

### 한 일
- 계획서, ResFiT 논문, 공식 ResFiT 코드와 `rby1_resfit`·OpenPI 설정을 대조했다. 수정 내역은 `docs/13` 표의 "2차 검토" 행에 있다.
- 장난감 bandit 실험으로 자세 오차 정규화와 critic skip의 효과를 확인했다(`docs/13` 아래 메모).

### 결정
- 없음. 모두 기존 설계(`docs/07`, `docs/08` §2)에 코드를 맞춘 것이다. 새 임계 `over_insertion`, `Rule.empty`는 [결정 필요]다.

### 다음 할 일
- [ ] 파일럿 로그로 `over_insertion`(체결 순간 명령 깊이), `g_close`, `g_empty`(쥔 값과 빈 그리퍼 값)를 정한다
- [ ] 실장비 `Environment` 어댑터 작성 후 `dry` → `base_only` → 보정 0 `real` 순서로 확인한다
- [ ] 학습기 체크포인트는 개당 약 213 MB다. 200 에피소드면 약 43 GB이므로 보존 규칙을 정한다

## 2026-12-15 (화) — 브랜치 통합(review-fixes)

### 한 일
- X(Codex)와 Y(Claude Code) 브랜치를 근거 기준으로 비교해 `review-fixes`에 구성요소별로 이식했다(커밋마다 출처 브랜치와 원 해시 기록). 계획과 분석은 `docs/merge/`.
- 단일 진입점 `executor/robot_run.py`(mock → dry → base_only → zero → train/eval/ab/full 단계 사슬), 시도 영상, 시작 자세 목록, blind A/B(`scores.csv` 자동 기록), 전체 작업 검토(`executor/evaluation.py full`)를 붙였다.
- 완료 기준 1~10 mock 종단 검사 `python -m rby1_resfit.e2e all`을 `verify.sh`에 넣었다. 단위 149개와 종단 10/10 통과(`docs/merge/verify_result.md`).
- 문서 00, 02~05, 07~10, 12, 13, quickstart, README, `docs/recording_keys.md`를 통합 기준으로 맞췄다.

### 결정
- ADR-034~043(사용자 확정: 작업 순서·프롬프트 ADR-035, cancel_control 정지 ADR-036, 감시 프로세스 ADR-037, 리셋 키 t ADR-038 등).

### 다음 할 일
- Gemini 교차검증(Step 6), 리셋 자세 값(safety.yaml reset) 확정, UPC에 git 설치 확인(단계 키), 12/15 파일럿 데이터로 QA·변환 확인.

## 2026-12-15 (화) — Gemini 교차검증(Step 6)

### 한 일
- verify를 깨끗한 HEAD에서 다시 돌렸다(149 OK, e2e 10/10). GEMINI_CROSSVAL §2가 최종 사양과 같은지, 임의 값들이 어디서 import되는지 확인했다.
- Pass 1(12개 영역, P0 23·P1 55), Pass 2(4회), Pass 3 수정(733e44c~bcaf8c1, 수정마다 관련 테스트만), recheck(exit 0)를 진행했다. 처리표는 `docs/crossval/resolution.md`, 회귀 테스트는 `rby1_resfit/tests/crossval_gemini/`에 있다.
- 사용자 결정을 반영했다: 지시문 혼합 QA 보고, 실로봇 A/B 시작 자세 필수, actor 매 에피소드 갱신, CLAUDE.md 지시문, UPC git 대체(deploy_stamp).
- recheck가 찾은 R-01(watchdog 한계 정지가 무효로 분류되는 회귀)을 고쳤다(테스트 미실행).

### 결정
- ADR-044~046.

### 다음 할 일
- [ ] 전체 `./verify.sh`를 한 번 돌린다(교차검증 수정 뒤 미실행)
- [ ] 미수정 P1을 테스트와 함께 고친다: R-02, E-08, M3-01, M3-03, M2-02, F2-13
- [ ] [결정 필요]: dry 호밍, 변환기 지시문 혼합, noise_clip, 전체 작업 박스·max_steps, stages 최소값, 1e-6·텔레옵 스텝
- [ ] push와 PR(승인 후)

## 2026-12-15 (화) — 남은 P1 수정과 Step 4 결정 반영

### 한 일
- 통합 브랜치를 origin에 백업 push했다(PR 없음).
- X의 녹화 경로가 실로봇에서 동작한다는 사용자 확인에 따라 A-01 변경을 되돌렸다(`4181a72`).
- 남은 P1과 recheck 지적을 고쳤다(`ad09a86`): R-02, E-08, M3-01, M3-03, M2-02, F2-13, F2-06, G-03, G-04, R-04, R-06. 회귀 테스트 4개 파일을 `rby1_resfit/tests/crossval_gemini/`에 썼다. **사용자 지시로 테스트와 verify는 돌리지 않았다.**
- Step 4 결정을 반영했다(ADR-047): 빈 그리퍼 확인과 dry watchdog, stages 최소값, `full_task`(pilot_report 8번이 계산), `reset.teleop_step_rad`, `noise_clip` 3.0, `data/unify_task`.
- resolution.md 집계를 바로잡았다(해소 18, 부분 해소 8).
- Gemini recheck 2(변경 항목만, exit 0): 결론은 진입 불가. 새 지적 S-01~S-11 중 S-04, S-06, S-07, S-09, S-11을 고쳤고 나머지는 코드 근거로 결함 아님 또는 [결정 필요](S-10)로 판정했다(resolution.md §7).

### 결정
- ADR-047.

### 다음 할 일
- [ ] 전체 `./verify.sh`를 돌려 새 테스트를 포함해 확인한다(미실행)
- [ ] safety.yaml의 null 값(`reset.teleop_step_rad`, `full_task`, 기존 한계값)을 파일럿 데이터로 채우고 승인한다
- [ ] push와 PR(승인 후)

## 2026-12-15 (화) — 전체 verify와 recheck 3

### 한 일
- 사용자 허가로 테스트와 `./verify.sh`(mock만)를 돌렸다. 1회차 e2e 5 실패(사전계산 safety 기본값, e2e 하네스 수정), 2회차 e2e 10 실패(LeRobot `Robot.__del__`의 disconnect, `HoldRby1`에서 막음), 3·4회차 전부 통과. 최종 `f41d8c6`: 단위 197 OK, smoke OK, e2e 10/10.
- S-10 결정 반영: `target_noise`·`exploration_noise` 0.5(rl.yaml 한 값, ADR-048).
- Gemini recheck 3(S-01, S-02, S-03, S-05만): 세 건 동의, S-05 부분 동의. 새 지적 T-01(cancel 예외 시 미확인 정지)을 고쳤다.

### 결정
- ADR-048.

### 다음 할 일
- [ ] PR(승인 후)
- [ ] 파일럿 녹화 → `pilot_report --port`로 safety.yaml 값 계산 → 승인 → dry
- [ ] K24(`cancel_control` 이중 호출) 확인, H-02·H-03·H-04 결정

## 2026-12-15 (화) — 녹화 세션 이름, 최종 verify, review-fixes 이동

### 한 일
- 같은 `--dataset.repo_id`/`--dataset.root`로 다시 녹화하면 래퍼가 "이미 있다"로 멈추던 문제를 mock 두 번 실행으로 재현했다. LeRobot `DatasetRecordConfig.stamp_repo_id`(`third_party/lerobot/src/lerobot/configs/dataset.py:78-89`, 호출 `lerobot_record.py:462`)를 그대로 불러 새 세션마다 `_%Y%m%d_%H%M%S`를 root에 붙이게 했다. rby1-lerobot에는 자체 태그 코드가 없다. 별도 기록(`_resfit_meta`의 JSON·NPZ)도 태그가 붙은 폴더를 따른다. 이어 녹화(`--resume=true`)는 태그가 붙은 root를 그대로 쓴다(`55344af`).
- 세션 병합 도구 `rby1_resfit.data.merge_sessions`: LeRobot 공식 `merge_datasets`로 합치고 별도 기록의 에피소드 번호와 torque 파일 이름을 새 번호로 바꾼다. 절차는 `docs/05` §6. 회귀 테스트 `test_same_arguments_twice_record_into_new_stamped_folders`(수정 전 래퍼에서 실패 확인), e2e 1번을 녹화 2회→병합으로 바꿨다.
- `docs/05` §7-1 빈 그리퍼 확인 명령이 옛 지시문과 `--stage.config` 누락으로 래퍼에 거부되던 문서 오류를 고쳤다.
- 문서의 통합 브랜치 이름을 review-fixes로 고쳤다(Gemini 원문 기록과 사용자 파일 `GEMINI_CROSSVAL.md`는 그대로).
- 깨끗한 HEAD `55344af`에서 `./verify.sh` 전체 통과: 단위 198 OK, smoke OK, e2e 10/10.
- H-02·H-03·H-04를 조사했다(H-02 mock에서 키프레임이 원본 간격 그대로임 확인, H-04는 LeRobot 0.6.2에서 `finalize()`가 `finally`에 있어 해당 없음 확인).

### 결정
- ADR-049.

### 다음 할 일
- [ ] integration/final을 review-fixes 위 병합 커밋으로 옮겨 push하고 integration/final 삭제(사용자 지시, 이 기록 직후)
- [ ] H-02·H-03·H-04 결정(12/16 π0.5 변환·학습 전, 사용자)
- [ ] UPC 설치본 lerobot_record.py에서 `stamp_repo_id`와 `finally`의 `finalize()` 확인(파일럿 P0)
- [ ] 파일럿 녹화 → `merge_sessions` → `pilot_report --port`로 safety.yaml 값 계산 → 승인 → dry

## 2026-12-17 (목) — 87개 평가, 공식 LeRobot 경로로 정리(ADR-051)

### 한 일
- `feature/recording-review-fixes`(9b2920c), HF `soominb/vlarl_real`(rev 4c3771a, 87개, 79,599프레임), 학습 패키지 `vlarl87-a100`을 코드 수정 없이 평가했다. 구조·정합성 87/87 통과, 엄격 QA는 30개만 채택(56개 주기 탈락, EP 34 `q` 중단).
- review-fixes를 9b2920c로 fast-forward한 뒤 공식 LeRobot과 같게 고쳤다.
  - 녹화: 래퍼의 Hub 기본값과 `hub_sessions.py`·`--stage.hub_layout` 삭제. 업로드는 `lerobot_record.record()`의 `push_to_hub`(기본 true, private None). JSON `dataset_root`는 폴더 이름만. `lerobot_version`은 실제로 불러온 소스의 버전.
  - 실장비 녹화에서 `--robot.*` 안전 한계 옵션 거부(docs/08 §7).
  - `merge_sessions --push_to_hub`, provenance는 폴더 이름.
  - QA·`pilot_report`: 주기 기준은 `timing_warning`(채택 유지). `q` 중단 시연은 `edit_stage_meta`로 판정하면 `outcome_source=manual`로 채택.
  - `third_party/lerobot` `camera_realsense.py`를 원본으로 되돌리고 `rby1_resfit/robot/camera_stamps.py`로 옮김(`HoldRby1`에만 적용). converter 변경과 함께 `docs/02` §10에 기록.
  - 테스트·e2e: 기본 업로드 반영, 실제 녹화 테스트에 `--dataset.push_to_hub=false`. 사용자 선택으로 **테스트는 실행하지 않았다**(정적 컴파일만).
- 문서: `recording_options.md`, README 두 개, `docs/05`, `docs/06`(추론 `--task`는 `robot.yaml` `task_prompt`).
- Gemini 교차검증(`docs/crossval/reviews/gemini_recheck_adr051_20261217.md`, P0 없음, P1 4·P2 4·P3 1). 처리:
  - 고침: U-02(안전 필드에 `action_mode`, `ee_dt`, 유지 시간·점프 임계·게인 추가, `*.config_path` 거부), U-04(데이터셋 밖 `meta_dir`면 업로드 안내에 "올라가지 않음" 표시), U-05(c)(`merge_sessions` 폴더 이름을 `resolve()` 후 사용), U-06(모의 녹화 표준 ID 검사에서 시각 꼬리 제거), U-07(`merge_sessions --push_to_hub` 형식 검사를 병합 전에).
  - 결함 아님: U-01(`timing()`이 `dt_max_ms`를 반환, `validate_timing` 참조 없음), U-08(테스트 ID는 `team/vlarl`).
  - 유지: U-03(`--dataset.root`에도 시각을 붙이는 것은 ADR-049 결정. 공식은 같은 root 재실행 시 거부), U-05(a)(b)(이전 세션 JSON의 절대경로·`note`는 업로드 전 사용자가 확인. 문서에 안내), U-09(P3, 동일성 검사로 오용 차단).
  - 재확인(`gemini_recheck_adr051b_20261217.md`): 9건 중 동의 7, 부분 동의 2(U-01·U-05, 첨부 밖 파일 미확인), 새 P0/P1 없음, 푸시 가능.

### 결정
- ADR-051.

### 다음 할 일
- [ ] EP 34 영상 확인 후 `edit_stage_meta --success true|false`(GPU 서버 작업 사본)
- [ ] UPC에서 `./rby1-record --mock … --dataset.push_to_hub=false`로 1개 확인(사용자)
- [ ] GPU 서버: 학습 패키지의 87개 전용 예외 없이 `qa_episodes` → 변환 → norm stats → train(smoke 먼저)
- [ ] 단위 테스트·verify.sh(사용자 허가 시)
