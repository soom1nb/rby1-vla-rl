# 통합 계획 (Step 3, 개정 1)

작성 2026-12-15. 사용자 승인(2026-12-15) 후 개정 1을 반영했다.

- X = `origin/feature/resfit-live-evaluation`(**Codex** 작성). 처음 분석은 051fbb1, 개정 1은 **6632c14** 기준이다.
- Y = `origin/review-fixes`(a6cdec3, **Claude Code** 작성).
- 근거 자료
  - 기준선과 분석: `docs/merge/baseline.md`, `analysis_X.md`(051fbb1), `analysis_X_6632c14.md`(델타), `analysis_Y.md`
  - 사양: `docs/crossval/GEMINI_CROSSVAL.md` §2. 작업 순서와 지시문 줄은 사용자 결정으로 X 기준으로 고쳤다
  - 규칙: `CLAUDE.md`, `.claude/rules/*`
- 판정 순서: 사용자 확정 사양 > 테스트 > 논문·ResFiT 공식 코드·SDK/openpi 소스 > 코드 품질.
- 편향 주의: 통합 담당(Claude Code)은 Y의 작성자다. Y를 채택한 행마다 사양 항목이나 재현 결과를 근거로 적었다. 근거가 코드 품질뿐인 행은 "약함"으로 표시했다.

## 개정 1에서 바뀐 것 (2026-12-15)

1. **작업 순서 확정(Q1 → X)**: 왼손이 책상 위 커넥터를 집고 → 오른손으로 넘기고(오른손이 헤드를 잡고 왼손이 놓음) → 방향을 맞추며 다시 왼손으로 넘긴 뒤 왼손이 정렬·삽입한다(오른손은 보드 지지). 이에 따라 1, 7, 9, 10–11, 12, 16행을 다시 판단했다(§1의 "개정" 열).
2. **X 6632c14 반영**: X가 Y의 `learner_service`, `exchange`, `retention`, `capture_port_pairs`, `pilot_report`를 가져와 무결성 검사를 보강했다. 또 단계 사슬 `executor/stages.py`와 LeRobot 공식 터미널 키 리스너를 넣었다(`analysis_X_6632c14.md`). 4, 8, 14, 15, 18행을 다시 판단했다.
3. **Q1–Q10 답변 반영**(§3). 리셋 `t`는 유지한다. 정지는 `cancel_control`, watchdog은 채택이다. dry는 실로봇 읽기 전용이고 `--real`이 필요하다. 예외는 x로 처리하고 세션을 유지한다. hold 1.0과 단계 기준은 `safety.yaml`에 둔다. 공식 도구를 먼저 쓴다.
4. **녹화 데이터 호환**(사용자 추가 요구): 세 래퍼(X 051fbb1, X 6632c14, Y)의 형식은 지시문을 빼면 같다[재현됨, 델타 §6]. QA가 `legacy_task_prompts`를 받아 최종 지시문으로 통일한다. 이미 이식했다(5752ab3).

## 0. 요약

- 공통 부분(녹화 형식, QA, 변환, openpi config, 서빙, 학습기 핵심)은 두 브랜치 모두 a24e451에서 물려받았다. 차이는 실장비 실행기, 안전, 평가, 체크포인트, 녹화 키에 몰려 있다.
- **실행 CLI 뼈대는 Y의 `robot_run`**이다. 근거는 두 가지다.
  - 실장비 어댑터가 플러그인 경로(시연과 같은 명령 동역학, ADR-008)여야 한다. X `Live`는 6632c14에서도 minimum_time 1/30 s, 가속 ×1이다(X B2, 델타 §2).
  - 사용자 결정 Q4(리셋 `t` 유지)의 흐름이 Y `robot_run`/`Rby1Env`에 있다.
  - X 6632c14의 모듈(`stages`, `exchange`, `learner_service`, `retention`)은 `robot_run`에 꽂아 쓴다.
- **X에서 가져오는 것**
  - 전체 작업 실행: 재파지 게이트(`require_regrasp`), 게이트 ON 때 chunk 재요청, F0/F1
  - 독립 watchdog 프로세스(ADR-037)와 `cancel_control` 정지(ADR-036)
  - 전송 전 운영자 키 확인(`EndAttempt`), zero 모드의 전송 전 비트 동일 검사
  - 단계 사슬(재실행하면 이후 통과 철회, flock, fsync)
  - learner 서비스·교환·보존(run_id 바인딩, sha256, 롤백 감지)
  - 시도별 영상, 시작 자세 목록(held-out), 블라인드 배정 바인딩
  - LeRobot 공식 터미널 키 리스너, 로컬 설정의 지시문 검사
  - `alignment_rule` 바인딩, inference 전용 actor 생성, 카메라 지정 도구, 포트 기록의 SDK 시각 검사
