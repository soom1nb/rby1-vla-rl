---
reviewer: gemini (gemini-4-neon-high, agy)
type: blind
tag: area_F2
date: 20261215
inputs: [docs/crossval/CODEMAP.md docs/crossval/reviews/_inputs/rby1_resfit/executor/robot_run.py docs/crossval/reviews/_inputs/rby1_resfit/safety/config.py docs/crossval/reviews/_inputs/rby1_resfit/tools/deploy_stamp.py docs/crossval/reviews/_inputs/rby1_resfit/configs/safety.yaml]
---

## 1. 요약

- **심각도별 개수**: P0 **3건**, P1 **5건**, P2 **5건**, P3 **0건** (총 13건)
- **실로봇 RL 진입 가능 여부**: **진입 불가** — 실로봇 `dry --real` 종료 시 `StageLog.record()` 인자 충돌(`stage`)로 무조건 크래시해 단계 사슬 자체가 진행 불가하며(`F2-01`), 예외 발생 시 `cancel_control` 정지보다 영상 종료 대기와 watchdog 해제가 먼저 실행되고(`F2-02`), `safety.yaml` 승인·placeholder·단계 기준 검증을 쉽게 우회할 수 있다(`F2-03`).

---

## 2. 지적 표

| ID | 심각도 | 영역(A~J) | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| F2-01 | P0 | F | `rby1_resfit/executor/robot_run.py:174`, `rby1_resfit/executor/robot_run.py:541-542`, `rby1_resfit/executor/robot_run.py:692-695`, `rby1_resfit/executor/robot_run.py:1086-1091` | 실로봇 `dry --real` 완료 시 `TypeError`로 무조건 크래시하여 `dry` 통과 기록이 영구히 남지 않고 후속 전 단계(`base_only`~`full`)가 중단됨 | `run_dry()` 반환 딕셔너리에 `"stage": "dry"`가 포함(`542`)되어 있고, `main()`이 이를 `ctx.log.record(stage, ctx.key, passed, run=str(ctx.run), **extra, **details)`(`1091`)로 언팩한다. `StageLog.record(self, stage: str, ...)`(`174`)의 위치 인자 `stage`와 `**details`의 `"stage"` 키가 충돌해 `TypeError: StageLog.record() got multiple values for argument 'stage'`가 발생한다. `MOCK_PLAN`(`954`)에 `dry`가 없고 `dry --mock`에서는 `ctx.log is None`(`819`)이라 딕셔너리 리터럴 `1093`줄만 실행되어 테스트에서 누락된다. | `[정적 확인]` | `run_dry()` 반환 딕셔너리에서 `"stage"`를 제거하고(`694`줄에서 `ctx.write({"stage": "dry", **details})`로 기록), 추가로 `StageLog.record` 시그니처를 `(self, stage: str, key: dict, passed, /, **details)`(positional-only)로 변경한다. |
| F2-02 | P0 | F | `rby1_resfit/executor/robot_run.py:256-273`, `rby1_resfit/executor/robot_run.py:364-411` | 시도(`attempt`) 및 리셋(`reset`) 중 예외 발생 시 `ctx.env.stop()`(`cancel_control`)보다 `video.__exit__()`(영상 워커 종료 대기)와 `ctx.env.disarm()`(watchdog 해제)이 먼저 실행됨 | `attempt()`에서 `ctx.env.arm()`(`365`) 내부 `with video:`(`367`)가 `run_attempt()`를 감싸고 안쪽 `finally: ctx.env.disarm()`(`391`)이 바깥 `except SystemFault`/`(TimeoutError, ConnectionError)`/`Exception`의 `ctx.env.stop()`(`396`, `400`, `409`)보다 먼저 실행된다. `hold_time = 1.0 s` 명령이 유효한 상태에서 예외가 나면 영상 인코더 종료를 기다리는 동안 로봇이 마지막 목표를 계속 추종하고, 정지 호출 전에 watchdog이 먼저 꺼진다. `reset()`(`256-273`)도 `SystemFault` 외 예외를 잡지 않아 `273`줄 `disarm()`이 `main()` `1084`줄 `stop()`보다 먼저 실행되며 세션도 비정상 종료된다(ADR-040 위반). | `[정적 확인]` | `attempt()`에서 예외 발생 시 `with video:` 종료 및 `ctx.env.disarm()` **이전**에 즉시 `ctx.env.stop()`을 호출하도록 구조를 재정렬한다(`with video:`를 바깥에 두고, `try: run_attempt(...)` 직후 예외/종료 시 `stop()` → `disarm()` → `video` 닫기 순). `reset()`에서도 `except Exception`을 잡아 `stop()` 후 `disarm()`하고 `"stop"`을 반환한다. |
| F2-03 | P0 | F | `rby1_resfit/safety/config.py:18-19`, `rby1_resfit/safety/config.py:77-84`, `rby1_resfit/safety/config.py:196-203`, `rby1_resfit/executor/robot_run.py:1009` | `safety.yaml`의 승인·placeholder 검사가 우회 가능하고, `--safety` 임의 경로 + `stages` 하한 부재로 단계 통과 기준 및 안전 한계를 쉽게 무력화할 수 있음 | (1) `Safety.approved`(`79`)는 `self.approved_date`에 `.strip()`을 적용하지 않아 공백 문자열(`"   "`)이 통과하며, 날짜 형식 검증이 없어 `"TBD"`, `"YYYY-MM-DD"` 등도 통과한다. (2) `require_approval()`(`82`)은 소문자 `"mock"`만 거부해 `"Mock"`, `"MOCK"`, `"TBD"`, `"TODO"`, `"placeholder"`, `"[결정 필요]"`, YAML 불리언 `true` 등이 모두 실로봇 승인으로 통과한다(§2 사양 위반). (3) `stages`(`196-203`)는 `dry_seconds > 0`, `*_attempts >= 1`만 검사해 `dry_seconds: 0.02`(`round(0.02*30) == 1`프레임=33 ms), `1회 시도`가 허용된다. (4) `--safety`(`1009`)로 저장소 밖의 완화 파일(`mock_setup` 출력 복사 후 `approved_by: "Mock"` 등)을 지정하면 `code_version()`이 변하지 않아 기존 `mock` 통과를 유지한 채 완화된 한계·1프레임 `dry`·1회 `base_only`/`zero`로 `train`에 진입할 수 있다. | `[정적 확인]` | `approved_date`를 `datetime.date.fromisoformat()`으로 엄격 검증하고, `approved_by`는 `str` 타입 확인 + 소문자 정규화 후 placeholder 목록(`mock`, `tbd`, `todo`, `placeholder`, `null`, `none`, `[결정 필요]` 등)을 차단한다. `stages`에 실로봇 최소 하한을 강제하고, `--real`에서는 기본 `configs/safety.yaml` 외 경로 사용을 금지하거나 별도 강제 정책을 둔다. |
| F2-04 | P1 | F | `rby1_resfit/executor/robot_run.py:7`, `rby1_resfit/executor/robot_run.py:67-68`, `rby1_resfit/executor/robot_run.py:859-866` | 읽기 전용이어야 할 `dry` 단계가 `HoldRby1.connect()`를 호출해 실로봇 서보 전원 투입 및 그리퍼 물리 호밍을 수행함 | §2 보충(ADR-035~045)은 `dry`를 "실로봇 읽기 전용"으로, `robot_run.py:7`은 `reads; never sends a command`로 규정한다. 그러나 `build()`(`859-866`)는 `sends=False`인 `dry`에서도 `HoldRby1.connect()`를 호출하며, `67-68`줄 주석과 `864`줄 출력문 자체가 연결 시 전원·서보 켜짐 및 그리퍼 호밍(물리 이동)이 발생함을 명시한다. | `[정적 확인]` | `dry`에서는 `watchdog.py`·`capture_port_pairs.py`와 같은 읽기 전용 연결(서보 미여자·그리퍼 미호밍)을 사용하거나, 카메라 포함 구조상 불가피하다면 사양·문서를 수정하고 연결 전 운영자 명시 확인을 받는다. |
| F2-05 | P1 | F | `rby1_resfit/safety/config.py:139-171`, `rby1_resfit/executor/robot_run.py:853` | `load_safety()`가 `limits`·`gate` 수치의 부호·순서·범위(음수 `joint_margin_rad`, `<= 0` 임계, 역전된 작업공간 박스, `close >= opened` 등)를 검증하지 않음 | `load_safety()`는 `residual`/`reset`/`stages`에는 양수 검사를 두었지만(`181`, `194`, `202`), `limits` 14개 항목(`139-154`)과 `gate` 연속 임계(`163-171`)는 `_number`/`_vector`/`_arms`로 유한 숫자 여부만 검사한다(`max_pause_s <= hold_time_s - 0.3` 상한만 존재). 음수 `joint_margin_rad`는 URDF 관절 한계를 바깥으로 확장시킬 수 있고, `max_pause_s <= 0`은 `robot_run.py:853`에서 `timeout_ms=1`로 조용히 변환된다. (`Limits`/`Rule`의 `__post_init__` 검증 여부는 미첨부로 미확인.) | `[의심]` | `load_safety()`(및 `Limits`/`Rule` 생성자)에서 모든 양수/비음수 한계, `min < max` 박스 순서, `0 <= close < opened <= 1`, `0 < near_m <= far_m`을 명시 검증한다. |
| F2-06 | P1 | F | `rby1_resfit/executor/robot_run.py:70-71`, `rby1_resfit/executor/robot_run.py:403-406`, `rby1_resfit/executor/robot_run.py:537-545` | `dry`의 토크·전류 차단(`DRY_BLOCKING`)과 `zero`의 비영(nonzero) 제안 차단(`ZERO_CHECK`)이 예외 문자열 정확 일치(`==`, `in`)에 의존함 | `run_dry()`(`545`)는 `str(exc)`가 `DRY_BLOCKING = ("torque/current",)`(`70`)와 정확히 일치할 때만 `blocking_events`로 분류한다. `attempt()`(`405`)도 `str(exc) == "Nonzero proposal in zero check"`(`71`)일 때만 `record["zero_check"] = True`를 설정한다. `safety/checks.py`나 `episode_runner.py`의 실제 예외 메시지에 세부 수치·관절 번호가 붙거나 문구가 다르면 토크·전류 위반이 `dry`를 통과하거나 `zero_check` 실패가 `not_started`로 무시된다. | `[의심]` | 문자열 매칭 대신 `Rejected` 예외에 구조화된 오류 코드(enum/상수)를 부여하고 양쪽에서 같은 상수를 공유한다. |
| F2-07 | P1 | F | `rby1_resfit/executor/robot_run.py:9`, `rby1_resfit/executor/robot_run.py:118`, `rby1_resfit/executor/robot_run.py:434` | `zero` 단계 통과 증거 `max_residual_q`가 왼팔(`7:14`)만 비교하고 오른팔(`0:7`)·그리퍼(`14:16`) 차원을 누락함 | §2 사양("학습 전에는 base와 비트 단위로 같은 명령") 및 `robot_run.py:9`("every a_exec must equal a_base")과 달리, `attempt()`(`434`)는 `ep.action[:, 7:14] - ep.base[:-1, 7:14]`만 계산해 `max_residual_q`에 기록하고 `healthy("zero")` (`118`)는 이 값만 `== 0.0`인지 검사한다. 오른팔이나 그리퍼 명령이 변조돼도 `zero` 증거 검증에 걸리지 않는다. | `[정적 확인]` | `max_residual_q` 계산을 전체 16차원 `np.max(np.abs(ep.action - ep.base[:-1]))`으로 확장하거나, 비왼팔 차원 오차(`== 0.0`)를 별도 기록·검증한다. |
| F2-08 | P1 | F | `rby1_resfit/executor/robot_run.py:92-94`, `rby1_resfit/executor/robot_run.py:650-652`, `rby1_resfit/executor/robot_run.py:795`, `rby1_resfit/executor/robot_run.py:1010` | `--config`(`robot.yaml`: 로봇 주소, 카메라 설정, `task_prompt`)가 `stage_key` 및 `ab` `binding`에서 빠져 단계 통과 후 설정을 바꿔 실행할 수 있음 | `stage_key()`(`92-94`)는 `code`, `safety`, `calibration`, `pi05`, `init`, `mock`만 포함한다. 저장소 밖의 다른 `--config` 파일을 지정하면 `code_version()`도 변하지 않으므로, `dry → base_only → zero`를 통과한 뒤 다른 `robot.address`, 카메라 구성, 또는 다른 `task_prompt`(§2 단일 지시문 사양)를 가진 설정으로 `train`/`eval`/`ab`/`full`을 실행해도 `StageLog`가 거부하지 않는다. `stage_ab`의 `binding`(`650-652`)에도 `task_prompt`와 로봇 설정 해시가 없다. | `[정적 확인]` | `robot.yaml`의 핵심 항목(`robot`, `cameras`, `task_prompt` 등 `allow_real` 제외) 해시를 `stage_key`와 `ab` `binding`에 포함한다. |
| F2-09 | P2 | F | `rby1_resfit/executor/robot_run.py:74-89`, `rby1_resfit/tools/deploy_stamp.py:31-58`, `rby1_resfit/safety/config.py:124-127` | `code_version()`의 untracked 파일 내용 미감지, 상위 디렉터리 `.git` 오인식 위험, `safety.yaml` 승인·`robot.yaml` 편집 시 `code_version()` 변경 충돌 | (1) `robot_run.py:85-86`의 `git status --porcelain`은 untracked 파일 경로만 출력하고 `git diff HEAD`는 untracked 파일을 제외하므로, `rby1_resfit/` 안 untracked 파일 내용을 수정해도 `code_version()` 해시가 바뀌지 않는다(`deploy_stamp.py:49-52`는 내용을 해시). (2) `81`줄 `git -C REPO`는 상위 경로로 `.git`을 탐색하므로, git 없이 배포한 UPC 체크아웃이 우연히 상위 git 저장소 아래 있으면 `deploy_stamp.json` 대신 상위 저장소 `HEAD`를 사용한다. (3) `safety/config.py:125`는 승인 필드 변경이 `digest`를 바꾸지 않도록 설계했으나, `configs/safety.yaml`과 `configs/robot.yaml`이 `rby1_resfit/` 안에 추적되므로 `allow_real: true` 전환이나 `approved_by` 기입만으로 `code_version()`이 바뀌어 기존 `mock`/단계 기록이 무효화된다. | `[정적 확인]` | (1) git 분기에서도 untracked 파일 내용을 SHA-256 해시에 포함. (2) `GIT_CEILING_DIRECTORIES=str(REPO.parent)` 설정 또는 `(REPO / ".git").exists()`일 때만 git 사용. (3) `code_version()`·`deploy_stamp.py` 대상에서 운영 설정 YAML(`configs/safety.yaml`, `configs/robot.yaml`)을 제외하고 `stage_key`의 값 해시로만 추적. |
| F2-10 | P2 | F | `rby1_resfit/executor/robot_run.py:615`, `rby1_resfit/executor/robot_run.py:632`, `rby1_resfit/executor/robot_run.py:649-653`, `rby1_resfit/executor/robot_run.py:702`, `rby1_resfit/executor/robot_run.py:863-882`, `rby1_resfit/executor/robot_run.py:1080-1085` | `check_actor()`·`BlindSchedule` 정적 검증이 `robot.connect()`와 `StageLog` 무효화 기록 이후에 실행되며, `StdinKeyListener`·`teleop` 종료 정리가 누락됨 | `build()` 주석(`786`)과 달리 `zero`의 `check_actor(ctx, ctx.init, zero=True)`(`702`), `eval`/`ab`/`full`의 `check_actor` (`615`, `632`, `649`), `ab`의 `BlindSchedule` 검증(`653`)이 로봇 전원·서보 투입 및 그리퍼 호밍(`865`)과 리더암 연결(`876`) 이후에 실행된다. 특히 `zero`는 `1080`줄에서 `started`를 기록해 기존 기록을 무효화한 뒤에야 `init.pt` 오류를 발견한다. 또한 `863, 877`줄의 `StdinKeyListener`가 `Context`에 보관·종료되지 않으며 `teleop`도 종료 시 정리되지 않는다. | `[정적 확인]` | 지정된 `--init`/`--checkpoint`의 `check_actor`와 `ab` 계획 사전 검증을 `build()`의 `robot.connect()` 이전으로 이동하고, `listener`와 `teleop`을 `Context`에 저장해 `main()`의 `finally:`에서 정리한다. |
| F2-11 | P2 | F | `rby1_resfit/safety/config.py:155-159`, `rby1_resfit/safety/config.py:172-180`, `rby1_resfit/configs/safety.yaml:33` | `residual.rotation_axes`의 타입·범위·중복 미검증 및 `gate.empty: off`(따옴표 생략) PyYAML `False` 파싱 함정 | (1) `178`줄 `tuple(int(a) for a in axes)`는 `bool`(`true`→`1`, `false`→`0`), 실수(`1.9`→`1`), 문자열(`"0"`), 범위 외(`-1`, `3`), 중복(`[0, 0]`)을 거부하지 않는다. (2) `configs/safety.yaml:33` 주석을 보고 따옴표 없이 `empty: off`를 쓰면 PyYAML(YAML 1.1)이 이를 `False`로 파싱해 `156`줄 `empty == "off"`가 거짓이 되고 `_number(False)`가 `ValueError`를 던진다. | `[정적 확인]` | `rotation_axes` 원소에 `type(a) is int and a in (0, 1, 2)` 및 중복 금지를 검증하고, `gate.empty`는 `empty in ("off", False)`를 허용하거나 주석에 `"off"` 따옴표 필수를 명시한다. |
| F2-12 | P2 | F | `rby1_resfit/executor/robot_run.py:99-100`, `rby1_resfit/executor/robot_run.py:134-147`, `rby1_resfit/executor/robot_run.py:985-988`, `rby1_resfit/configs/safety.yaml:4` | `StageLog.proven()`·`healthy("mock")`의 증거 교차 검증 미비, `stage_mock`의 `ab` 0회 통과 허점, `safety.yaml:4` 주석-코드 불일치 | (1) `healthy("mock")` (`99-100`)은 `MOCK_PLAN` 6개 단계가 모두 있는지 확인하지 않는다. (2) `stage_mock` (`986-987`)에서 `ab`는 `options == {}`이므로 `want = details["attempts"]`가 되어 0회 종료 시 `0 >= 0`으로 통과한다. (3) `StageLog.proven()` (`134-147`)은 `records`의 각 유효 행이 `entry["stage"]`·`mock=False`와 일치하는지, 그리고 모든 유효 행의 `r["file"]`/`r["sha256"]`이 `evidence["files"]`에 포함되었는지 검증하지 않는다. (4) `configs/safety.yaml:4` 주석은 `base_only` 이후만 승인이 필요하다고 적지만, 실제 코드(`robot_run.py:791-792`)는 `dry`에도 승인을 요구한다. | `[정적 확인]` | `healthy("mock")`에서 `MOCK_PLAN` 전체 단계 존재를 확인하고, `stage_mock`에서 `want > 0`(ab는 `2`)을 강제하며, `proven()`에서 `records` 행과 `evidence["files"]`·`entry`를 교차 검증한다. `configs/safety.yaml:4` 주석을 실제 동작(`dry` 포함)에 맞게 고친다. |
| F2-13 | P2 | F | `rby1_resfit/executor/robot_run.py:504-550`, `rby1_resfit/executor/robot_run.py:879-880` | `run_dry()`가 `ctx.env.arm()`을 호출하지 않아 `dry` 단계에서 독립 `Watchdog` 프로세스 기동·동작이 전혀 검증되지 않음 | `build()`(`879-880`)는 `Rby1Env`에 `watchdog=lambda: Watchdog(address, safety.limits)` 팩토리를 전달하고 `attempt()`(`365`)·`reset()`(`257`)은 `ctx.env.arm()`/`disarm()`을 호출하지만, `run_dry()`(`504-550`)는 `arm()`을 호출하지 않고 `ctx.operator.stopped`(`StdinKeyListener` 경로)만 확인한다. `Rby1Env`가 `arm()` 시점에 `Watchdog`를 기동하는 구조라면, 독립 watchdog 연결·스폰 결함이 `dry`에서 걸러지지 않고 실제 팔을 움직이는 `base_only`에서 처음 드러난다. | `[의심]` | `dry` 단계에서도 `Watchdog` 읽기 전용 연결·heartbeat·정지 경로를 검증(또는 `dry` 내 `arm()`/`disarm()` 수행)해 `base_only` 진입 전에 watchdog 이상을 조기 검출한다. |

