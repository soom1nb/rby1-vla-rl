---
reviewer: gemini (gemini-4-neon-high, agy)
type: merge
tag: merge_m3
date: 20261215
inputs: [docs/crossval/reviews/_prompts/pass1_digest_m3.md docs/merge/plan.md docs/crossval/claude_self_review.md]
---

# Pass 2 대조 검토 보고서 — 영역 G, H, I, J (실시간성, 데이터, 평가, 운영)

## 1. 요약

- **Pass 2 신규 지적 (심각도별)**: P0 0건, P1 5건 (`[정적 확인]` 1건, `[의심]` 4건), P2 1건 (`[정적 확인]` 1건), P3 0건 — **총 6건** (`M3-01`~`M3-06`)
- **Pass 1 지적 재평가 (G·H·I·J 51건)**: 유지 50건, 심각도 변경 1건 (`H-11`: P3 → P2), 철회 0건
  - 재평가 후 G·H·I·J 누적: **P0 6건, P1 28건, P2 22건, P3 1건** (총 57건; `I-09`/`J-02`, `I-14`/`J-07` 일부 중복 포함)
- **실로봇 RL 진입 가능 여부**: **불가** — Pass 1의 P0 6건(`J-01` `dry --real` 무조건 `TypeError`, `G-01` 이중 추론 공백·heartbeat 리셋, `G-02` `pace()` 0 ms 2-step 버스트, `G-03` 합성 `timestamp` 동결 검사 우회, `G-04` watchdog-송신 경합 F8 폐기, `G-05` 스텝 1+ 잔차 불변식 위반 F8 은폐)이 통합 근거(`plan.md`)나 자체 검토(`claude_self_review.md`)로 하나도 해소되지 않았으며, Pass 2 대조에서 `verify.sh`/mock 검증의 구조적 사각지대(`M3-06`), 폐기 대상 `StdinKeyListener`의 실로봇 실행기 잔존(`M3-01`), 실로봇 A/B `--catalogue` 필수 사양 불일치(`M3-02`), 1회 평가 발행에 의한 최고 체크포인트 삭제 위험(`M3-03`)까지 추가 확인되었다.

---

## 2. 지적 표 (Pass 2 신규)