- **Y에서 가져오는 것**
  - 실행 CLI(`robot_run`)와 mock 단계(`mock-setup`, `MockDriver`)
  - 플러그인 어댑터(`HoldRby1`, `Rby1Env`)
  - `safety.yaml` 스키마(승인 필드, digest, gate·residual·hold·reset 절)
  - 회전 플래그(사양 "config 플래그, 기본 off")
  - `pilot_report`의 safety 후보 형식(통합 스키마와 같은 Y 스키마)
  - `patches/rby1-openpi.patch`
- **양쪽 결함을 모두 고친다**(§5). 단계 강제 우회(양쪽), F8 손실(양쪽), 교환 실패로 세션 종료(X N4), 화살표 분리로 녹화 중단(X N2), 리셋이 안전 검사를 우회(Y B7), 접속 시 로봇 DB 쓰기(양쪽).
- **둘 다 없는 것**: 공식 openpi 서버 클래스를 쓰는 mock π0.5 서버(완료, db4ebc4), 공식 스크립트로 돌리는 CPU 소규모 norm stats, Step 5 항목별 단일 CLI와 verify 스크립트, DB 쓰기 제거, 실행마다 git·digest·F8 사유 기록.

## 1. 컴포넌트별 채택 표

상태 표기: 완성 / 부분 / mock만 / 없음. X 상태는 6632c14 기준이다(델타 §7). 이식 비용: S(<0.5일), M(0.5~1일), L(>1일). "개정" 열의 ●는 개정 1에서 결정이 바뀐 행이다.