---

## 3. Pass 2 결과

해당 없음

---

## 4. 사양 재검토

해당 없음 (§2 사양 자체의 안전 결함은 이번 영역 범위에서 발견되지 않았으며, 지적된 문제는 모두 구현의 사양 위반 또는 검증 누락이다.)

---

## 5. 커버리지 표

| 체크리스트 항목 | 확인함/못함 | 방법(정적 읽기, 첨부 범위) |
|---|---|---|
| 로봇으로 가는 모든 명령이 안전 모듈을 통과하는가 (우회 경로 grep) | 부분 확인 | 정적 읽기(`robot_run.py` 내 SDK 직접 호출 없음 확인; 단 `dry`의 `HoldRby1.connect()` 호밍 문제 F2-04 발견. `rby1_env.py`, `hold_rby1.py`, `episode_runner.py`, `recording_rby1.py` 등은 미첨부로 전체 우회 경로 미확인) |
| `safety.yaml` 누락·placeholder 시 거부. 토크·전류 임계, 작업공간 박스, over_insertion, 속도 한계 | 확인함 | 정적 읽기(`safety/config.py`, `configs/safety.yaml`, `robot_run.py`). F2-03, F2-05, F2-11 발견 (`safety/checks.py` 런타임 판정 로직은 미첨부) |
| 정지 경로에서 `disconnect()`를 부르지 않는가 | 부분 확인 | 정적 읽기(`robot_run.py` 내 `disconnect()` 호출 없음 확인; `rby1_env.py`, `hold_rby1.py`, `watchdog.py` 미첨부) |
| hold 1 s가 실제 명령에 적용되는가 | 부분 확인 | 정적 읽기(`safety/config.py:30,183-185`의 `1.0` 고정 및 `robot_run.py:859`에서 `HoldRby1(..., hold_time=safety.hold.hold_time)` 전달 확인; `hold_rby1.py` 내부 SDK 빌더 전달 여부는 미첨부) |
| 예외 발생 시 로봇이 마지막 목표를 계속 추종하는 경로가 없는가. watchdog 동작 | 부분 확인 | 정적 읽기(`robot_run.py:256-273,364-411,504-550`). F2-02, F2-13 발견 (`watchdog.py`, `rby1_env.py` 미첨부) |
| 단계 강제(`mock → dry → base_only → zero → train/eval/ab/full`)를 인자나 파일 조작으로 쉽게 우회할 수 있는가 | 확인함 | 정적 읽기(`robot_run.py`, `safety/config.py`, `deploy_stamp.py`, `configs/safety.yaml`). F2-01, F2-03, F2-04, F2-06, F2-07, F2-08, F2-09, F2-10, F2-12 발견 |
| 로봇 DB 설정(저역통과 필터 등)을 바꾸는 코드가 없는가 | 부분 확인 | 정적 읽기(첨부 4개 파일에 DB 변경 코드 없음 확인; `hold_rby1.py`, `recording_rby1.py` 등 미첨부) |

