# Gemini 교차검증 처리 결과 (Pass 3)

- 작성: Claude Code, 2026-12-15, 브랜치 `integration/final`
- 입력: `docs/crossval/reviews/gemini_blind_area_*_20261215.md`(12개), `gemini_merge_*_20261215.md`(4개)
- 집계: Pass 1은 P0 23건, P1 55건. Pass 2에서 새로 나온 P0/P1은 MB 8건, M1~M3 11건이다.
- 회귀 테스트: `rby1_resfit/tests/crossval_gemini/`(verify의 `unittest discover`가 찾도록 테스트 루트 아래에 둠)
- 테스트 실행 범위:
  - 수정마다 관련 모듈만 돌렸다.
  - 사용자 지시(2026-12-15)로 `bcaf8c1` 이후에는 테스트를 돌리지 않았다. 이후 커밋은 문서뿐이다.
  - recheck 전 전체 verify는 돌리지 않았다. `docs/merge/verify_result.md`는 `578e7f0` 기준(149 OK, e2e 10/10)이다.

## 1. 수정한 것

| 묶음 | 지적 ID | 처리 | 커밋 | 테스트 |
|---|---|---|---|---|
| K1 불변식 위반이 F8로 삼켜짐 | A-02 B-02 D-04 E-12 F1-06 G-05 | 첫 명령 뒤의 zero 검사 위반과 잘못된 residual(비유한 dx 포함)은 `SystemFault`(무효 x)로 처리한다 | 733e44c | test_collect, test_robot_run(기존) |
| K3 행동 정규화 clamp | B-01 C1-01 C2-02 | `_normalize_action`의 `[-1,1]` clamp를 제거했다(ADR-046) | a3cb4af | test_rl(기준식 갱신) |
| K6 연속 추론 정지 시간 | A-07 E-02 G-01 F1-10 | 게이트가 켜질 때의 재추론까지 두 지연을 합해 `max_pause`로 검사한다 | 733e44c | test_collect(기존) |
| K7 관측 신선도 | E-01 E-04 G-02 G-06 | `observe`가 고장으로 판정하기 전에 새 샘플을 최대 10번(주기/10 간격) 다시 읽는다 | 733e44c | test_robot_env(기존) |
| K8 π0.5 그리퍼 범위 | A-03 | chunk의 그리퍼 채널을 `[0,1]`로 자른다(플러그인 송신 clip과 같음, ADR-046) | a3cb4af | test_pi05_protocol, test_integration(기존) |
| K10 녹화 중 DB 쓰기 | A-01 | 읽기 전용 `configure()`를 `RecordingRby1`로 옮겼다 | 733e44c | test_record_safety(기존) |
| K14 precompute 게이트 기준 | A-11 D-03 E-07 | `--safety`의 기본값을 `configs/safety.yaml`로 했다 | a3cb4af | 미실행(인자 기본값만 변경) |
| K15 성공 판정 우선순위 | D-06 E-06 I-01 M2-01(일부) | 전체 작업은 운영자 성공이 게이트 실패보다 우선한다. 게이트가 켜지지 않은 성공도 기록하고, full.csv는 빈 `residual_on_step`을 허용한다 | 733e44c, d33eebc | test_collect, test_robot_run(갱신), crossval `test_evaluation_records` |
| K19 dx 폭 | A-10 D-07 E-09 | `FullTaskPreview`의 0 residual 폭을 actor 출력 폭(3+회전축)에 맞췄다 | a3cb4af | test_integration(기존) |
| K20 실로봇 송신 허가 | F1-01 | `_send`가 `allow_real` 없는 실로봇 송신을 거부한다 | 733e44c | test_robot_env(기존) |
| K21 송신 직후 정지 | F1-02 | `SafetyStop`을 둔다. 명령을 보냈지만 전이가 없는 정지는 F8로 기록하고 전이는 0이다 | 733e44c | test_robot_run(기존) |
| K22 리셋 예외 | F1-03 F2-02 | 리셋 예외에서는 정지하고 알린 뒤 세션을 유지한다 | 733e44c | test_robot_run(기존) |
| K23 정지 순서 | F1-04 | cancel이 성공한 뒤에 `_moving`을 해제한다. 이동·텔레옵 예외는 먼저 정지한다 | 733e44c | test_robot_env(기존) |
| K25/K26 watchdog | F1-07 G-08 G-09 | 죽은 프로세스는 `require()`에서 고장으로 본다. `close()`는 join 2 s 뒤 terminate한다. arm에 실패하면 정리한다 | 733e44c | test_robot_env(기존) |
| K28 dry 기록 TypeError | F2-01 J-01 M3-06(1) | `run_dry`가 `stage` 키를 돌려주지 않는다 | 733e44c | test_robot_run(기존). dry 전용 회귀 테스트는 없음 |
| K29 승인 문자열 | F2-03(일부) F1-09 | 자리표시자 승인자(대소문자 무관)와 ISO가 아닌 날짜를 거부한다 | e7831b2 | crossval `test_safety_file` |
| K31 safety 값 검증 | F2-05 F1-09 | 부호와 순서는 이미 `Limits`(`safety/checks.py:38-56`)와 `Rule`(`stage_detector.py:23-30`)이 검사한다. `rotation_axes` 검증을 추가했고, YAML 1.1의 맨 `off`도 받는다 | e7831b2 | crossval `test_safety_file` |
| K34 설정 바인딩 | F2-08 J-02 I-09 | 단계 키에 robot.yaml digest를 넣었다. A/B 바인딩에 code, config, prompt를 넣었다 | 733e44c | test_robot_run(기존) |
| K37 교환 대기 | C2-01 G-10 M1-01 MB-05 | `receive(timeout=…)`가 복사 실패 중에도 시한을 지킨다. ssh는 BatchMode, ConnectTimeout=10으로 돈다. 실행기의 기본 동작(무기한 대기, `q`로 종료)은 사용자 결정대로 유지한다 | afa22c4 | crossval `test_learner_io` |
| K38 중간 체크포인트 충돌 | C2-03 | 학습 시작 전에 같은 stem의 `.epNNNNNN.pt`가 있으면 거부한다 | afa22c4 | crossval `test_learner_io` |
| K42 녹화 q 덮어쓰기 | H-05 | 판정 뒤 리셋 구간에서 누른 `q`는 판정을 유지하고, QA가 거부하는 `q` 표시도 남기지 않는다. 녹화 중 `1q`→aborted는 기존대로다 | 583cf9a | crossval `test_recording_outcome`, test_record_safety |
| K44 블라인드 콘솔 | I-03 M3-06(3) | blind A/B 콘솔은 사유를 숨긴다("사유는 실행 기록에") | 733e44c | test_robot_run(기존) |
| K47 시작 오차 NaN | I-06 | 비유한 오차는 `null`로 기록한다(엄격 JSON 유지) | d33eebc | crossval `test_evaluation_records` |
| K48 full 혼합 | I-08 | 한 run의 full 기록에 code, safety, 체크포인트가 섞이면 `export_full`이 거부한다 | d33eebc | crossval `test_evaluation_records` |
| K49 코드 버전 범위 | J-03 F2-09 M2-04(일부) | git이 있을 때만 git을 쓴다. 해시 범위에 rby1-lerobot과 LeRobot src를 넣었고 추적하지 않는 파일 내용도 해시한다. deploy_stamp도 같은 범위다 | 733e44c | test_deploy_stamp |
| K12 task_index | D-05 H-01(QA 부분) | QA가 에피소드 자기 task의 index(meta/tasks.parquet)를 받는다 | bcaf8c1 | crossval `test_qa_task_index` |
| K50 런북 `~` | J-04 | 큰따옴표 안의 `~`를 `$HOME`으로 바꿨다 | 046d4e1 | – |
| K51 README mock | J-05 | mock 기록 위치, 재실행 시 뒤 단계 취소, 증거 경로(`~/rb_runs/mock`)를 고쳤다 | 046d4e1 | – |