| ID | 심각도 | 영역(A~J) | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| M3-01 | P1 | J/I | `docs/merge/plan.md` §1("버리는 구현"), `rby1_resfit/executor/robot_run.py:863,877`, `rby1_resfit/data/key_listener.py:16-66` | `plan.md` §1에서 ADR-042(원칙 9: 공식 LeRobot `TerminalKeyListener` 우선)에 따라 폐기하기로 한 레거시 `StdinKeyListener`가 실로봇 실행기 `robot_run.py`에 그대로 남아 있음. `StdinKeyListener`는 ANSI 이스케이프 시퀀스를 파싱하지 못하므로(`H-11`), 운영자가 방향키·기능키(예: Delete `\x1b[3~`, PageUp `\x1b[5~`, F5 `\x1b[15~`)를 실수로 누르면 내부 숫자 바이트(`1`, `3`, `5` 등)가 `Operator`에 직접 전달되어 성공(`1`) 또는 실패 코드(`2~7`)가 오입력될 위험이 있고, `stop()`도 호출되지 않음(`J-10`). 또한 `H-11` 안내대로 `key_listener.py`를 삭제하면 `robot_run.py`가 즉시 `ImportError`로 파손됨. | `docs/merge/plan.md` §1 Row 1 & "버리는 구현"(`data/key_listener.py` 대체 명시) vs `J-10`(`robot_run.py:863,877` `StdinKeyListener.start()` 호출) 및 `H-11`(`key_listener.py:16-66` 이스케이프 시퀀스 미파싱). 실제 `StdinKeyListener`가 ANSI 시퀀스의 숫자 바이트를 콜백에 넘기는 동작은 코드 미첨부로 `[의심]`. | `[의심]` | `robot_run.py`를 공식 `TerminalKeyListener`(+Esc 무시, `finally`에서 `stop()` 보장)로 교체한 뒤 `data/key_listener.py`를 삭제한다. |
| M3-02 | P1 | I/J | `docs/merge/plan.md` §1 Row 17, `rby1_resfit/executor/robot_run.py:649-653,812` | 통합 계획이 `robot_run ab --catalogue`를 "(선택)"으로 기술해 §2 보충 확정 사양(ADR-035~045: "실로봇 A/B는 평가용 시작 자세 목록이 필수다")과 정면 충돌하며, 실제 `robot_run.py`가 실로봇 `ab --real`에서 `--catalogue` 미지정을 거부하는지 불확실함. | `docs/merge/plan.md` §1 Row 17 인터페이스 변경에 `robot_run ab --catalogue`(선택)로 기재됨. `I-02`(`robot_run.py:812`)는 `--catalogue`가 주어졌을 때의 split 검사만 확인했고 `--catalogue` 생략 시 실기 `ab` 거부 여부는 코드 미첨부로 `[의심]`. | `[의심]` | `robot_run.py`에서 `stage == "ab"`이고 `not mock`이면 `--catalogue` 미지정 시 `robot.connect()` 이전에 즉시 거부하고, `docs/merge/plan.md` §1 Row 17을 필수로 정정한다. |
| M3-03 | P1 | I/J | `rby1_resfit/executor/robot_run.py:620-622`, `rby1_resfit/rl/retention.py:22-29,39-40` | `stage_eval`이 매 시행 직후 `publish_scores()`를 호출(`I-14`)하는 구조와 `retention.best_evaluated()`(`J-06`)가 결합해, 10회 평가 중 1회차 단일 성공(`valid=1, success=1`, 100%)이 즉시 발행되면 충분히 평가된 기존 최고 체크포인트(예: `valid=10, success=9`, 90%)를 `eval 최고 1개` 자리에서 밀어내어 `retention.keep()`이 진짜 최고 체크포인트를 영구 삭제할 위험이 있음. | `I-14`(`robot_run.py:620-622`: 매 시도 완료마다 `publish_scores()` 호출)와 `J-06`(`retention.py:22-29`: `best_evaluated()`가 `row.get("valid", 0)`과 `row["success"]`로 선정)을 영역 I·J 간 교차 대조. `retention.py`가 최소 유효 시행 수(예: `safety.yaml` 기준)를 강제하는지 원문 미첨부로 `[의심]`. | `[의심]` | `retention.best_evaluated()`에 최소 유효 평가 횟수 기준(예: `min_valid`)을 강제하고, `stage_eval`은 예정 평가 횟수 완료 시점(또는 최소 기준 도달 후)에만 `best` 후보로 발행한다. |
| M3-04 | P1 | J/F | `docs/merge/plan.md` §4 N6, `docs/crossval/claude_self_review.md` §1 J, `rby1_resfit/executor/robot_run.py:92-94,345-357,650-652` | `plan.md` §4 N6가 통합 필수 항목으로 정한 `rl_digest`와 `f8_reason` 기록이 단계 키·A/B 바인딩·실행 로그에서 누락되었을 가능성. 특히 `rl.yaml` 해시(`rl_digest`)는 `claude_self_review.md` §1 J의 단계 키 목록과 Pass 1 `J-02`/`I-09` 어디에도 나타나지 않아, 학습 하이퍼파라미터 변경이 단계 강제·재현 기록에 추적되지 않음. | `docs/merge/plan.md` §4 N6은 "`cycle_log`, `result.json`, stage 기록에 `git`, `safety_digest`, `rl_digest`, `f8_reason`을 넣는다"고 명시했으나, `docs/crossval/claude_self_review.md` §1 J의 단계 키 목록은 "코드, safety digest, 보정 ID, π0.5 ID, init sha256"만 열거함. 실제 `robot_run.py`의 `rl_digest`·`f8_reason` 기록 여부는 코드 미첨부로 `[의심]`. | `[의심]` | `stage_key`, `cycle_log.jsonl`, `stage_log.jsonl`, A/B `evaluation_setup.json`에 `rl_digest`를 포함하고, F8 종료 시 `f8_reason`(안전 한계 항목/watchdog/운영자 `s`)이 반드시 비공백으로 기록되도록 강제한다. |
| M3-05 | P2 | I/G/J | `docs/merge/plan.md` §1("버리는 구현"), `rby1_resfit/executor/evaluation.py:18-184`, `rby1_resfit/executor/session.py:138-139`, `rby1_resfit/data/key_listener.py:16-66` | `plan.md` §1("버리는 구현")에서 삭제·대체하기로 확정한 3개 구모듈(`executor/evaluation.py`, `session.FullTaskPreview`, `data/key_listener.py`)이 통합본 `integration/final`에 잔존·혼용되어 이중 경로와 버그를 양산함. | `docs/merge/plan.md` §1 Row 14 및 "버리는 구현"은 세 항목을 폐기 대상으로 명시했으나, Pass 1에서 `evaluation.py`(`I-01`, `I-03`, `I-08`, `I-15`: `ab_assign.py`와 `full.csv` 경로 충돌 및 `export_full` 모순 크래시 유발), `FullTaskPreview`(`G-15`: 3D 하드코딩 버그 잔존), `key_listener.py`(`H-11`, `J-10`: `robot_run.py`가 사용 중)가 모두 확인됨. | `[정적 확인]` | `evaluation.py` 기능을 `ab_assign.py`로 단일 통합(또는 계획 문서·책임 경계 명시적 재정의), `FullTaskPreview` 삭제, `robot_run.py`의 `TerminalKeyListener` 이행 후 `data/key_listener.py` 삭제. |
| M3-06 | P1 | J/I | `docs/crossval/claude_self_review.md` 서두 & §1 I, `rby1_resfit/executor/robot_run.py:954,974-978,986-987,1091`, `rby1_resfit/executor/robot_run.py:407,419` | 통합 검증 스위트(149개 단위 테스트 + `stage_mock` + e2e 1~10)가 실로봇 핵심 경로 3곳—(1) `StageLog.record()`를 거치는 `dry` 완료 경로(`J-01`), (2) `full --checkpoint` 잔차 게이트 전환 경로(`I-11`), (3) `stage_ab` 예외/거부 시 콘솔 마스킹 경로(`I-03`)—을 모두 우회하면서 "전체 통과"로 판정해 P0 진입 차단 버그와 블라인드 누출을 놓침. | `docs/crossval/claude_self_review.md` 서두("단위 테스트 149개와 완료 기준 1~10 mock 종단 검사 통과") 및 §1 I("콘솔 출력 검사 e2e 8") vs `J-01`(`MOCK_PLAN` `robot_run.py:954`에 `dry` 부재 + `--mock`에서 `ctx.log is None`), `I-11`(`robot_run.py:974-978` `full`에 `--checkpoint` 미전달, `ab` `attempts==0` 공허 통과), `I-03`(`robot_run.py:407,419` 예외 원문 콘솔 출력). | `[정적 확인]` | (1) `StageLog`를 활성화한 `dry` 완료 회귀 테스트, (2) 학습 스냅숏 `--checkpoint`를 넣은 `stage_mock` `full`·`ab`(최소 2회) 테스트, (3) `ab`에서 예외/거부 주입 시 콘솔 출력 중립성 검증을 `verify.sh` 필수 게이트에 추가한다. |

---

## 3. Pass 2 결과

### (a) 동의하지 않는 통합 결정

1. **실행 CLI를 Y `robot_run.py` 뼈대로 두고 X `executor/loop.py`와 X 테스트 구조를 분해·재이식한 결정 (`docs/merge/plan.md` §0, §1 Row 14, `docs/crossval/claude_self_review.md` §2.1)**
   - **약한 근거**: `plan.md` §0은 Y `robot_run` 선택 이유로 (1) 플러그인 어댑터(`HoldRby1`, ADR-008)와 (2) 리셋 키 `t` 흐름(Q4)을 들었다. 그러나 어댑터(`Rby1Env`)와 실행기 CLI(`loop` vs `robot_run`)는 인터페이스로 분리 가능하므로, 어댑터 선택이 CLI 선택의 충분한 근거가 되지 않는다.
   - **실제 결과**: X의 `stages`, `full_task`, `BlindSchedule`, `StartCheck`, `exchange`, `watchdog`을 Y `robot_run.py`에 사후 이식하면서 통합 이음매 결함이 집중 발생했다(`J-01` `dry` `StageLog.record()` `TypeError`, `I-02` `stage_eval` `train` split 고정, `I-03` `stage_ab` 오류/지연/로그 블라인드 누출, `I-05` `full`의 정렬 전용 `max_steps` 공유, `I-12` `robot.connect()` 이후 `check_actor`/`BlindSchedule` 검증 및 plan별 경로 미분리, `I-14`/`J-07` `stage_eval`의 `publish_scores` `RETRYABLE` 미처리). 게다가 `claude_self_review.md` §2.1이 인정했듯 X 테스트를 같은 형태로 옮기지 못해 `J-01`과 `I-11`이 검증망을 통과했다(`M3-06`).