---

## 6. 확인하지 못한 것과 이유

다음 파일들이 첨부되지 않아 정적 검증을 수행하지 못했다.

- `rby1_resfit/safety/checks.py`: `Limits.__post_init__`의 부호·순서 검증 여부(`F2-05`), `check()`의 토크·전류 위반 예외 문자열이 `DRY_BLOCKING`과 일치하는지(`F2-06`), 작업공간 박스·over_insertion·속도·토크·전류 한계 실제 판정 로직.
- `rby1_resfit/executor/stage_detector.py`: `Rule.__post_init__`의 `close < opened`, `near_m <= far_m` 검증 여부(`F2-05`).
- `rby1_resfit/executor/episode_runner.py`, `rby1_resfit/executor/session.py`: `zero_required=True`일 때 실제 16차원 전체 비교 여부 및 예외 문자열이 `ZERO_CHECK`와 일치하는지(`F2-06`), `run_attempt` 정상/예외 반환 전 `env.stop()` 호출 여부, `F8` 판정 시 보상 0 고정 여부.
- `rby1_resfit/executor/rby1_env.py`, `rby1_resfit/safety/watchdog.py`, `rby1_resfit/robot/hold_rby1.py`: `HoldRby1`이 `hold_time=1.0`을 실제 SDK 명령 빌더에 전달하는지, 정지 경로에서 `disconnect()`를 부르지 않는지, 로봇 DB(저역통과 필터)를 읽기만 하는지, `Rby1Env`가 `Watchdog`를 `arm()`에서 기동하는지(`F2-13`), SDK 명령 빌더 직접 호출 우회 경로 존재 여부.
- `rby1_resfit/data/key_listener.py`: `StdinKeyListener`가 `atexit` 등으로 터미널 설정을 자동 복구하는지(`F2-10`).
- `rby1_resfit/executor/exchange.py`, `rby1_resfit/executor/evaluation.py`, `rby1_resfit/rl/learner.py`: `Exchange.receive`/`latest`의 체크포인트 검증, `BlindSchedule`의 `x`/`not_started` 처리, `agent.actor[-1]` 레이어 구조.
- `rby1_resfit/configs/robot.yaml`, `rby1_resfit/data/record_with_stages.py`, `rby1_resfit/robot/recording_rby1.py`: `robot.yaml` 실제 기본값 및 녹화 경로의 안전/DB/연결 동작.