| # | 컴포넌트 | X 상태 | Y 상태 | 채택 | 근거 | 이식 비용 | 인터페이스 변경 | 개정 |
|---|---|---|---|---|---|---|---|---|
| 1 | 녹화 래퍼 | 완성(공식 LeRobot 키 리스너) | 완성(자체 stdin 리스너) | **X 6632c14 + Esc 무시** | 원칙 9(공식 도구 우선). `TerminalKeyListener`(`third_party/lerobot/src/lerobot/utils/keyboard_input.py:181`)를 쓰고 SSH 끊김 시 중단한다. 단, 쪼개진 화살표가 Esc로 해석돼 녹화가 중단되는 문제(N2)[재현됨]가 있어 Esc 단독은 무시하고 `q`만 중단으로 둔다. 데이터 형식은 세 래퍼가 같다[재현됨] | S | 키 의미: n/→ 구간 종료, r/← 재녹화, q 중단, a/1/0. 녹화 중 메모(`n`)는 없고 검수 때 `edit_stage_meta --note` | ● |
| 1a | 카메라 지정 도구 | 있음(`tools/setup_cameras.py`) | 없음 | **X** | 보조 도구. 시리얼을 `robot.local.yaml`에 저장 | S | 새 CLI `tools.setup_cameras` | |
| 2 | QA | 완성(지시문 불일치 거부) | 완성(지시문 무검사) | **공통 + 지시문 통일(신규)** | X 검사는 Y 기본 설정 데이터를 전부 제외한다[재현됨, 델타 §6]. 사용자 요구: 어느 래퍼로 녹화했든 읽고 변환 단계에서 통일. `legacy_task_prompts`만 받고 그 밖은 제외 | S(완료) | `review_episodes` 결과의 `task` = 최종 지시문, `recorded_task` = 원래 값. manifest `recorded_tasks` | ● |
| 3 | v3→v2.1 변환 | 완성 | 완성 | **공통(공식 변환기 그대로)** | 차이 없음. 지시문 통일은 QA 결과로 처리되어 `third_party`를 고치지 않는다 | – | 없음 | |
| 4 | openpi config | 완성 | 완성(+patch 기록) | **Y**(`patches/rby1-openpi.patch`) | 코드는 같다. Y는 공식 레포 변경을 patch로 기록했다(규칙 `official-repos` 4항) | S(완료) | 없음 | |
| 5 | 서빙 | 완성 | 완성 | **공통 + 신규 mock 서버** | 실제 서버는 같다. mock 서버는 공식 `Pi05ZMQPolicyServer`에 가짜 정책을 끼운다 | S(완료) | 새 스크립트 `tools/mock_pi05_server.py`(openpi venv) | |
| 6 | 동기 실행기 `collect` | 완성(full_task, EndAttempt, zero_required, Invalidated) | 완성(회전 축) | **병합** | Y 회전 축(사양 회전 플래그) + X 전체 작업·전송 전 키 확인·zero 전송 전 검사. F8 분류를 고친다(§5) | M | `collect(..., full_task=False, start_check=None, video=None, zero_required=False)` | |
| 7 | 게이트·단계 판정 | **완성**(재파지 3단계) | 완성(재파지 없음) | **X**(`require_regrasp`) | 확정 순서(왼손 → 오른손 → 왼손)를 X 게이트가 그대로 본다. 처음 왼손 파지에서 게이트가 켜지지 않는다. 정렬 전용(지그 시작) 시연과 RL 시도는 `require_regrasp=False` | S | `StageDetector(rule, require_regrasp=False)` | ● |
| 8 | 포트 보정(기록 도구) | 완성(`capture_port_pairs` + SDK 시각 검사) | 완성(`capture_port_pairs`) | **X + N7 수정** | X는 SDK 상태 시각이 늘지 않으면 샘플을 거부해 오래된 상태를 거른다. 같은 시각 연속이면 예외로 끝나 모은 쌍을 잃는 문제(N7)를 고친다 | S | X `tools.record_pairs`는 `capture_port_pairs`로 합친다 | ● |
| 9 | 시연 a_base 사전계산 | 완성(재파지 게이트, `alignment_rule` manifest, 자동 경계 없으면 오류) | 완성(회전 축, `safety.yaml` 규칙) | **병합** | 전체 시연은 확정 순서 게이트(`require_regrasp=True`)로 자동 경계를 다시 계산한다(X). 회전 축(Y)과 `alignment_rule` 바인딩(X)을 둘 다 manifest에 남긴다. 규칙 값은 통합 `safety.yaml` gate 절에서 읽는다. 지시문은 QA가 통일한 최종 지시문이다 | S | manifest에 `alignment_rule`, `rotation_axes`, `task` | ● |
| 10 | residual 합성 | 완성(회전 없음) | 완성(회전 기본 off) | **Y** | 사양 "회전 보정은 config 플래그, 기본 off". 순서가 바뀌어도 삽입 손은 왼손이라 residual 대상은 왼팔 7관절 그대로다 | S | 없음 | ● 확인 |
| 11 | ResFiT 학습기·버퍼·재개 | 완성(`prepare`/`ingest`, inference 전용 생성, `alignment_rule`, F0/F1) | 완성(회전, `prepare`/`ingest`) | **Y + X 추가분** | 알고리즘 핵심은 같다. X의 inference 전용 생성(critic 미생성), evaluation·mock 에피소드의 F0/F1, `alignment_rule`·task 재개 검사, 번호 검사가 있는 `ingest`를 더한다 | S | 체크포인트 키 `alignment_rule` | ● |
| 12 | 실장비 Environment 어댑터 | 부분(`Live`, SDK 직접, B2 그대로) | 완성(미실행)(`Rby1Env` + `HoldRby1`) | **Y + 정지 교체 + X watchdog** | 시연과 같은 명령 동역학(ADR-008, X B2). 정지는 `cancel_control`(ADR-036)로 바꾸고 `hold_here`/`keep_holding`은 지운다. X watchdog을 시도마다 켠다(ADR-037). X의 SDK 전송 응답 확인을 가져온다. 확정 순서에서는 양손 그리퍼를 모두 쓰므로 그리퍼 명령도 플러그인 경로와 안전 검사를 그대로 탄다 | M | X `robot/live.py` 삭제 | ● |
| 13 | 운영자 키 | 완성(F8 고정, F0/F1) | 완성(t/r/s/q/h, 0+코드, x) | **Y + X F8 고정·F0/F1** | Y 키 체계를 유지하고(리셋 `t`, Q4), X의 "F8은 뒤 키에 덮이지 않음"과 전체 작업 실패 코드(F0 집기, F1 전달)를 더한다 | S | `Operator(full_task=False)` | |
| 14 | 실행 CLI | 완성(`executor.loop`) | 완성(`executor.robot_run`) | **Y + `full` 단계 + mock 단계** | 근거는 §0(어댑터, Q4). X의 `--mode blind`는 `ab`로, `--full-task`는 `full`로, zero 검사와 `--learner` 교환은 그대로 옮긴다 | M | 진입점은 `robot_run {mock,dry,base_only,zero,train,eval,ab,full}` 하나. X `executor.loop`, `executor.evaluation` 삭제 | ● |
| 15 | 안전 | 부분(단계 사슬 있음·우회 가능, watchdog 있음) | 완성(결함 V3, V4, B1, B4, B6, B7, B8) | **병합 + 수정** | `safety.yaml`·로더는 Y(승인, digest, 회전, hold 1.0 고정, stages, 관절공간 reset)로 이미 이식했다(b2a2448). 단계 사슬은 X 구조에 기준값(`safety.yaml`)·증거 해시·RL 체크포인트 key를 더한다. watchdog은 X | L | X `safety/config.py`(`Site`) 삭제 | ● |
| 16 | residual 포함 실시간 전체 작업 | **완성(mock)**(재파지 게이트) | mock만(미리보기) | **X 이식** | 사양 "residual을 켠 전체 작업은 동기 실행기로". 확정 순서에서 X 게이트가 켜진다. `robot_run full`로 옮기고 같은 `collect`를 쓴다 | M | `robot_run full` | ● |
| 17 | A/B 평가 | 완성(`BlindSchedule`, 시작 자세 목록, 증거 `safety_stop`) | 완성(`stage_ab`) | **병합** | 배정은 공통 `ab_assign`, 실행은 `robot_run ab`. X의 held-out 시작 자세 목록과 배정 바인딩을 더한다. 예외 시행 재시도 문제(S6)는 §5 F8 분류 수정으로 없앤다 | M | `robot_run ab --catalogue`(선택) | |
| 18 | 체크포인트 관리 | **완성(분리 학습 경로)**(run_id, sha256, 롤백 감지) | 완성 | **X + 교환 견고성 수정** | 무결성은 X가 낫다[재현됨, 델타 §4]. 교환 실패·지연 120 s 초과가 세션을 끝내는 문제(N4)는 고친다. 정지가 `cancel_control`이라 기다리는 동안 hold를 다시 보낼 필요가 없다 | M | `learner_service` = X. 단일 PC CPU train 경로는 mock 전용 | ● |
| 19 | 로그 | 완성(영상, frames, `result.json` safety_stop·error) | 부분(cycle/stage/learner log) | **병합 + 보강** | 둘 다 없는 F8 사유, 실행마다의 git 해시·config digest를 추가한다(N6) | M | `cycle_log.jsonl`에 필드 추가, 시도 폴더에 영상 | |