2. **Y `Rby1Env`/`HoldRby1` 위에 X `full_task`·독립 `watchdog`을 결합하면서 실시간 페이싱·타임스탬프·정지 경합 계약을 재설계하지 않은 결정 (`plan.md` §1 Row 6, 12, 16)**
   - **약한 근거**: 플러그인 명령 동역학 유지(ADR-008)를 위해 Y `HoldRby1`을 채택한 것은 타당하지만, 그 상위 `Rby1Env`의 타이밍·관측 구현을 그대로 유지한 채 X의 게이트 ON 이중 추론과 별도 프로세스 watchdog을 얹었다.
   - **실제 결과**: `Rby1Env.observe()`의 `beat()` 호출 + X 2차 추론이 결합해 `hold_time=1.0 s`·`max_pause` 감시가 무력화되었고(`G-01`), `Rby1Env.pace()`의 0 ms 스킵(`G-02`), 합성 `Observation.timestamp`(`G-03`), 외부 watchdog `cancel_control()`과 `HoldRby1._send_arms()` 경합에 의한 F8 폐기(`G-04`), 리셋 `retreat()`→`move_joints()` 연속 `observe()` 크래시(`G-06`) 등 영역 G의 P0·P1 결함이 집중 발생했다.
3. **공식 변환기 무수정 원칙을 내세워 `convert_v3_to_v2.py`를 단일 `--source`·영상 해시 미기록 상태로 둔 결정 (`plan.md` §1 Row 2~3, §3 "남은 [결정 필요]")**
   - **약한 근거**: `plan.md` §1 Row 3은 "`third_party`를 고치지 않는다"고 했으나, `claude_self_review.md` §1 H가 인정했듯 `third_party/lerobot_conversion`은 이미 `qa_episodes`를 import하고 있다.
   - **실제 결과**: ADR-042/044로 확정된 12/15 옛 지시문 시연 재활용이 신규 최종 지시문 시연과 하나의 v2.1 학습셋으로 합쳐질 수 없게 막혔고(`H-01`), 변환 산출물의 3대 카메라 MP4 무결성과 `tasks.jsonl` 프롬프트 변조도 검증되지 않는다(`H-03`).
4. **녹화 래퍼에만 공식 `TerminalKeyListener`를 적용하고 실로봇 실행기(`robot_run.py`)에는 폐기 대상 `StdinKeyListener`를 남긴 결정 (`plan.md` §1 Row 1 & "버리는 구현")**
   - **약한 근거**: ADR-042(원칙 9)와 X N2 수정(화살표 분리·Esc 처리)을 녹화 도구에만 적용하고, 더 위험한 실로봇 실행기에는 `plan.md` §1에서 폐기하기로 한 `data/key_listener.py`를 그대로 사용했다(`M3-01`, `J-10`).
5. **실로봇 A/B의 `--catalogue`를 `plan.md` §1 Row 17에서 `(선택)`으로 둔 결정**
   - **사양 충돌**: §2 보충(ADR-035~045)의 "실로봇 A/B는 평가용 시작 자세 목록이 필수다"와 직접 충돌한다(`M3-02`).
6. **`executor/evaluation.py`를 폐기 목록에 올리고(`plan.md` §1) 실제로는 `ab_assign.py`와 병존시킨 결정**
   - **실제 결과**: 두 모듈 간 스키마·파일 생성 책임이 어긋나 `full.csv` 경로 충돌(`I-15`), 게이트 미발화 시 `export_full()` 무조건 크래시(`I-01`), 체크포인트·설정 무구분 합산(`I-08`)을 초래했다(`M3-05`).

### (b) Claude 자체 검토(`claude_self_review.md`)가 "문제 없음"이라 했지만 Pass 1에서 문제를 찾은 항목