---

## 7. 재현 테스트 코드

### F2-05 재현 테스트 (`safety/config.py` `limits`·`gate` 비정상 값 미검증)

```python
import tempfile
import unittest
from pathlib import Path

import yaml

from rby1_resfit.safety.config import load_safety, mock_values


class TestF205SafetyLimitsAndGateValidation(unittest.TestCase):
    def _load_modified(self, mutate):
        data = mock_values()
        mutate(data)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "safety.yaml"
            path.write_text(yaml.safe_dump(data))
            return load_safety(path)

    def test_negative_joint_margin_rejected(self):
        with self.assertRaises(ValueError):
            self._load_modified(lambda d: d["limits"].__setitem__("joint_margin_rad", -0.5))

    def test_nonpositive_torque_limit_rejected(self):
        with self.assertRaises(ValueError):
            self._load_modified(
                lambda d: d["limits"].__setitem__("torque_nm", {"right": [0.0] * 7, "left": [-1.0] * 7})
            )

    def test_nonpositive_max_pause_rejected(self):
        with self.assertRaises(ValueError):
            self._load_modified(lambda d: d["limits"].__setitem__("max_pause_s", -0.1))

    def test_inverted_workspace_box_rejected(self):
        def mutate(d):
            d["limits"]["left_min_m"] = [0.2, 0.2, 0.2]
            d["limits"]["left_max_m"] = [-0.2, -0.2, -0.2]

        with self.assertRaises(ValueError):
            self._load_modified(mutate)

    def test_inverted_gate_hysteresis_rejected(self):
        def mutate(d):
            d["gate"]["close"] = 0.8
            d["gate"]["opened"] = 0.2
            d["gate"]["near_m"] = 0.10
            d["gate"]["far_m"] = 0.02

        with self.assertRaises(ValueError):
            self._load_modified(mutate)


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: 위 `assertRaises(ValueError)` 중 하나라도 예외 없이 `load_safety()`가 반환되어 `AssertionError: ValueError not raised`로 실패하면 결함(`F2-05`)이 재현된 것이다.

---

### F2-06 재현 테스트 (`DRY_BLOCKING` 및 `ZERO_CHECK` 예외 문자열 정확 일치 의존)

```python
import dataclasses
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