### 버리는 구현과 그 이유

| 버림 | 출처 | 이유 | 대신 유지하는 것 |
|---|---|---|---|
| `robot/live.py`(`Live`, `Hardware`, `build_command`) | X | 시연과 다른 명령 동역학(B2, 6632c14에도 남음). 그리퍼 버스를 직접 써서 latency·범위 문제(B8, B9). 쓰기 직후·사후 관측 중의 F8이 x가 된다(S6) | SDK 전송 응답 확인 로직, `cancel_control` 정지 |
| `executor/loop.py` | X | 어댑터가 `Live`에 묶여 있다. 단일 PC CPU learner 경로에 보존 정책이 없다 | 전체 작업, 시작 자세 목록, 영상, zero 검사, `--learner` 교환은 `robot_run`으로 옮긴다 |
| `safety/config.py` `Site` | X | 스키마 중복. Y 스키마에 승인 필드·hold·회전·reset 절이 있다 | `alignment_rule` 바인딩 검사 |
| `executor/evaluation.py` | X | `ab_assign`과 기능 중복 | 배정 바인딩, `export_full`의 단계 주석 형식 |
| `tools/record_pairs.py` | X | `capture_port_pairs`와 중복 | SDK 시각 검사(`sample`) |
| Y `HoldRby1.hold_here`, `Rby1Env.keep_holding`, `retreat`(직교 속도), `ready`(`move_to_ready_pose`) | Y | 정지는 `cancel_control`(ADR-036). 리셋은 저속 관절공간 이동만(ADR-038). `move_to_ready_pose`는 토르소·헤드도 움직인다(Y B7) | 리셋 흐름(`t` → 후퇴 → ready → 텔레옵 → `r`) |
| Y `exchange.py`, `learner_service.py`, `retention.py` | Y | X 6632c14가 같은 정책에 무결성 검사를 더했다 | 교환 실패를 견디는 대기(Y의 동작)를 X 코드에 넣는다 |
| Y 자체 stdin 키 리스너(`data/key_listener.py`) | 공통(a24e451) | 공식 LeRobot 리스너로 대체(원칙 9) | – |
| `session.FullTaskPreview` | Y | 실행 경로가 아니다. `full` 단계가 대신한다 | 테스트 `test_full_task_reset_and_terminal`의 검사 내용 |