| 영역 | Claude 자체 검토의 "문제 없음" 주장 (`claude_self_review.md` §1) | Pass 1(+Pass 2)에서 확인된 반증 |
|---|---|---|
| **G (실시간성)** | "스냅숏은 임시 파일 → rename으로 발행하고 실행기가 이력·설정을 대조한다(`exchange.py` `receive`)." (약점도 "실측 부재·timeout 설정에 기대고"로만 한정) | - `G-01`(P0): `full_task` 이중 추론이 `observe()` 내 `beat()`로 watchdog을 리셋하고 `policy.latency`를 덮어써 timeout/`max_pause`·`hold_time` 방어를 코드 차원에서 우회<br>- `G-02`(P0): `Rby1Env.pace()`가 `delay <= 0` 시 대기 없이 반환해 0 ms 관측 + 2-step 명령 버스트 확정 유발<br>- `G-03`(P0): `Observation.timestamp`가 `clock() - 1/30` 합성값이라 `limits.max_age` 동결 검사 자체가 무력화<br>- `G-10`(P1): `exchange.receive()`가 `RETRYABLE`에서 `deadline`을 건너뛰어 무한 대기하고 `rsync`에 `ConnectTimeout`/subprocess `timeout` 부재로 `abort()` 불가<br>- `G-14`(P2): `binding.json`·`run_id` 최초 쓰기 비원자적, 임시파일 실패 시 정리 누락 |
| **F/B (교차 영향)** | "송신은 `_send` 하나로 모이고 그 앞에서 `check`·`check_reset`을 지난다. 정지는 stream cancel + `cancel_control`. 단계 사슬은 증거 sha256과 기준 재확인으로만 열린다." / "보정 0이면 송신값이 base와 비트 단위로 같다(e2e 6)." | - `G-04`(P0 `[의심]`): watchdog `cancel_control()`과 `HoldRby1._send_arms()` 경합 시 F8이 `SystemFault`(x)로 폐기(`plan.md` §5 수정 미완)<br>- `G-05`(P0) + `I-07`(P1): 스텝 1+의 `zero_required`/비정상 residual 위반이 F8로 은폐되고, `zero` 합격 판정의 `max_residual_q`가 왼팔 `7:14`만 검사<br>- `G-08`(P1), `G-09`(P1): `Watchdog.require()`가 `cancel_control()` 실패(`-3`)를 `s` 키에 가려 F8로 강등, `close()`가 좀비 watchdog 미종료<br>- `J-01`(P0): `dry --real` 완료 시 `StageLog.record()` `TypeError` 무조건 크래시로 단계 사슬 진입 불가 |
| **H (데이터)** | "QA가 mock·모델·왼손 삽입·성공·키 기록·타이밍·sidecar 일치를 검사한다. 변환기는 선택 목록 해시를 남기고 openpi가 다시 검사한다(e2e 1). 옛 지시문 에피소드는 운영자 순서 기록이 있어야 받는다." | - `H-01`(P1): 옛 지시문 시연과 신규 시연을 단일 v2.1 학습셋으로 합칠 경로 부재<br>- `H-02`(P1 `[의심]`): 재인코딩 시 `frame.pict_type` 미초기화<br>- `H-03`(P1): `resfit_selection.json`에 3대 카메라 MP4 해시 누락 및 `tasks[0]["task"] == manifest["task"]` 미검증<br>- `H-04`(P1 `[의심]`), `H-05`(P1): `align_only` `a` 전 중단 시 `SystemExit`로 `finalize()` 누락 위험, 성공 직후 `q`로 `aborted` 덮어쓰기 및 리셋 키 오염<br>- `H-06`(P2): 최종 지시문 + `task_order=="legacy"` 에피소드가 QA 통과<br>- `H-09`(P2), `H-10`(P2): `fps_median` 상한 누락, `time.time()` 벽시계 의존, 카메라 `shape`(회전) 미검증 |
| **I (평가)** | "A/B는 계획 키에 묶이고, 결과를 시행 순서대로 중립 메모로 쓴다. 재개 때 실행 기록과 대조한다. `base_only`와 `eval`은 같은 `run_attempt` 경로이고 actor 유무만 다르다." | - `I-01`(P1): `full` 잔차 시행에서 게이트 미발화 시 `export_full()` 무조건 크래시<br>- `I-02`(P1): `stage_eval`이 `split="train"`만 허용해 held-out 평가 불가, `base_only`는 `--catalogue` 미지원<br>- `I-03`(P1): `stage_ab` 콘솔에 raw `{exc}`/`{reason}` 출력, residual 전용 `digest`/`load_policy` 지연 비대칭, 평문 `cycle_log.jsonl`로 블라인드 누출<br>- `I-04`(P1 `[의심]`): `mode`·actor 분기에 따른 게이트/기구학/페이싱 동일성 미검증<br>- `I-05`(P1 `[의심]`): `full`이 정렬 전용 `max_steps` 공유<br>- `I-06`(P1): `StartCheck` 비유한 값이 `ctx.write(allow_nan=False)` 크래시 유발(ADR-040 위반)<br>- `I-08`(P1), `I-09`(P1): `export_full()` 체크포인트·설정 무구분 합산, `evaluation_setup.json` 바인딩에 `code`·`prompt` 누락 |
| **J (운영)** | "체크포인트 보존(최신 3 + 25마다 1 + eval 최고 1), 단계 키(코드, safety digest, 보정 ID, π0.5 ID, init sha256), git 없는 기기용 스탬프." | - `J-01`(P0): `dry --real` `StageLog.record()` `TypeError` 크래시<br>- `J-02`(P1), `M3-04`(P1 `[의심]`): `robot.yaml`/`task_prompt`/설정 스냅숏·`rl_digest`·`f8_reason` 누락<br>- `J-03`(P1), `H-08`(P2): `code_version()`/`deploy_stamp`가 `rby1-lerobot`·`third_party/lerobot` 및 untracked `.py` 내용 변경을 미감지, `record_with_stages.py` 스탬프 폴백 누락<br>- `J-04`(P1), `J-05`(P1): 런북 큰따옴표 `~` 미확장, `README.md` `mock` 안내 모순(`/tmp` 증거 유실 + 단계 초기화 미고지)<br>- `J-06`(P2 `[의심]`), `M3-03`(P1 `[의심]`): `retention.py` `latest=0`/`every<=0`/비방어적 JSON 파싱 및 1회 평가 발행에 의한 최고 체크포인트 삭제 위험 |

### (c) 버려진 브랜치의 구현이 더 나았던 부분

1. **X의 `executor/loop.py` + 전용 테스트 묶음(`test_evaluation_flow.py`, `test_review_regressions.py`) (`plan.md` §1 Row 14·16·17·19, §6, `claude_self_review.md` §2.1)**
   - X는 `Live` 어댑터의 명령 동역학 결함(B2)이 있었으나, 그 위의 실행 흐름(`full_task`, `BlindSchedule`, `StartCheck`, `stages`, `exchange`, 시도별 `result.json`에 `safety_stop`·`error`·영상 통합 기록)과 회귀 테스트는 처음부터 일관된 구조로 작성되어 있었다. `HoldRby1` 어댑터만 교체하지 않고 X의 실행기와 테스트를 해체해 Y `robot_run.py`에 재구현하면서 `J-01`, `I-02`, `I-03`, `I-05`, `I-11`, `I-12`, `J-10` 같은 통합 회귀가 다수 발생했다.
2. **Y의 교환 실패 내성 대기 로직 (`plan.md` §1 Row 18 & "버리는 구현", §5 X N4)**
   - `plan.md` §1은 X 6632c14의 `exchange.py`·`learner_service.py`를 채택하면서 "교환 실패를 견디는 대기(Y의 동작)를 X 코드에 넣는다"고 계획했다. 그러나 실제 통합본에서는 X `exchange.receive()`의 `timeout`/`RETRYABLE` 분기가 꼬여 무한 대기·`rsync` 블로킹이 남았고(`G-10`), `stage_eval`의 `publish_scores()`에도 `RETRYABLE` 방어가 빠져(`I-14`, `J-07`) Y가 갖고 있던 일시적 통신 장애 내성이 온전히 이식되지 못했다.
3. **X의 실제 SDK 상태 시각 기반 신선도 검사 설계 (`plan.md` §1 Row 8 vs `G-03`)**
   - X는 포트 보정 도구(`capture_port_pairs`)에서 SDK 상태 시각 증가 여부를 직접 검사해 오래된 상태를 걸렀다(`plan.md` §1 Row 8). 반면 통합본이 유지한 Y `Rby1Env.observe()`는 실제 카메라·텔레메트리 타임스탬프를 쓰지 않고 `clock() - 1/30`으로 합성해(`G-03`) 온라인 실행 중 카메라 동결 탐지를 원천 상실했다.