## 2. 결함이 아님(근거)

| 묶음 | 지적 ID | 근거 |
|---|---|---|
| K2 거부된 제안 미기록 | A-05 B-03 | 버퍼의 `a_exec`는 안전 모듈을 통과해 실제로 보낸 명령이다(`.claude/rules/resfit-rl.md`, docs/07). 보내지 않은 제안은 넣지 않는다. 주석을 정정했다(733e44c) |
| K4 timeout 종료 | A-04 B-04 D-02 C2-04 | 공식 `done = terminated \| truncated`(`train_residual_td3.py:954`). docs/07 표에 이미 있다 |
| K5 float32 합성 | B-05 M1-02 | `ChunkPolicy`가 float32로 고정한다(`pi05_client.py` `np.asarray(..., dtype=np.float32)`). e2e 6에서 zero 단계가 비트 단위로 같았다 |
| K9 그리퍼 상태 범위 | A-08 | 플러그인이 관측을 `[0,1]`로 자른다(`gripper.py:210`) |
| K11 램프 재시작 | A-06 | 시도 전 텔레옵 경로가 `restart_ramp`를 거친다. 리셋은 저속 관절 이동이다 |
| K13 시연 경계 | D-01 | docs/05 기준대로다(경계가 어긋나면 note 필수) |
| K16 gate.empty | E-03, M2-01(낙하) | 승인자가 정하는 값이다(off 또는 측정값). 닫힌 조 낙하 감지는 이 값을 정할 때 결정한다 |
| K17 게이트 횟수 | E-05 | 히스테리시스는 관측 단위로 센다(설계) |
| K33 zero 증거 | F2-07 I-07 | 다른 채널은 invalid residual 검사가 막는다(K1에서 무효로 처리) |
| K36 state·q 일관성 | G-07 | `RecordingRby1`이 관측에 쓴 샘플을 보관한다 |
| K43 eval 시작 자세 | I-02 | 실로봇 ab는 시작 자세 목록이 필수다(ADR-044). eval은 선택이다 |
| K45 base/eval 경로 동일성 | I-04 | zero 단계가 실행 중에 0 초기화 `eval` 제안과 `base`의 비트 단위 동일성을 검사한다(`episode_runner` `zero_required`) |
| MB-02 grad clip | MB-02 | `learner.py:402, 425`에 1.0 clip이 있다 |
| MB-04 리셋 작업공간 | MB-04 | 리셋은 작업공간 검사를 일부러 건너뛴다(ADR-038, `checks.py:81-88`) |
| MB-06 key_listener | MB-06 | `operator.py`가 아직 쓴다. 다만 M3-01은 §3에 남겼다 |
| MB-08 system_faults | MB-08 | `healthy()`가 system_fault를 거부한다(`robot_run.py:117`) |
| M3-02 ab 시작 자세 | M3-02 | f7ada09에서 필수로 바꿨다(ADR-044) |
| M3-04 rl digest | M3-04 | `init.pt`가 learner config를 묶는다 |
| MB-07 결정 주체 | MB-07 | ADR-044는 사용자 확정이다. 순서 기록이 없을 때 제외하는 것만 Claude의 선택이다(ADR-044에 표기). third_party 변환기는 §4에 남겼다 |
| M3-06 검증 공백 | M3-06 | (1)과 (3)은 위에서 수정했다. (2) full `--checkpoint`의 게이트 전환은 `test_full_task_turns_the_residual_on_after_the_regrasp`가 검사한다 |

