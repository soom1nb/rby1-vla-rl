# Gemini 교차검증 처리 결과 (Pass 3)

- 작성: Claude Code, 2026-12-15, 브랜치 `review-fixes`
- 입력: `docs/crossval/reviews/gemini_blind_area_*_20261215.md`(12개), `gemini_merge_*_20261215.md`(4개)
- 집계: Pass 1은 P0 23건, P1 55건. Pass 2에서 새로 나온 P0/P1은 MB 8건, M1~M3 11건이다.
- 회귀 테스트: `rby1_resfit/tests/crossval_gemini/`(verify의 `unittest discover`가 찾도록 테스트 루트 아래에 둠)
- 테스트 실행 범위:
  - 수정마다 관련 모듈만 돌렸다.
  - 사용자 지시(2026-12-15)로 `bcaf8c1` 이후에는 테스트를 돌리지 않았다. 이후 커밋은 문서와 §5의 watchdog 순서 수정(R-01, 미검증)이다.
  - recheck 전 전체 verify는 돌리지 않았다. `docs/merge/verify_result.md`는 `578e7f0` 기준(149 OK, e2e 10/10)이다.
  - §6(Step 3–4)의 수정과 회귀 테스트는 사용자 지시("테스트는 이제부터 하지 마")로 **작성만 하고 실행하지 않았다**. 전체 verify도 돌리지 않았다.

## 1. 수정한 것

| 묶음 | 지적 ID | 처리 | 커밋 | 테스트 |
|---|---|---|---|---|
| K1 불변식 위반이 F8로 삼켜짐 | A-02 B-02 D-04 E-12 F1-06 G-05 | 첫 명령 뒤의 zero 검사 위반과 잘못된 residual(비유한 dx 포함)은 `SystemFault`(무효 x)로 처리한다 | 733e44c | test_collect, test_robot_run(기존) |
| K3 행동 정규화 clamp | B-01 C1-01 C2-02 | `_normalize_action`의 `[-1,1]` clamp를 제거했다(ADR-046) | a3cb4af | test_rl(기준식 갱신) |
| K6 연속 추론 정지 시간 | A-07 E-02 G-01 F1-10 | 게이트가 켜질 때의 재추론까지 두 지연을 합해 `max_pause`로 검사한다 | 733e44c | test_collect(기존) |
| K7 관측 신선도 | E-01 E-04 G-02 G-06 | `observe`가 고장으로 판정하기 전에 새 샘플을 최대 10번(주기/10 간격) 다시 읽는다 | 733e44c | test_robot_env(기존) |
| K8 π0.5 그리퍼 범위 | A-03 | chunk의 그리퍼 채널을 `[0,1]`로 자른다(플러그인 송신 clip과 같음, ADR-046) | a3cb4af | test_pi05_protocol, test_integration(기존) |
| K10 녹화 중 DB 쓰기 | A-01 | 읽기 전용 `configure()`를 `RecordingRby1`로 옮겼다. **되돌림(4181a72)**: X의 녹화 경로가 실로봇에서 동작함을 사용자가 확인했다. 플러그인 configure가 쓰는 저역통과 값은 프로젝트 값 5 Hz와 같다(ADR-047) | 733e44c, 4181a72 | test_record_safety(기존) |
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

## 3. Pass 3에서 미수정이던 P1

모두 §6에서 고쳤다(테스트 작성, 미실행).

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

§6에서 결정·반영한 것: K27, K29 일부, K30, K35, K12 변환기, K46, noise_clip, ADR-043(ADR-047). 남은 것: K24(이중 cancel의 SDK 동작 [미확인]), K39, K40, K41, C1-05.

## 5. Recheck 결과(`reviews/gemini_recheck_pass3_20261215.md`)

입력은 이 문서와 `f7ada09..ce96f8d` diff이고, xreview exit 0(무결성 경고 없음)이었다.

- Gemini 결론: 실로봇 RL 진입 **불가**. 새 P0 2건(R-01, R-02)과 §3·§4 미결이 이유다.
- §1 판정(Gemini 기준):
  - 해소 18건: K1 K3 K8 K10 K14 K19 K20 K21 K29 K31 K34 K37 K38 K47 K48 K12 K50 K51 (처음 보고에서 16건으로 잘못 셌다)
  - 부분 해소 8건: K6 K7 K15 K22 K25/26 K28 K42 K44 (처음 보고에서 7건으로 잘못 셌다)
  - 새 결함 2건: K23→R-02, K49→R-04