### Pass 1 지적 재평가

| Pass 1 ID | 판정(유지/변경/철회) | 새 심각도 | 이유와 근거 |
|---|---|---|---|
| G-01 | 유지 | P0 | `plan.md` §1 Row 6·16(X 게이트 ON 재요청 + Y `Rby1Env`) 통합 이음매에서 발생. `claude_self_review.md` §1 G의 timeout 의존 가정 자체를 깨뜨림. |
| G-02 | 유지 | P0 | `claude_self_review.md` §1 G는 30 Hz 지터를 실측 부재로만 봤으나, `pace()`의 0 ms 스킵은 정적 확인된 결정적 버스트·0 ms 관측 결함. |
| G-03 | 유지 | P0 | `claude_self_review.md` §1 F(`safety/checks.py` 통과) 및 §3(카메라 지연 미확인)을 반증. 합성 `timestamp`로 `max_age` 검사가 영구 우회됨. |
| G-04 | 유지 | P0 | `plan.md` §5 "F8 분류 (X S6·B1, Y V3)"가 쓰기 직후 F8 손실을 수정했다고 했으나 Y `HoldRby1` + X 독립 watchdog 경합에서 재발 위험(`[의심]`). |
| G-05 | 유지 | P0 | `plan.md` §5(Y B17)·`claude_self_review.md` §1 B("보정 0 비트 동일") 및 §2 사양을 정면 위반. 스텝 1+ 잔차 불변식 위반이 F8로 은폐됨. |
| G-06 | 유지 | P1 | `plan.md` §5(Y B7 저속 관절공간 리셋) 및 X 게이트 `n_on` 히스테리시스 통합부에서 연속 `observe()` 크래시 및 주기 무력화 위험(`[의심]`). |
| G-07 | 유지 | P1 | `plan.md` §1 Row 12에서 유지한 Y `Rby1Env`의 두 순차 상태 조회 간 비원자성으로 이동 중 `atol=1e-5` 중단 위험(`[의심]`). |
| G-08 | 유지 | P1 | `plan.md` §1 Row 12(ADR-036·037)로 채택한 watchdog에서 `cancel_control()` 실패(`-3`)가 `s` 키에 가려 F8로 강등됨. |
| G-09 | 유지 | P1 | `plan.md` §1 Row 12로 채택한 독립 watchdog의 `close()` 타임아웃 시 좀비 프로세스 미정리. |
| G-10 | 유지 | P1 | `plan.md` §5 "교환 실패·지연 (X N4, Y B1)"의 "timeout 제거·`q` 중단" 계획이 `exchange.py`에 불완전 반영되어 무한 대기 및 `rsync` 블로킹 잔존. |
| G-11 | 유지 | P2 | `claude_self_review.md` §1 G의 추론 지연 위험을 매 chunk ZMQ 재연결이 가중시키며 `TimeoutError`/`SystemFault` 예외 체계 불일치. |
| G-12 | 유지 | P2 | Y `Rby1Env` + X watchdog 결합부의 `interrupt()`/`disarm()` 스레드 경합. |
| G-13 | 유지 | P2 | `plan.md` §3 Q4(ADR-038)·§5 Y B7 수정으로 유지한 텔레옵 리셋 경로에서 watchdog 정지 시 `self.stop()` 누락. |
| G-14 | 유지 | P2 | `claude_self_review.md` §1 G("임시 파일 → rename") 주장에 반해 `binding.json`·`run_id` 최초 쓰기 비원자적 및 임시파일 정리 누락. |
| G-15 | 유지 | P2 | `plan.md` §1("버리는 구현")에서 `FullTaskPreview`가 폐기 대상이므로 차원 수정보다 클래스 삭제(`M3-05`)로 해소하는 것이 타당. |
| H-01 | 유지 | P1 | `plan.md` "개정 1" #4·§3 "추가(ADR-042)"는 12/15 옛 지시문 호환을 약속했고 §3은 단일 v3 혼재만 언급했으나, 별도 v3로도 신규 시연과 병합 경로가 없음. |
| H-02 | 유지 | P1 | `plan.md` §1 Row 3의 공식 변환기 무수정 유지와 무관하게 GOP 중간 절단 재인코딩 시 `pict_type` 미초기화 위험(`[의심]`). |
| H-03 | 유지 | P1 | `claude_self_review.md` §1 H("선택 목록 해시 대조")를 반증. 3대 카메라 MP4 해시 및 `tasks[0]["task"]` 일치가 미검증됨. |
| H-04 | 유지 | P1 | `plan.md` §1 Row 1 녹화 래퍼의 `align_only` 실기 모드 `a` 전 중단 시 `SystemExit`로 `finalize()` 누락 위험(`[의심]`). |
| H-05 | 유지 | P1 | `plan.md` §1 Row 1 키 체계 이식 시 성공 직후 `q`의 `aborted` 덮어쓰기 및 리셋 구간 키 오염. |
| H-06 | 유지 | P2 | `claude_self_review.md` §1 H·§2.4(ADR-044) 순서 검사가 최종 지시문 레코드에 적용되지 않아 `task_order=="legacy"`를 통과시킴. |
| H-07 | 유지 | P2 | `plan.md` §1 Row 1 키 변경 후 `CODEMAP.md` 미반영 및 `A`(CapsLock) 대소문자 처리 불일치. |
| H-08 | 유지 | P2 | `claude_self_review.md` §1 J("git 없는 기기용 스탬프")와 ADR-035~045가 `record_with_stages.py`에 미적용. |
| H-09 | 유지 | P2 | `claude_self_review.md` §1 H("QA 타이밍 검사")의 누락: `fps_median` 상한 부재 및 `time.time()` 벽시계 의존. |
| H-10 | 유지 | P2 | `claude_self_review.md` §1 D/H의 누락: QA의 카메라 `shape`(회전) 미검증 및 실기 `repo_id` 사전 검사 부재. |
| H-11 | **변경** | **P2** | Pass 1에서는 `data/key_listener.py`를 미사용 레거시로 판단해 P3로 두었으나, `J-10` 대조 결과 `robot_run.py:863,877`이 이를 실사용 중이며 `plan.md` §1("버리는 구현")과 충돌하고 `M3-01` 위험으로 직결됨. 단순 삭제가 아닌 `TerminalKeyListener` 이행 후 제거 필요(`_write_torque` 비원자성 유지). |
| I-01 | 유지 | P1 | `plan.md` §1에서 `evaluation.py` 폐기를 계획하고도 `ab_assign.py`와 병존시킨 결과 게이트 미발화 시 모순 크래시 발생(`M3-05`). |
| I-02 | 유지 | P1 | `plan.md` §0·§1 Row 17의 held-out 시작 자세 정책이 `stage_eval`(`train` 고정) 및 `base_only`(미지원)에 미적용. |
| I-03 | 유지 | P1 | `claude_self_review.md` §1 I("콘솔 출력 검사 e2e 8")가 놓친 오류 원문 출력·지연 비대칭·평문 로그 3중 블라인드 누출. |
| I-04 | 유지 | P1 | `claude_self_review.md` §1 I는 "`base_only`와 `eval`은 actor 유무만 다르다"고 주장했으나 그 분기에 따른 FK/야코비안/페이싱 동일성이 미검증(`[의심]`). |
| I-05 | 유지 | P1 | X `full_task`를 Y `safety.yaml`에 이식하면서 `full_max_steps`를 분리하지 않아 정렬 전용 한계를 공유(`[의심]`). |
| I-06 | 유지 | P1 | `plan.md` §3 Q6(ADR-040: 예외 시 세션 유지)·§5(Y B4·X B4 수정)를 위반하는 `allow_nan=False` 미처리 크래시. |
| I-07 | 유지 | P1 | `plan.md` §5(Y B17) 및 `claude_self_review.md` §1 B("보정 0 비트 동일") 위반: `zero` 합격 판정이 왼팔 `7:14`만 검사(`G-05`와 결합 시 위험 가중). |
| I-08 | 유지 | P1 | `plan.md` §1 Row 17·19의 설정 바인딩이 `export_full()`에 빠져 복수 체크포인트·설정이 무구분 합산됨. |
| I-09 | 유지 | P1 | `plan.md` §4 N6·`claude_self_review.md` §1 I/J 바인딩에서 `code`·`prompt` 누락(`J-02`와 일부 중복되나 A/B `evaluation_setup.json` 관점으로 유지). |
| I-10 | 유지 | P2 | `ab_assign.plan()`의 pair 순서 비균형 배정. `plan.md`·`claude_self_review.md` 모두 미검토. |
| I-11 | 유지 | P2 | `claude_self_review.md` 서두의 mock 종단 검증 신뢰도를 훼손(`full --checkpoint` 미실행, `ab` 공허 통과; `M3-06` 연계). |
| I-12 | 유지 | P2 | Y `robot_run.py` `build()`에 X `BlindSchedule`/`check_actor`를 결합하면서 `robot.connect()` 이후 검증 및 `ab` plan 경로 충돌 발생. |
| I-13 | 유지 | P2 | `confirm()`의 `auto == "success"` 거부 버그 및 `q` 입력 시 완료 시행 `"x"` 무경고 덮어쓰기. |
| I-14 | 유지 | P2 | `plan.md` §5(X N4 교환 내성) 수정이 `stage_eval` `publish_scores()`에 누락(`J-07` 중복; 1회 발행과 `retention.best_evaluated()` 상호작용에 의한 최고 체크포인트 삭제 위험은 `M3-03` P1으로 분리). |
| I-15 | 유지 | P3 | `plan.md` §1과 달리 `evaluation.py`·`ab_assign.py`가 공존해 생긴 `full.csv` 충돌 및 `residual_async` 허용 등 부차 결함. |
| J-01 | 유지 | P0 | `plan.md` §3 Q5(ADR-039)·§5(단계 강제)의 첫 실기 관문인 `dry --real`이 무조건 `TypeError`로 차단. `claude_self_review.md`의 mock 검증이 `ctx.log is None`이라 미검출(`M3-06`). |
| J-02 | 유지 | P1 | `plan.md` §4 N6·`claude_self_review.md` §1 J의 재현성 기록에서 `robot.yaml`/`task_prompt`/설정 스냅숏·`dry` 메타데이터 누락(`I-09`·`M3-04` 연계). |
| J-03 | 유지 | P1 | `claude_self_review.md` §1 J("단계 키 코드, 스탬프")가 `rby1-lerobot`·`third_party/lerobot` 및 untracked `.py` 내용 변경을 감지하지 못함. |
| J-04 | 유지 | P1 | `plan.md` §7 Step 13(문서-CLI 대조) 및 `claude_self_review.md` §1 J("일부만 돌려 봄")에서 누락된 런북 큰따옴표 `~` 미확장 오류. |
| J-05 | 유지 | P1 | `plan.md` §5(단계 사슬 재실행 시 초기화 + 증거 sha256)로 변경한 뒤 `README.md`의 `mock` 안내와 `/tmp` 예시를 미갱신. |
| J-06 | 유지 | P2 | `claude_self_review.md` §1 J("체크포인트 보존")의 `latest=0`/`every<=0`/비방어적 JSON 파싱 결함(`[의심]`, `M3-03` 연계). |
| J-07 | 유지 | P2 | `I-14`와 동일 위치(`robot_run.py:620-622`) 중복 지적. `plan.md` §5(X N4 교환 실패 내성) 수정이 `stage_eval`에서 누락됨(`[의심]`). |
| J-08 | 유지 | P2 | `plan.md` §1 Row 1(키)·§3 Q1(ADR-035 작업 순서)·§7 Step 13(문서 정리)의 `README.md`·런북·CLI 도움말 반영 누락. |
| J-09 | 유지 | P2 | `plan.md` §4 N3의 `verify.sh`가 심볼릭 링크 경로에서 실패하고 저장소 추적 파일(`docs/merge/verify_result.md`)을 덮어씀. |
| J-10 | 유지 | P2 | `robot_run.py`의 `StdinKeyListener.stop()`/`teleop.disconnect()` 정리 누락 및 `video.error` 무음 누락(`[의심]`; `StdinKeyListener` 잔존·이스케이프 오입력 위험은 `M3-01` P1으로 분리). |