## 3. 미수정(테스트 중단으로 남김)

사용자 지시로 테스트를 멈춘 뒤라 코드를 더 바꾸지 않았다. 고치려면 테스트 실행 허가가 필요하다.

| ID | 심각도 | 내용 | 제안 |
|---|---|---|---|
| E-08 | P1 | `Rby1Env.grip_target`이 0.5로 판단한다(`rby1_env.py:191`). `gate.close`를 0.5보다 크게 승인하면 쥔 커넥터를 첫 리셋에서 열 수 있다 | 경계를 `rule.close`로 받는다. 또는 `gate.close ≤ 0.5`를 승인 조건으로 둔다 |
| M3-01 | P1 | `robot_run`의 `StdinKeyListener`가 ESC 시퀀스를 거르지 않는다(`key_listener.py:46`). 기능키(F5 `\x1b[15~`)의 `1`이 성공으로 들어갈 수 있다 | 같은 read 안에서 ESC 뒤 바이트를 버린다(`RecordingKeys`처럼) |
| M3-03 C2-07 | P1 | `retention.best_evaluated`가 1/1을 9/10보다 높게 친다. 최고 체크포인트가 지워질 수 있다 | Wilson 하한으로 순위를 매긴다(새 파라미터 없음) |
| M2-02 | P1 | actor 확인이 로봇 접속 뒤에 일어난다 | `check_actor`를 접속 전으로 옮긴다 |
| F2-13 | P1(m2 상향) | dry에서 watchdog을 켜지 않는다 | dry에도 arm/disarm |
| F2-06 | P1 | `DRY_BLOCKING` 문자열 판정을 고정하는 테스트가 없다 | 테스트 추가 |

## 4. [결정 필요] / [미확인]

| 묶음 | 지적 ID | 내용 |
|---|---|---|
| K24 | F1-05 G-04 | [미확인] `cancel_control`을 두 번 부를 때 SDK 반환값과 동작 |
| K27 | B-09 F1-08 | [결정 필요] 전체 작업과 정렬 구간이 작업공간 박스 하나를 같이 쓴다 |
| K29 일부 | F2-03 | [결정 필요] `stages`(dry 초, 시도 수)의 최소값(안전 파라미터) |
| K30 | F2-04 MB-01 | [결정 필요] dry가 서보 전원을 켜고 그리퍼를 호밍한다. 사양은 "읽기 전용"이다(ADR-039). 호밍을 dry 전에 할지 정해야 한다 |
| K35 | G-03 MB-03 | [미확인]/[결정 필요] 관측 시각을 호출 시각으로 합성한다(SDK 타임스탬프 사용 여부) |
| K12 변환기 | H-01 MB-07 | [결정 필요] 공식 변환기(`third_party/lerobot_conversion/convert_v3_to_v2.py:155`)가 `total_tasks != 1`을 거부한다. 지시문이 섞인 v3나 두 데이터셋의 병합은 변환기 수정(승인 필요)이나 별도 병합 도구가 필요하다 |
| K39 | H-02 | [결정 필요] 변환기 pict_type(third_party) |
| K40 | H-03 | [결정 필요] 영상 해시(third_party/openpi) |
| K41 | H-04 | [미확인] align_only finalize |
| K46 | I-05 | [결정 필요] 전체 작업의 `max_steps`(별도 안전 파라미터) |
| noise_clip | C1-02 B-07 M1-03 | [결정 필요] `noise_clip 1.5`(unit 공간 6σ). 공식은 0.3. 안전 파라미터라 승인이 필요하다 |
| C1-05 | C1-05 | [결정 필요] actor_lr, Adam/AdamW, critic_warmup, target Q clip이 공식과 다르다 |
| ADR-043 | – | [결정 필요] 리셋 도달 허용오차 1e-6과 텔레옵 스텝(`limits.step`)이 실경로에 있다 |