| ID | Gemini | Claude 판정 | 근거·처리 |
|---|---|---|---|
| R-01 | P0 [의심] | **맞음(Claude가 만든 회귀), 수정** | 감시 프로세스는 한계 정지(-1)나 정지 키(2) 뒤 `cancel_control`을 부르고 끝난다(`watchdog.py:43-53`). 733e44c가 "자식 종료" 검사를 먼저 둬서 정상 한계 정지가 F8이 아니라 무효(x)가 됐다. 순서를 실패(<-1) → 정지(-1, 2) → 자식 종료로 바꿨다. **테스트 미실행** |
| R-02 | P0 | 맞음, P1로 봄, **§6에서 수정** | `cancel()`이 예외를 내면 `except` 안의 `stop()`이 다시 예외를 내서 세션이 끝나고 그 시도의 기록이 빠진다. 로봇은 명령 유지 1 s(ADR-041)로 멈추므로 안전 우회는 아니다. 정지 실패를 기록하고 세션을 유지하는 처리가 필요하다(테스트와 함께) |
| R-03 | P1 [의심] | 결함 아님 | `end_loop()`는 `_resetting = True`로 둔다(`stage_recorder.py:132`). `False`로 바꾸는 것은 다음 녹화의 `start_loop(recording=True)`뿐이다. 리셋 루프가 끝나도 `begin_save()`에서 `_kept`가 유지된다 |
| R-04 | P1 | (1) 맞음, P2로 봄, **§6에서 수정**. (2) 해당 없음 | (1) `ls-files`에 `-z`가 없어 한글 이름의 추적 외 파일이 있으면 해시에 실패한다. 그러면 스탬프로 가거나 `unknown`이 되고, `unknown`이면 실행을 거부한다(안전한 쪽). (2) 서브모듈이 0개다 |
| R-05 | P1 | 결함 아님 | `KeyboardInterrupt`는 `robot_run` `main`의 `finally: ctx.env.stop()`에서 정지한다. 송신이 끊기면 명령 유지 1 s로도 멈춘다 |
| R-06 | P2 | **§6에서 수정** | `close()`에 `kill` 대비가 없다. `observe` 재시도는 최대 한 주기(33 ms)라 heartbeat(`max_pause`)에 영향이 없다 |
| R-07 | P2 | 문구만 차이 | 운영자 성공 우선은 모든 모드에 적용된다(정렬 구간도 같은 규칙). ADR-046 문구는 전체 작업 기준으로 썼다. 게이트 실패의 조기 종료는 기존 설계다 |

§5 반박 3건:
- M3-06: 검증 공백 지적을 받아들인다. dry와 blind 콘솔 전용 테스트가 없다.
- K17: 관측 주기가 SDK 상태 주기를 따른다는 지적이다. [미확인]으로 둔다.
- K45: 타이밍까지 같다는 보장은 없다는 지적을 받아들인다(`zero`는 값만 같은지 검사한다).

Recheck 뒤의 R-01 수정은 다시 recheck하지 않았다.

## 6. Step 3–4 반영(2026-12-15, 테스트 작성·미실행)

회귀 테스트는 `rby1_resfit/tests/crossval_gemini/`의 `test_watchdog_order`, `test_operator_paths`, `test_env_inputs`, `test_offline_tools`다. **하나도 실행하지 않았다.**