---

## 4. 사양 재검토

1. **`cancel_control` 정지 및 독립 watchdog 사양(ADR-036·037)의 실기 동작 전제 미확정 (`claude_self_review.md` §1 F, §2.2, `G-04`)**
   - `claude_self_review.md` §2.2가 명시했듯, `cancel_control` 이후 팔 힘이 빠지지 않는다는 판단은 사용자 확인에 의존하고 SDK 헤더(`rby1-sdk/include/rby1-sdk/robot.h:324-329`) 설명은 한 줄뿐이다. 정지 직후 **그리퍼 파지 유지 여부(커넥터 낙하 가능성), 제어 관리자 상태, 독립 watchdog의 `cancel_control()` 호출이 메인 스트림 전송과 겹칠 때의 SDK 반환 동작**이 사양 수준에서 검증 조건으로 정의되지 않았다. `base_only` 진입 전 무부하·비접촉 상태에서 `cancel_control` + watchdog 동시 발화 시 팔·그리퍼·스트림 동작 확인을 필수 전제 조건으로 사양에 명시할 필요가 있다.
2. **옛 지시문 시연 통일(ADR-042·044)과 공식 변환기 무수정 원칙(ADR-042) 간 구조적 충돌 (`H-01`, `plan.md` §3)**
   - 사양은 12/15 옛 지시문 시연을 최종 지시문으로 통일해 학습에 활용하되 공식 변환기(`third_party/lerobot_conversion`)를 우선 사용하도록 정했다. 그러나 공식 변환기는 단일 `--source`와 `total_tasks == 1`만 허용해 옛 지시문 v3와 신규 최종 지시문 v3를 하나의 v2.1 학습셋으로 합칠 수 없다. 사양 차원에서 "복수 v3 소스 병합 변환" 또는 "v3 사전 병합 단계"를 공식 허용 경로로 확정해야 한다.