## 2. 구현 선택 수치 비교

두 브랜치의 `configs/rl.yaml` 학습 수치는 같다(Y는 `rotation_axes: []`, `rotation_scale: []`만 추가). 논문·공식 코드와의 비교는 각 분석 보고서 §5에 있다. 차이가 나는 수치만 적는다.

| 수치 | X | Y | 원본 | 통합안 |
|---|---|---|---|---|
| hold_time | 1.0 고정(`live.py:45`) | `safety.yaml` null, (0, 2] 허용 | 사양: 1 s | **1.0, 로더가 1.0만 허용**(Q7, 완료) |
| 명령 minimum_time / 가속 | 1/30 s / URDF ×1 | 플러그인 ramp → 0.07 s / ×30 | 플러그인 `config_rby1.py:182,202`, ADR-008 | Y |
| 정지 명령 | `cancel_control` | 측정 자세 hold(min 0.5 s, hold 5 s) | 사용자 확인: `cancel_control` 뒤 팔 힘이 빠지지 않음 | **X**(Q2, ADR-036) |
| watchdog | 독립 프로세스, 5 ms, 토크·전류·heartbeat | 같은 프로세스 내 판정 | 사양 "watchdog 상실은 무효" | **X**(Q3, ADR-037) |
| 단계 통과 기준 | CLI `--max-steps`(450), `--attempts`(**기본 1**) | CLI `--seconds`(30), `--attempts`(10) | docs/11 | **`safety.yaml` stages: dry 30 s, base_only 10, zero 10**(Q8, 완료) |
| 교환 대기 | 120 s 뒤 TimeoutError, 세션 종료 | 무기한 대기 + hold 재전송 | 사양 "1 에피소드 지연 허용" | 무기한 대기, 운영자 `q`로 끝냄, 상태 출력(§5) |
| 리셋 이동 | 없음 | 직교 후퇴 m/s + `move_to_ready_pose` | 사용자: 저속 관절공간만 | `reset.retreat_m`, `max_joint_speed_rad_s`, `ready_q`(값은 [결정 필요]) |
| 그리퍼 정규화 | `safety.yaml` 엔코더 open/closed rad | 플러그인 호밍 범위 | 플러그인 `gripper.py:147-148` | Y(12행) |
| 게이트 기본값 | close 0.3, opened 0.7, near 5 cm, far 8 cm, n_on 3, n_off 5 | 같음 | – | 같음. 현장값은 pilot_report 후보 → 승인 |
| target noise / clip, 탐색 noise | 0.25 / 1.5 / 0.25(단위 공간) | 같음 | 공식 0.05 / 0.3 | 변경 없음. 교차검증 C 영역 |
| gradient clip | 1.0(critic, actor) | 같음 | 공식 1.0(`rlpd.py:115-116`) | 같음 |
| critic 행동 정규화 범위 확장 | 없음 | 없음 | 공식 ×(1+scale)(`normalization.py:71`) | 변경 없음. 교차검증 대상(X B5 [의심]) |

## 3. 사양 충돌·결정 목록 (답변 반영)