| ID | 처리 | 파일 | 테스트(미실행) |
|---|---|---|---|
| R-01 | 26b7690의 순서(실패 → 정지 → 자식 종료) | `safety/watchdog.py` | `test_watchdog_order` |
| R-02 | `_halt`·`_disarm`은 실패를 알리고 문자열로 돌려준다. 리셋은 세션을 유지한다. 시도 중 정지·watchdog 종료가 실패하면 그 시도를 무효(x, system_fault)로, 시도 밖이면 `stop_error`로 남긴다 | `executor/robot_run.py` | `test_operator_paths.HaltDisarm` |
| E-08 | 리셋 그리퍼 목표의 경계를 `gate.close`(pilot_report `g_close`)로 받는다. 값이 없으면 거부한다. g_empty는 쥔 상태와 빈 상태가 모두 g_close 아래라 쓰지 않는다 | `executor/rby1_env.py` | `test_env_inputs.GripThreshold` |
| M3-01 | `escape()`가 CSI·SS3 시퀀스를 끝 바이트까지 버린다. ESC 뒤의 일반 문자(`s` 포함)는 그대로 넘긴다. 0.1 s 입력이 없으면 남은 시퀀스를 버린다 | `data/key_listener.py` | `test_env_inputs.EscapeSequences` |
| M3-03 C2-07 | 95% Wilson 하한으로 순위를 매긴다. 같으면 뒤 스냅샷 | `rl/retention.py` | `test_offline_tools.WilsonRanking`. 기존 동점 테스트는 2/4 대 2/4로 바꿨다 |
| M2-02 | actor 파일 확인을 로봇 접속 전에 한다. `run_attempt`는 actor의 정렬 규칙이 safety.yaml gate와 다르면 거부한다 | `executor/robot_run.py`, `executor/session.py` | `test_operator_paths.PreConnectOrder` |
| F2-13 | dry도 watchdog을 켠다. `s`의 정지 확인을 `watchdog_stop`에 남기고, `False`면 dry 실패다. `s` 없는 watchdog 정지는 system 사건이다 | `executor/robot_run.py`, `executor/rby1_env.py`(`arm(check_only=True)`) | `test_operator_paths.DryVerdict` |
| F2-06 | `TORQUE_CURRENT`, `ZERO_CHECK`를 상수로 공유한다 | `safety/checks.py`, `executor/episode_runner.py` | `test_operator_paths.SharedReasons` |
| K30 F2-04 MB-01 | 접속 전에 "양손 그리퍼가 비어 있는가?"를 묻는다(ADR-047). SDK `GetState`는 전원 검사가 없지만 무전원 값의 유효성은 [미확인] | `executor/robot_run.py` | `PreConnectOrder` |
| K35 G-03 | 실로봇 관측 시각을 가장 오래된 카메라 프레임의 캡처 시각으로 한다(`latest_timestamp` = `perf_counter`, `third_party/lerobot/src/lerobot/cameras/realsense/camera_realsense.py:699,709` [확인됨]) | `executor/rby1_env.py`, `robot/mock_rby1.py` | `test_env_inputs.CameraTime` |
| K24 G-04 | 송신이 `SystemFault`로 실패하면 watchdog을 다시 확인해, watchdog이 멈춘 것이면 F8(Rejected)로 본다. 이중 cancel의 SDK 동작은 여전히 [미확인] | `executor/rby1_env.py` | `test_env_inputs.SendRace` |
| K6 나머지 | 정지 시간 검사에 직전 송신부터의 경과를 넣는다 | `executor/episode_runner.py` | 없음 |
| K7 나머지 | 관측 재시도 중에도 heartbeat를 보낸다 | `executor/rby1_env.py` | 없음 |
| K15 R-07 M2-01 | 전체 작업에서는 게이트 실패를 `notes.gate_failure`로만 남기고, 정렬 이탈·chunk 재설정으로 시도를 끝내지 않는다. 정렬 구간에서는 게이트 실패가 F8과 성공을 덮지 않는다 | `executor/episode_runner.py` | 없음 |
| K27 B-09, K46 I-05 | `safety.yaml` `full_task`(박스 4개, max_steps). 값은 `pilot_report --port` 8번 항목이 계산한다. null이면 실로봇 full 거부 | `safety/config.py`, `configs/safety.yaml`, `tools/pilot_report.py`, `executor/robot_run.py` | `test_offline_tools.FullTaskBox`, `SafetySections` |
| K29 F2-03 | stages 최소값 dry 30 s, base_only 10, zero 10. 작으면 실로봇 거부 | `safety/config.py`, `executor/robot_run.py` | `SafetySections.test_stage_floors` |
| ADR-043 | 1e-6은 명령끼리의 비교라 유지. 텔레옵 스텝은 `reset.teleop_step_rad`(null, [결정 필요]) | `safety/config.py`, `executor/rby1_env.py`, `executor/robot_run.py` | `SafetySections.test_teleop_step_is_its_own_positive_value` |
| noise_clip | 1.5 → 3.0(공식 0.3 / 공식 action_scale 0.1). 근거는 `docs/07` §5 | `configs/rl.yaml`, `rl/learner.py` | 없음 |
| K12 변환기 H-01 MB-07 | 공식 변환기는 그대로. `data/unify_task`가 사본에서 지시문만 하나로 바꾼다(`docs/05` §6) | `data/unify_task.py` | `test_offline_tools.UnifyTask` |
| R-04 | `ls-files -z` | `executor/robot_run.py`, `tools/deploy_stamp.py` | 없음 |
| R-06 | terminate 뒤에도 살아 있으면 kill | `safety/watchdog.py` | `test_watchdog_order` |