3. **실로봇 블라인드 A/B에서 실행 운영자와 판정자 역할 미분리 (`I-03`, `claude_self_review.md` §1 I)**
   - 현재 사양은 운영자가 실행 현장에서 `1`/`0`을 입력하면서 블라인드 A/B를 수행하는 구조이나, 실행 운영자는 체크포인트 로드 지연·오류 콘솔 출력·로컬 로그(`cycle_log.jsonl`)에 노출된다. 블라인드 유효성을 보장하려면 (1) `stage_ab` 실행 시 콘솔·지연·로그 권한을 완전 중립화하거나, (2) 실행 운영자와 녹화 영상 기반 독립 판정자를 사양 수준에서 분리해야 한다.

---

## 5. 커버리지 표

| 체크리스트 항목 | 확인함/못함 | 방법(정적 읽기, 첨부 범위) |
|---|---|---|
| Pass 2 (a) 통합 결정 이의 (G·H·I·J 관련 `plan.md` §0~§7 전체) | 확인함 | 정적 읽기 (`docs/merge/plan.md` 전체 + `pass1_digest_m3.md` 대조) |
| Pass 2 (b) Claude 자체 검토 "문제 없음" 누락 대조 (`claude_self_review.md` §1 G·H·I·J 및 연계 B·F) | 확인함 | 정적 읽기 (`docs/crossval/claude_self_review.md` 전체 + `pass1_digest_m3.md` 대조) |
| Pass 2 (c) 버려진 브랜치(X/Y) 구현 비교 | 부분 확인함 | 정적 읽기 (`plan.md` "버리는 구현"·§1~§6 및 `claude_self_review.md` §2 서술 범위 내; X/Y 원문 코드 미첨부) |
| Pass 1 지적 51건 전체 재평가 (`G-01`~`G-15`, `H-01`~`H-11`, `I-01`~`I-15`, `J-01`~`J-10`) | 확인함 | 정적 읽기 (`pass1_digest_m3.md` 51건 전수 대조) |
| 영역 간 교차 결함 점검 (G↔I, H↔J, I↔J) | 확인함 | 정적 읽기 (`H-11`+`J-10`→`M3-01`, `I-14`+`J-06`→`M3-03`, `J-01`+`I-11`+`I-03`→`M3-06` 등) |
| 통합본 소스 코드 직접 재확인 (`robot_run.py`, `key_listener.py`, `retention.py` 등) | 못함 | Pass 2 프롬프트에 코드 사본 미첨부 (`[의심]` 4건은 §7 재현 테스트로 제시) |

---

## 6. 확인하지 못한 것과 이유

1. **통합본 원문 소스 코드**: Pass 2에는 코드 사본이 첨부되지 않아, `StdinKeyListener`의 실제 ANSI 이스케이프 바이트 처리(`M3-01`), `robot_run.py`의 `ab --real` `--catalogue` 미지정 거부 여부(`M3-02`), `retention.py:best_evaluated()`의 최소 유효 평가 횟수 조건 유무(`M3-03`), `robot_run.py`의 `rl_digest`·`f8_reason` 기록 여부(`M3-04`)는 확정하지 못하고 `[의심]` 및 재현 테스트로 남겼다.
2. **버려진 브랜치(X 6632c14, Y a6cdec3) 원문 코드 및 분석 문서(`analysis_X.md`, `analysis_X_6632c14.md`, `analysis_Y.md`, `docs/merge/verify_result.md`)**: 첨부되지 않아 3(c) 분석은 `docs/merge/plan.md`와 `docs/crossval/claude_self_review.md`에 기술된 범위로 한정했다.
3. **Pass 1에서 미첨부였던 외부/공식 모듈**: `rby1-openpi`의 `train.py`/`compute_norm_stats.py`, `rby1-lerobot`의 `recording_rby1.py`, `rby1-sdk`의 실제 `cancel_control()`·`send_command()` 동작, `configs/safety.yaml` 실제 수치 등은 Pass 2에서도 첨부되지 않아 확인하지 못했다.
4. **영역 A~F Pass 1 보고서**: 이번 호출은 영역 G, H, I, J 묶음(`pass1_digest_m3.md`)만 첨부되어, A~F 영역의 세부 지적과 `plan.md`·`claude_self_review.md` 대조는 범위 밖이다.

---

## 7. 재현 테스트 코드

### M3-01: `robot_run.py`의 폐기 대상 `StdinKeyListener` 사용 및 ANSI 이스케이프 숫자 바이트 오입력

기대 결과:
- `test_robot_run_does_not_import_deprecated_stdin_key_listener`: `robot_run.py`가 `plan.md` §1 폐기 대상인 `StdinKeyListener`를 import/사용하고 있으면 `assertNotIn`이 실패한다.
- `test_stdin_key_listener_does_not_emit_digits_on_escape_sequences`: Delete(`\x1b[3~`)·F5(`\x1b[15~`)·PageUp(`\x1b[5~`) 입력 시 `StdinKeyListener`가 숫자 `"1"`, `"3"`, `"5"`를 콜백에 전달하면 `assertEqual(digits, [])`가 실패한다.