| ID | 항목 | 결정(사용자, 2026-12-15) | ADR |
|---|---|---|---|
| Q1 | 작업 순서·지시문 | **X 기준**. 지시서 §2의 두 줄만 고쳤다 | ADR-035 |
| Q2 | 소프트웨어 정지 | `cancel_control` 이후 팔 힘이 빠지지 않는다(사용자 확인). **`cancel_control`** | ADR-036 |
| Q3 | 독립 watchdog | 통합 판단: **채택** | ADR-037 |
| Q4 | 리셋 키 `t` | **유지**. 리셋 명령도 안전 검사를 통과하고 저속 관절공간 이동만 | ADR-038 |
| Q5 | dry 정의 | **mock은 별도 앞 단계, dry는 실로봇 읽기 전용 + `--real` 필수** | ADR-039 |
| Q6 | 시도 중 예상 못 한 예외 | **x → 정지 → 로그 → 운영자 대기, 세션 유지**. 안전 한계 위반은 F8 | ADR-040 |
| Q7 | hold_time | **`safety.yaml` 1.0, 로더가 1.0만 허용** | ADR-041 |
| Q8 | 단계 통과 기준 | **`safety.yaml` stages** | ADR-041 |
| Q9 | 공식 도구 | **전체 원칙**: openpi·LeRobot·lerobot_conversion·rby1-sdk 예제를 먼저, 자체 코드는 최소. norm stats는 openpi 공식 스크립트만 | ADR-042 |
| Q10 | `xreview.sh` | `scripts/`로 복사해 복사본만 고친다. 원본(`docs/crossval_scripts/xreview.sh`)은 그대로 | – |
| 추가 | 12/15 녹화 데이터 | 어느 래퍼로 녹화했든 QA·변환·사전계산이 읽는다. 지시문은 변환 단계에서 통일하고 문서에 남긴다 | ADR-042 |

남은 [결정 필요]
- `reset.ready_q`(ready 관절 자세), `reset.retreat_m`, `reset.max_joint_speed_rad_s` 값. 로더가 null을 거부하므로 값이 없으면 실장비 단계가 시작하지 않는다.
- 한 v3 데이터셋에 지시문 두 개가 섞인 경우. 공식 변환기가 거부하고(`convert_v3_to_v2.py:155`), 녹화 래퍼도 다른 지시문으로 이어 녹화하지 않는다. 섞인 데이터가 실제로 있으면 따로 처리 방법을 정한다.

## 4. 둘 다 없는 부분과 구현 계획

| ID | 항목 | 계획 | 검증 | 상태 |
|---|---|---|---|---|
| N1 | mock π0.5 ZMQ 서버 | 공식 `Pi05ZMQPolicyServer`(rby1-openpi venv)에 가짜 정책을 끼운다. 관측은 공식 `RBY1Inputs`로 검사한다. 응답은 float32 [40,16] 절대 목표 + `policy_timing` | 실제 ZMQ 프로세스와 실행기 `Pi05` 클라이언트 왕복 | 완료(db4ebc4) |
| N2 | CPU 소규모 norm stats | 개발 PC의 openpi uv 환경(설치 완료)에서 공식 `scripts/compute_norm_stats.py --config-name pi05_rby1_connector`를 임시 `HF_LEROBOT_HOME`과 임시 작업 폴더(assets가 공식 레포 밖에 생기도록)로 실행한다. mock 녹화본은 QA와 openpi 검사가 거부하므로(`qa_episodes.py:27`, `connector_dataset.py:66`) 두 거부를 먼저 확인한다. 그다음 임시 사본의 출처 필드를 실장비 값으로 바꿔 파이프라인을 끝까지 돈다. 이 처리는 검증 결과에 그대로 적는다 | `norm_stats.json`의 키·차원(16)·유한값, `resfit_selection.sha256` | 할 일 |
| N3 | Step 5 항목별 단일 CLI + verify 스크립트 | `python -m rby1_resfit.e2e <item>`(항목 1~10). 루트 `verify.sh`가 단위 테스트 다음에 전부 실행하고 `docs/merge/verify_result.md`를 쓴다 | 스크립트 자체 | 할 일 |
| N4 | ~~§2 순서용 전체 작업 게이트~~ | 순서가 X로 확정되어 **X 재파지 게이트를 쓴다**(7행). 새로 만들지 않는다 | X 게이트 테스트 이식 | 폐기 |
| N5 | 로봇 DB 쓰기 제거 | `RecordingRby1`과 `HoldRby1`이 플러그인 `configure()`를 덮어쓴다. `set_parameter`는 부르지 않는다. `get_parameter("joint_position_command.cutoff_frequency")`(`rby1-sdk/include/rby1-sdk/robot.h:487`, `python/robot.cpp:1451`)로 읽어 5가 아니면 거부한다 | 가짜 SDK에서 `set_parameter` 0회, 값이 다르면 거부 | 할 일 |
| N6 | 실행마다 git 해시·config digest·F8 사유 기록 | `cycle_log`, `result.json`, stage 기록에 `git`, `safety_digest`, `rl_digest`, `f8_reason`을 넣는다 | 로그 필드 테스트 | 할 일 |

## 5. 결함 수정 목록 (통합 중 처리)