## 7. Recheck 2 결과(`reviews/gemini_recheck_pass4_20261215.md`)

입력은 §5–§6 발췌와 `ce96f8d..HEAD` diff이고, xreview exit 0(무결성 경고 없음)이었다. 테스트는 돌리지 않았으므로 Gemini는 새 테스트를 정적으로만 판정했다(통과 예상 19, [미확인] 5, 실패 예상 0).

- Gemini 결론: 지금 커밋으로는 dry → base_only → zero 진입 **불가**. 이유는 S-01~S-05와 테스트 미실행이다.
- §6 판정: 해소 12(R-01 R-04 R-06 E-08 M3-01 M3-03 F2-06 K30 K6 K7 K15 K29), 부분 해소 10(R-02 M2-02 F2-13 G-03 G-04 K27/K46 ADR-043 noise_clip unify_task A-01 되돌림)

| ID | Gemini | Claude 판정 | 근거·처리 |
|---|---|---|---|
| S-01 | P0 [의심] | 결함 아님 | 필수 섹션 검사는 `SECTIONS`(`safety/config.py:34`)만 돈다. `full_task`는 없어도 되고 null이면 `None`이다 |
| S-02 | P0 [의심] | 결함 아님 | `Rby1Env.disarm`은 `close()` 전에 `self.watchdog = None`으로 둔다(`rby1_env.py:156-159`) |
| S-03 | P1 [의심] | 결함 아님 | `check_reset`이 `np.minimum(limits.step, step)`으로 자른다(`safety/checks.py:91`) |
| S-04 | P1 | 맞음, 수정 | dry에서 `s`를 받으면 `operator.begin()`을 재무장 전에 부른다. 재무장 실패는 system 사건과 `watchdog_stop=False`로 남기고 dry를 끝낸다. `s`가 검사 사이에 들어와 그 프레임 관측을 놓치는 경우는 dry 실패(재실행)로 남긴다 |
| S-05 | P1 [의심] | 결함 아님 | 감시 프로세스는 `status`를 -1/2/-2로 바꾼 뒤 `finally`에서 `cancel_control`을 부른다(`watchdog.py:31-53`). 송신이 cancel로 실패할 때는 status가 이미 바뀌어 있다 |
| S-06 | P1 | (1) 결함 아님, 그래도 실복사로 바꿈. (2) 맞음, 수정 | (1) `edit_stage_meta`는 임시 파일 + `os.replace`로 쓴다(`stage_recorder.py:54-57`). 별도 기록은 이제 실복사한다. (2) QA가 `original_task`를 `recorded_task`로 쓴다 |
| S-07 | P2 | 일부 수정 | 리셋 문구가 `_halt` 실패를 반영한다. 정지·watchdog 오류를 둘 다 남긴다. 무효로 바꿀 때 F8 필드를 지운다. 이중 `_halt`는 실패를 삼키지 않으므로 둔다 |
| S-08 | P2 [의심] | 결함 아님 | 테스트는 `HoldRby1.configure`와 `hold_rby1.CUTOFF`를 쓴다(`test_robot_env.py:161-172`). ab의 actor는 `--checkpoint`로 접속 전에 검사한다 |
| S-09 | P2 | NaN은 수정, 실기 갱신은 확인됨 | 비유한 시각을 거부한다. 플러그인이 `cam.async_read()`를 쓴다(`rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/rby1.py:585`) |
| S-10 | P2 [의심] | 단위 환산은 맞음, σ는 [결정 필요] | 공식 σ 0.05를 같은 방식으로 환산하면 0.5다. 우리 `target_noise`·탐색 noise는 0.25다. 사용자 결정 범위(noise_clip) 밖이라 바꾸지 않았다 |
| S-11 | P3 | 수정 | `unify_task`가 없는 열을 거부한다. `pilot_report` 8번은 전체 작업(`demo_type full`) 시연만 쓴다 |