```python
import os
import select
import time
import unittest
from pathlib import Path
from unittest import mock

from rby1_resfit.data.key_listener import StdinKeyListener


class TestM301DeprecatedKeyListener(unittest.TestCase):
    def test_robot_run_does_not_import_deprecated_stdin_key_listener(self) -> None:
        src = Path("rby1_resfit/executor/robot_run.py").read_text(encoding="utf-8")
        self.assertNotIn("StdinKeyListener", src)

    def test_stdin_key_listener_does_not_emit_digits_on_escape_sequences(self) -> None:
        r_fd, w_fd = os.pipe()
        received: list[str] = []

        class _FakeStdin:
            def fileno(self) -> int:
                return r_fd

            def isatty(self) -> bool:
                return False

            def read(self, n: int = 1) -> str:
                data = os.read(r_fd, n)
                return data.decode("utf-8", errors="ignore")

        fake_stdin = _FakeStdin()
        try:
            with mock.patch("sys.stdin", fake_stdin):
                listener = StdinKeyListener(received.append)
                listener.start()
                try:
                    # F5 (\x1b[15~), Delete (\x1b[3~), PageUp (\x1b[5~)
                    os.write(w_fd, b"\x1b[15~\x1b[3~\x1b[5~")
                    deadline = time.monotonic() + 0.5
                    while time.monotonic() < deadline:
                        ready, _, _ = select.select([r_fd], [], [], 0.02)
                        if not ready and received:
                            break
                        time.sleep(0.02)
                finally:
                    if hasattr(listener, "stop"):
                        listener.stop()
        finally:
            os.close(r_fd)
            os.close(w_fd)

        digits = [ch for ch in received if ch in {"0", "1", "2", "3", "4", "5", "6", "7"}]
        self.assertEqual(
            digits,
            [],
            f"ANSI escape sequences leaked operator digit keys: {received!r}",
        )
```

### M3-02: 실로봇 `ab --real`에서 `--catalogue` 미지정 거부 여부

기대 결과:
- `test_real_ab_requires_catalogue_before_robot_connect`: `robot_run`에서 `ab --real`을 `--catalogue` 없이 호출했을 때 `robot.connect()` 이전에 `ValueError`/`SystemExit`로 거부되지 않고 진행하거나 다른 오류로 `connect()`에 도달하면 실패한다.

```python
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rby1_resfit.executor import robot_run


class TestM302RealAbRequiresCatalogue(unittest.TestCase):
    def test_real_ab_requires_catalogue_before_robot_connect(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run"
            run_dir.mkdir()
            plan_dir = Path(tmp) / "ab_plan"
            plan_dir.mkdir()
            ckpt = Path(tmp) / "ckpt.pt"
            ckpt.write_bytes(b"dummy")
            init_pt = Path(tmp) / "init.pt"
            init_pt.write_bytes(b"dummy")
            calib = Path(tmp) / "port_calib.json"
            calib.write_text("{}", encoding="utf-8")

            argv = [
                "ab",
                "--real",
                "--run", str(run_dir),
                "--init", str(init_pt),
                "--checkpoint", str(ckpt),
                "--calibration", str(calib),
                "--plan", str(plan_dir),
            ]
            # 실로봇 접속 함수가 절대 호출되지 않으면서 catalogue 필수 오류로 거부되어야 함
            with mock.patch.object(
                robot_run, "HoldRby1", side_effect=AssertionError("connected without catalogue")
            ):
                with self.assertRaises((SystemExit, ValueError)) as ctx:
                    robot_run.main(argv)
            msg = str(ctx.exception).lower()
            if isinstance(ctx.exception, ValueError):
                self.assertIn("catalogue", msg)
```

### M3-03: `stage_eval` 매 시행 발행과 `retention.best_evaluated()` 상호작용에 의한 최고 체크포인트 삭제

기대 결과:
- `test_single_trial_eval_does_not_beat_full_eval_checkpoint`: `valid=10, success=9`(90%) 체크포인트와 부분 평가된 `valid=1, success=1`(100%) 체크포인트가 공존할 때 `best_evaluated()`가 1회 평가본(step 20)을 최고로 선정해 `keep()`이 10회 평가본(step 10)을 보존 대상에서 탈락시키면 `assertIn(10, kept)` / `assertEqual(best, 10)`이 실패한다.

```python
import inspect
import json
import tempfile
import unittest
from pathlib import Path

from rby1_resfit.rl import retention


class TestM303PrematureEvalBestOverwrite(unittest.TestCase):
    def test_single_trial_eval_does_not_beat_full_eval_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            scores_path = Path(tmp) / "eval_scores.json"
            payload = {
                "10": {"valid": 10, "success": 9},
                "20": {"valid": 1, "success": 1},
            }
            scores_path.write_text(json.dumps(payload), encoding="utf-8")

            sig = inspect.signature(retention.best_evaluated)
            if len(sig.parameters) == 1:
                best = retention.best_evaluated(scores_path)
            else:
                best = retention.best_evaluated(scores_path, min_valid=10)

            self.assertEqual(
                best,
                10,
                f"1-trial partial eval (20) overwrote 10-trial eval (10): best={best!r}",
            )
            # 최신 3개가 30, 40, 50으로 밀린 상황에서 step 10이 best로 살아남아야 함
            kept = retention.keep([10, 20, 30, 40, 50], latest=3, every=25, best=best)
            self.assertIn(10, kept)
```

### M3-04: `plan.md` §4 N6 필수 필드(`rl_digest`, `f8_reason`)의 `robot_run.py` 누락 여부

기대 결과:
- `test_n6_fields_present_in_robot_run`: `robot_run.py`가 `rl_digest`(또는 `rl.yaml` 해시 바인딩)와 `f8_reason`을 단계 키 및 `cycle_log` 기록에 포함하지 않으면 `assertTrue`가 실패한다.

```python
import unittest
from pathlib import Path


class TestM304PlanN6LoggingFields(unittest.TestCase):
    def test_n6_fields_present_in_robot_run(self) -> None:
        src = Path("rby1_resfit/executor/robot_run.py").read_text(encoding="utf-8")
        self.assertTrue(
            "rl_digest" in src or "rl_config" in src,
            "plan.md §4 N6 required rl_digest is missing from robot_run.py",
        )
        self.assertIn(
            "f8_reason",
            src,
            "plan.md §4 N6 required f8_reason is missing from robot_run.py",
        )
```