| 출처 | ID | 수정 | 회귀 테스트 |
|---|---|---|---|
| X S6·B1, Y V3 | F8 분류 | 첫 명령을 보낸 뒤의 `Rejected`(한계, watchdog 부하, `s`)는 시각이나 위치(쓰기 직후, 사후 관측 중)와 관계없이 F8로 저장한다. `SystemFault`만 x다. 세션은 유지한다 | 전송 직후 watchdog 한계, 사후 관측 중 `s`, 시계 경과 각각 → F8 저장 |
| Y V4, X N1 | 단계 강제 우회 | X 사슬 구조를 쓴다. 기준값은 `safety.yaml` stages에서만 읽는다. 각 통과 기록에 증거 파일(시도 결과 파일, dry 관측 파일) sha256을 넣고, `passes()`가 파일 존재와 해시, 기록 수를 다시 대조한다. `--stage-log`, `--attempts`, `--max-steps`, `--seconds` 인자는 없앤다. key에 RL 체크포인트(init.pt) 해시와 git 커밋을 넣는다(X N6). mock 통과가 dry의 전제다(Q5) | 손으로 쓴 세 줄 → 거부. 기준 미달 → 거부. 다른 init.pt → 거부 |
| X N4, Y B1 | 교환 실패·지연 | `exchange.receive`의 timeout을 없앤다. rsync 실패는 다시 시도하고 상태를 출력하며 기다린다. 운영자 `q`로만 끝낸다. 정지 상태는 `cancel_control`이라 재전송이 필요 없다 | 느린 가짜 learner, rsync 실패 주입 → 세션 유지, `q`로 종료 |
| Y B4, X B4 | 예외 시 종료 | Q6: 정지 → x 기록(예외 종류·메시지) → 운영자 대기. 세션 유지 | ValueError·RuntimeError 주입 → cycle_log 기록, 다음 시도 가능 |
| Y B6 | `s`를 전송 뒤에 확인 | X `EndAttempt`로 전송 직전에 키를 확인한다 | 시도 전 `s` → 전이 0개 |
| Y B7 | 리셋이 안전 검사 우회 | 리셋 명령(후퇴, ready, 텔레옵)은 관절공간 선형 보간만 보내고, 스텝마다 리셋 검사(NaN, 신선도, 관절 한계, 스텝 변화량, 토크·전류, 추종 오차)를 거친다. `move_to_ready_pose`는 쓰지 않는다 | 리셋 중 한계 위반 → 정지. 스텝 변화량 ≤ `max_joint_speed`/30 |
| Y B8 | dry가 플래그 없이 접속 | Q5: `--real`과 `executor.allow_real`이 모두 있어야 접속 | `--real` 없이 dry 접속 거부 |
| Y B17 | zero 통과 기준 1e-6 | X처럼 전송 전에 `np.array_equal(q_cmd, a_base)`를 검사한다 | 보정 0 실행에서 `q_cmd == a_base` |
| X N2 | 화살표 분리로 녹화 중단 | Esc 단독 입력은 무시한다. 중단은 `q`만 | 50 ms 분리 화살표 → 중단 없음 |
| X N7 | 포트 기록 중 같은 SDK 시각 | 해당 샘플만 다시 읽는다. 모은 쌍은 잃지 않는다 | 같은 시각 연속 주입 → 도구 유지 |
| Y V1, X S7 | DB 쓰기 | N5 | N5 |
| X B5 | critic 입력 범위 | 변경하지 않는다. 교차검증 C 영역에서 판단 | – |

## 6. 테스트 이식 방침

- 양쪽 테스트를 모두 가져와 통합 인터페이스에 맞춘다. 버린 구현의 테스트가 잡던 경우도 유지한다.
  - X `test_evaluation_flow.py`: `robot_run ab --mock`, `robot_run full --mock`으로 옮긴다.
  - X `test_review_regressions.py`(7): F8 고정, 과부하 F8 유지, zero 전송 전 거부, 단계 사슬, 교환·서비스는 통합 인터페이스로 옮긴다. dry를 `--max-steps 1`로 통과시키는 경우는 "CLI로 기준을 낮출 수 없음"으로 뒤집는다.
  - X `test_recording_keys.py`(8): 그대로 가져오고 Esc 무시 케이스를 더한다.
  - X `test_tools.py`(9)와 Y `test_tools.py`(9): 의도가 같은 것은 하나로, 다른 것은 모두 유지한다.
  - Y `test_executor.py`(26): 그대로 가져온다. 정지 hold 테스트는 `cancel_control` 테스트로 바꾼다.