S-04, S-06, S-07, S-09, S-11 수정(이 절의 커밋)도 테스트하지 않았다. 다시 recheck하지 않았다.

## 8. 전체 verify(사용자 허가, 2026-12-15, mock만)

| 실행 | HEAD | 결과 | 원인·처리 |
|---|---|---|---|
| 1 | `fe21e2a` | 단위 191 OK(crossval_gemini 9개 파일 포함), e2e 9/10. 5번 실패 | K14(`a3cb4af`)가 `precompute_base_actions --safety`의 기본값을 레포 `safety.yaml`로 바꿨다. 레포 값은 아직 null이라 `Incomplete`로 멈춘다. 의도한 동작이다(실데이터는 승인된 gate로 사전계산). e2e 5번이 mock safety 파일을 넘기도록 고쳤다(`e2e.py` item5). K14는 당시 테스트하지 않았다 |
| 2 | `c7ee596` | 단위 191 OK, e2e 9/10. 10번 "정지 경로 disconnect 0회" 실패(`disconnect` 1회) | LeRobot `Robot.__del__`(`third_party/lerobot/src/lerobot/robots/robot.py:76-85`)이 연결된 채 수거되는 로봇에 `disconnect()`를 부른다. `robot_run`은 설계상 disconnect하지 않으므로(ADR-036) 세션이 끝난 로봇 객체가 언제 수거되느냐에 따라 호출된다. 1회차 통과는 수거 시점 때문이었다. 실로봇에서는 종료·수거 때 툴 플랜지 전원이 끊길 수 있는 경로다(`hold_rby1.py` 모듈 설명). `HoldRby1.__del__`이 disconnect하지 않게 했다. 녹화 경로(`RecordingRby1`)는 그대로다. 회귀 테스트 `test_no_disconnect`(수정을 빼면 실패함을 확인). recheck 2의 결함 아님 판정 근거로 `test_recheck2_refutations`(S-01, S-02, S-03, S-05)를 추가했다 |
| 3 | `131909d` | **전부 통과**: 단위 196 OK(crossval_gemini 11개 파일 포함), smoke OK, e2e 10/10, exit 0 | – |
| 4 | `f41d8c6` | **전부 통과**: 단위 197 OK, smoke OK, e2e 10/10, exit 0. §9의 T-01 수정 포함 | – |
| 5(최종) | `55344af` | **전부 통과**: 단위 198 OK, smoke OK, e2e 10/10(1번은 같은 인자 녹화 2회→별도 세션 폴더→병합 검사 12/12), exit 0 | 녹화 세션 날짜·시간 태그와 `merge_sessions`(ADR-049) 반영 |

## 9. Recheck 3 결과(`reviews/gemini_recheck_pass5_20261215.md`)

대상은 recheck 2에서 Claude가 결함 아님으로 판정한 S-01, S-02, S-03, S-05다. 첨부는 3회차 verify 로그(`_prompts/recheck3_verify.log`), 근거 테스트, 판정 근거 코드다. xreview exit 0(무결성 경고 없음)이었다.

| ID | Gemini | 비고 |
|---|---|---|
| S-01 | 동의 | 근거 테스트가 실제 `load_safety`를 검사한다 |
| S-02 | 동의 | 근거 테스트가 실제 `Rby1Env.disarm`을 검사한다 |
| S-03 | 동의 | 근거 테스트는 `_joints`를 mock해 전달되는 상한만 본다. 실제 거부는 코드로 확인 |
| S-05 | 부분 동의 | 순서 설명은 맞다. 다만 `cancel_control()`이 예외를 던지는 경로가 남았다(T-01) |
| T-01 | P1, 맞음, 수정 | `_monitor`의 `cancel_control()`이 `False` 대신 예외를 던지면 `status = -3`을 건너뛰어, 확인되지 않은 정지를 `require()`가 F8(Rejected)로 본다. 지금도 `Watchdog.close()`가 비정상 종료 코드를 보고 시도를 x로 바꾸지만, 원인 지점에서 예외일 때도 -3을 남기게 했다(`watchdog.py`). 테스트 `S05StopOrder.test_unconfirmed_cancel_is_a_failure`(수정을 빼면 실패함을 확인) |