from rby1_resfit.executor.kinematics import ModelM, Port
from rby1_resfit.executor.operator import Operator
from rby1_resfit.executor.rby1_env import Rby1Env
from rby1_resfit.executor.robot_run import (
    DRY_BLOCKING,
    MOCK_PROMPT,
    ZERO_CHECK,
    MockPi05,
    mock_setup,
)
from rby1_resfit.executor.session import run_attempt
from rby1_resfit.robot.mock_rby1 import mock_robot
from rby1_resfit.safety.checks import Rejected, check
from rby1_resfit.safety.config import load_safety


class TestF206ExactMessageCoupling(unittest.TestCase):
    def test_torque_or_current_rejection_matches_dry_blocking(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = mock_setup(Path(tmp) / "m")
            s = load_safety(files["safety.yaml"])
            port = Port.load(files["port.npz"])
            model = ModelM()
            op = Operator(say=lambda _: None)
            env = Rby1Env(mock_robot(s.hold.hold_time), op, mock=True, allow_real=False, commands=False, say=lambda _: None)
            obs = env.observe()

            # torque / current 필드에 한계 초과 값 주입
            updates = {}
            for f in dataclasses.fields(obs):
                val = getattr(obs, f.name)
                if any(k in f.name.lower() for k in ("torque", "tau", "current")):
                    arr = np.asarray(val, dtype=np.float64)
                    updates[f.name] = np.full_like(arr, 1e6)
            self.assertTrue(updates, "Obs에서 torque/current 필드를 찾지 못함")
            over = dataclasses.replace(obs, **updates)

            with self.assertRaises(Rejected) as ctx:
                check(model, port, over, over.state, over.state, s.limits, age=0.0, pause=0.0)
            self.assertIn(str(ctx.exception), DRY_BLOCKING)

    def test_zero_required_rejection_matches_zero_check_constant(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "m"
            files = mock_setup(root)
            s = load_safety(files["safety.yaml"])
            port = Port.load(files["port.npz"])
            model = ModelM()

            # init.pt 출력층을 0이 아닌 값으로 변조해 zero_required 위반 유도
            data = torch.load(files["init.pt"], map_location="cpu", weights_only=True)
            actor_sd = data["actor"] if "actor" in data else data["agent"]["actor"]
            last_bias_key = [k for k in actor_sd if k.endswith(".bias")][-1]
            actor_sd[last_bias_key] = torch.full_like(actor_sd[last_bias_key], 0.5)
            bad_ckpt = root / "nonzero.pt"
            torch.save(data, bad_ckpt)

            op = Operator(say=lambda _: None)
            env = Rby1Env(mock_robot(s.hold.hold_time), op, mock=True, allow_real=False, commands=True, say=lambda _: None)
            with self.assertRaises(Rejected) as ctx:
                run_attempt(
                    env, model, port, s.limits, MockPi05(), MOCK_PROMPT,
                    checkpoint=bad_ckpt, output=None, seed=[0, 1],
                    mode="eval", real=False, device="cpu", max_steps=s.max_steps,
                    rule=s.rule, episode_id="zero_msg_test", full_task=False,
                    zero_required=True,
                )
            self.assertEqual(str(ctx.exception), ZERO_CHECK)


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `self.assertIn(str(ctx.exception), DRY_BLOCKING)` 또는 `self.assertEqual(str(ctx.exception), ZERO_CHECK)`가 실패하면 `dry`의 토크·전류 차단 또는 `zero`의 비영 제안 차단이 예외 문자열 불일치로 누락되는 결함(`F2-06`)이 재현된 것이다.

---

### F2-13 재현 테스트 (`run_dry`에서 `Watchdog` 미기동)

```python
import tempfile
import unittest
from pathlib import Path

from rby1_resfit.executor.kinematics import ModelM, Port
from rby1_resfit.executor.operator import Operator
from rby1_resfit.executor.rby1_env import Rby1Env
from rby1_resfit.executor.robot_run import (
    MOCK_PROMPT,
    Context,
    MockDriver,
    MockPi05,
    mock_setup,
    run_dry,
)
from rby1_resfit.robot.mock_rby1 import mock_robot
from rby1_resfit.safety.config import load_safety


class _DummyWatchdog:
    def __init__(self, started: list[bool]):
        started.append(True)

    def beat(self):
        pass

    def close(self):
        pass

    def stop(self):
        pass


class TestF213DryArmsWatchdog(unittest.TestCase):
    def test_run_dry_starts_watchdog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "m"
            files = mock_setup(root)
            s = load_safety(files["safety.yaml"])
            port = Port.load(files["port.npz"])
            op = Operator(say=lambda _: None)
            driver = MockDriver(op)
            started = []
            env = Rby1Env(
                mock_robot(s.hold.hold_time), op, mock=True, allow_real=False, commands=False,
                sleep=driver.tick, phase=driver.notify, say=lambda _: None,
                watchdog=lambda: _DummyWatchdog(started),
            )
            ctx = Context(
                env, op, ModelM(), port, s, MockPi05(), MOCK_PROMPT,
                root / "dry_run", {"code": "test"}, None, True,
                tick=driver.tick, notify=driver.notify, say=lambda _: None,
            )
            run_dry(ctx)
            self.assertTrue(started, "run_dry() 동안 watchdog 팩토리가 한 번도 호출되지 않음")


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `self.assertTrue(started, ...)`가 실패하면 `run_dry()`가 `ctx.env.arm()`을 호출하지 않아 `dry` 단계에서 독립 watchdog 기동이 검증되지 않는 결함(`F2-13`)이 재현된 것이다.