- 통합 직후 테스트 수는 X 89와 Y 96의 합집합 이상이어야 한다(중복 제외). 줄어드는 테스트는 매핑표를 커밋 메시지에 남긴다.

## 7. 통합 순서와 완료 기준

모든 단계는 `integration/final`(origin/main `fd89cef`에서 분기)에 컴포넌트 단위로 커밋한다. 커밋 메시지에 출처 브랜치와 원 커밋 해시(X 051fbb1/6632c14, Y ce6a14c/a6cdec3, 공통 a24e451)를 적는다. 각 단계가 끝날 때 `./verify.sh`(통합 venv)가 통과해야 한다.

| 순서 | 내용 | 완료 기준 | 상태 |
|---|---|---|---|
| 0 | 브랜치 생성, a24e451 변경 이식(공통 수정) | 테스트가 a24e451 상태와 같음 | 완료(95e0133) |
| 1 | 문서·기록: Y `patches/rby1-openpi.patch` | 문서만 변경 | 완료(bf01684) |
| 2 | 안전 설정: Y `safety/config.py`·`safety.yaml` + Q7, Q8, Q4 반영 | null·placeholder 거부, hold 1.0만 허용 | 완료(b2a2448) |
| 2a | 지시문 통일·녹화 데이터 호환 | 예전 지시문 시연이 QA·변환을 통과하고 최종 지시문으로 바뀜 | 완료(5752ab3) |
| 3 | 운동학·residual·학습기: Y 회전 + X inference 전용, F0/F1, `alignment_rule`, `ingest` 번호 검사 | `test_rl`, 회전 테스트, 재개 비트 동일 | |
| 4 | 체크포인트: X `retention`, `learner_service`, `exchange` + 교환 견고성 | 보존 정책, 1 에피소드 지연, 실패 주입 시 세션 유지 | |
| 5 | `collect` 병합 + F8 분류 수정 | 기존 `test_integration` + F8 회귀 테스트 | |
| 6 | 게이트: X `require_regrasp` | 확정 순서 ON, 첫 왼손 파지 OFF | |
| 7 | 로봇 측: Y `hold_rby1`, `mock_rby1`, `rby1_env` + `cancel_control` 정지 + X watchdog + 전송 응답 확인 + N5 + B6 + 관절공간 리셋 | `EnvTests`, DB 쓰기 0회, 정지 경로에 `disconnect` 없음 | |
| 8 | 운영자: Y `operator` + X F8 고정·F0/F1 | 키 테스트 양쪽 | |
| 9 | 실행 CLI: Y `robot_run` + mock·full 단계 + X 단계 사슬(강화) + 시작 자세 목록·영상 + V4, B4, B8 수정 + N6 | `RobotRunMockTests` + X 평가 흐름 + 회귀 테스트 | |
| 10 | 도구·녹화: X 녹화 키(+Esc 무시), X `capture_port_pairs`(+N7), Y `pilot_report`(+X 보정 일치 검사), X `setup_cameras`, `sample_starts`, precompute 병합 | `test_tools`, `test_recording_keys`, `test_record_safety`, `test_filter` | |
| 11 | 평가: `ab_assign`에 X 배정 바인딩·`export_full` 병합 | `test_ab` + X 평가 흐름 | |
| 12 | 신규: N1(완료), N2, N3 | Step 5 항목 1~10 각각 CLI 하나로 통과 | |
| 13 | 문서: README, docs/05·08·09·10·12(ADR)·13·14·15 정리 | 문서의 CLI 인자 = 실제 인자(grep 대조) | |

## 8. 기록

- 블라인드 한계: Y 문서에 작성 도구 이름이 남아 있다(docs/09:24, docs/12 ADR-033). Y 분석 에이전트는 첫 명령에서 `git log --oneline -10`을 한 번 실행했다(본인 보고). X 분석 에이전트와 델타 검토 에이전트는 이력 명령을 쓰지 않았다고 보고했다.
- 분석 에이전트들은 하네스 정책 때문에 파일을 직접 쓰지 못했다. 보고서 원문을 통합 담당이 그대로 `analysis_X.md`, `analysis_Y.md`, `analysis_X_6632c14.md`에 저장했다.
- ADR 번호: X ADR-027(작업 순서)과 Y ADR-027(deadman)이 겹친다. X의 것을 ADR-027로 두고 Y의 것을 ADR-034로 바꾼다. 통합 결정은 ADR-035부터다.
