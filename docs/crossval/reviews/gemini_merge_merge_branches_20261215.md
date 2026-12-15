---
reviewer: gemini (gemini-4-neon-high, agy)
type: merge
tag: merge_branches
date: 20261215
inputs: [docs/merge/plan.md docs/merge/analysis_X_6632c14.md docs/merge/analysis_Y.md docs/crossval/claude_self_review.md]
---

# Pass 2 대조 검토 보고서 — 브랜치 선택 전체

## 1. 요약

- **심각도별 개수**: P0 **1건**, P1 **7건**, P2 **4건**, P3 **0건** (총 12건: `[정적 확인]` 5건, `[의심]` 7건)
- **실로봇 RL 진입 가능 여부**: **진입 불가** — Y 실행 경로 채택 과정에서 `dry`의 읽기 전용 보장(서보 활성화·그리퍼 호밍 차단)이 누락되었고(P0), `gradient clip` 오기, `Rby1Env`의 가짜 관측 시각(`Y B10`)·무조율 게이트 폴링(`Y B15`), 리셋 `over_insertion` 검사 누락, SSH 접속 타임아웃 및 `latest.json` `fsync` 누락 등 P1 7건이 통합 계획에서 빠져 있어 통합본 코드 대조·수정 전 실로봇 진입이 불가하다.

---

## 2. 지적 표

| ID | 심각도 | 영역 | 위치 | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| MB-01 | P0 | F | `docs/merge/plan.md:§0, §1(12·14행), §3(Q5), §5(Y B8)` | §2 보충(ADR-039)은 `dry`를 "실로봇 읽기 전용 + `--real` 필수"로 확정했으나, Y의 `robot_run` + `HoldRby1.connect()`를 채택하면서 `§5(Y B8)`에 `--real`/`allow_real` 플래그 검사만 추가하고 **서보 활성화·그리퍼 호밍 제거를 누락**함. `§4(N5)`도 `configure()`의 DB 쓰기만 막음. 읽기 전용 점검 중 서보가 켜지고 그리퍼가 호밍되어 파지 중인 커넥터가 낙하·충돌할 위험 | `docs/merge/analysis_Y.md:§4(B8), §7(#5)`("connect가 서보를 켜고 그리퍼를 호밍한다 → 커넥터가 떨어진다"); `docs/merge/analysis_X_6632c14.md:§8`(X `dry`는 `Live`를 만들지 않아 읽기 전용) | `[의심]` | `dry`는 X처럼 제어기·서보·호밍을 초기화하지 않는 순수 읽기 전용 SDK 경로를 쓰거나 `HoldRby1.connect(read_only=True)`로 분리하고 회귀 테스트를 추가 |
| MB-02 | P1 | C | `docs/merge/plan.md:§2(gradient clip 행), §1(11행)` | `plan.md:§2`가 X·Y 모두 `gradient clip = 1.0(critic, actor)`으로 공식과 같다고 **허위 기재**하여 수정 목록(`§5`)에서 빠짐. 실제로 Y `rl/learner.py:374-431`에는 clipping 호출이 없고(`없음`), `§1(11행)`이 Y 학습기를 채택해 공식 ResFiT 레시피(`rlpd.py:115-116`) 이탈이 그대로 잔존할 위험 | `docs/merge/analysis_Y.md:§5(gradient clipping 행)`("없음 \| `rl/learner.py:374-431`(clip 호출 없음) \| 공식 `1.0(rlpd.py:115-116)`"); `docs/crossval/claude_self_review.md:§1(C)` 미언급 | `[의심]` | `plan.md:§2` 정정 후 `rl/learner.py`의 critic·actor 업데이트에 `clip_grad_norm_(..., 1.0)` 적용(또는 `rl.yaml` 설정화) |
| MB-03 | P1 | F, G, E | `docs/merge/plan.md:§1(12행), §5` | Y의 `Rby1Env`를 채택하면서 `analysis_Y.md`가 보고한 두 결함이 `§5`에서 통째로 누락됨: (1) `Y B10`: 관측 시각을 `호출 시각 - 1/30 s`(`CAMERA_AGE=0.033`)로 가정해 실제 카메라 지연을 은폐하고, `max_age=0.05` 기준 여유가 17 ms뿐이라 정상 스텝도 `SystemFault(x)` 유발. (2) `Y B15`: 시작 게이트 `n_on=3`을 pace 없이 연속 읽어 `Rby1Env`의 새 상태 요구(`no fresh robot state`)와 충돌 → `x` | `docs/merge/analysis_Y.md:§4(B10, B15), §7(#7)`("정상 스텝에서도 SystemFault(x)가 잦아 base_only 통과가 어려움") | `[의심]` | `Rby1Env.observe()`는 실제 카메라/SDK 수신 시각을 사용하고, 시작 게이트 `n_on` 판정은 30 Hz 주기로 pace를 맞추거나 새 상태 도착을 대기하도록 수정 |
| MB-04 | P1 | F | `docs/merge/plan.md:§2(리셋 이동 행), §5(Y B7)` | (1) `§5(Y B7)`의 리셋 검사 목록에 **작업공간 및 `over_insertion` 검사가 누락**됨. `§2`는 직교 후퇴 거리(`reset.retreat_m`)를 두면서 `§5`는 "관절공간 선형 보간만" 보낸다고 명시해, 포트 근접 자세에서 관절 직선 보간 시 직교 궤적이 휘어 보드 접촉·과삽입을 일으킬 위험. (2) `§5`는 텔레옵 포함 리셋 스텝 변화량을 `≤ max_joint_speed/30`으로 정했으나 `claude_self_review.md:§1(F)`는 텔레옵에 일반 실행용 `limits.step`을 사용했다고 밝혀 계획과 불일치 | `docs/merge/analysis_Y.md:§4(B7)`("작업공간·step·over_insertion 미검사"); `docs/crossval/claude_self_review.md:§1(F)`("텔레옵 스텝 한계(`limits.step`)는 Claude가 정한 값") | `[정적 확인]` | `check_reset`에 `over_insertion` 및 작업공간 검사를 추가하고, 텔레옵 스텝 한계를 `reset.max_joint_speed_rad_s / 30`으로 통일하며 직교 `retreat_m`의 관절 변환 경로 안전성을 검증 |
| MB-05 | P1 | F, G | `docs/merge/plan.md:§1(12·18행), §2(교환 대기), §5(X N4, Y B1)` | (1) `exchange.receive`의 120 s timeout을 제거해 무기한 대기·`q` 종료로 바꿨으나 `Y B1`의 **SSH 접속 timeout(`ConnectTimeout`) 미지정** 수정이 빠져 SSH hang 시 `q`가 먹히지 않을 수 있음. (2) X `learner_service.py`를 채택하면서 `X N8`(`latest.json`·체크포인트 rename 전 `fsync` 누락 → 크래시 시 JSON 손상으로 실행기 종료)을 `§5`에서 누락. (3) `§1(12행)`은 watchdog을 "시도마다" 켠다고 하여 무기한 대기·리셋 중 감시 공백 또는 heartbeat 만료 여부가 미정 | `docs/merge/analysis_Y.md:§4(B1)`("ssh 접속 timeout 미지정"); `docs/merge/analysis_X_6632c14.md:§3(N4, N8)`; `docs/crossval/claude_self_review.md:§1(F)` | `[의심]` | rsync ssh 옵션에 `-o ConnectTimeout=5 -o BatchMode=yes`를 추가하고 재시도마다 `q`를 확인. `learner_service.py` 쓰기에 `fsync`를 추가하고 `exchange.py`가 `JSONDecodeError`를 재시도하게 수정. 대기·리셋 중 watchdog 수명주기 명시 |
| MB-06 | P1 | F, J | `docs/merge/plan.md:§1(13행, "버리는 구현" 표), §7(8단계)` | `plan.md:§1("버리는 구현")`은 `data/key_listener.py`를 삭제 대상("공식 LeRobot 리스너로 대체")으로 올렸으나, `§1(13행)`에서 채택한 Y의 `executor/operator.py`가 바로 `data/key_listener.py`에 의존함. `§1(13행)`·`§7(8단계)` 어디에도 `operator.py`의 입력 백엔드 교체 계획이 없어, 삭제 시 import 파손 또는 `TerminalKeyListener`의 20 ms Esc 대기·EOF watchdog 비활성화(`test_closed_terminal_is_quit`) 유실 위험 | `docs/merge/analysis_Y.md:§2(13행)`(`executor/operator.py`, `data/key_listener.py`, "키 터미널이 죽으면 watchdog 비활성"); `docs/merge/analysis_X_6632c14.md:§3(N2)`(20 ms 대기) | `[의심]` | 실행기 비상 정지(`s`) 경로는 20 ms 대기 없는 즉시 입력과 터미널 EOF 감지를 유지해야 함. `operator.py`의 실제 입력 구현과 `plan.md` 삭제 목록을 일치시킴 |
| MB-07 | P1 | H, A | `docs/merge/plan.md:개정1(#4), §1(2·3행), §3(추가)` | (1) `plan.md:§1(3행)`은 "`third_party`를 고치지 않는다"고 했으나, `analysis_X_6632c14.md:§6`은 v3의 `meta/tasks.parquet`·`meta/episodes` 열에 옛 지시문이 남아 함께 바꿔야 한다고 지적했고, 실제로 `claude_self_review.md:§1(H)`는 "`third_party/lerobot_conversion`이 우리 QA를 import한다"고 밝혀 `third_party` 무수정 주장과 모순. (2) `plan.md:§1(2행)`은 `legacy_task_prompts`를 전부 통일한다고 적었으나 §2 보충(ADR-044)은 운영자 순서 기록이 없으면 제외하도록 바뀌었고, `claude_self_review.md:§2(#4)`는 이를 "Claude의 선택"이라 기재해 결정 주체 기록도 충돌 | `docs/merge/analysis_X_6632c14.md:§6(task 문자열 행)`; `docs/crossval/claude_self_review.md:§1(H), §2(#4)`; §2 보충(ADR-044) | `[정적 확인]` | `third_party/lerobot_conversion` 변경을 `patches/`에 기록하거나 래퍼로 분리하고, `plan.md`를 ADR-044에 맞게 갱신해 v2.1 출력의 task 문자열 일치를 검증 |
| MB-08 | P1 | F, I | `docs/merge/plan.md:§1(14·15·16행), §5(Y V4, X N1)` | X의 `stages.py` 사슬을 채택하면서 Y `StageLog`가 강제하던 **`system_faults == 0` 조건 유지 여부**가 `§5`에서 누락됨. X `stages.py`는 유효 기록 수만 검사해 중간에 무효(`x`, 관측 지연·추론 timeout)가 다수 발생해도 통과할 수 있고, `full-task base_only`는 `dry`만 요구하는 예외가 있었음. residual 포함 `full` 단계가 `zero` 통과를 필수로 요구하는지도 `§5`에 미명시 | `docs/merge/analysis_X_6632c14.md:§5(단계 강제 비교)`(Y: `valid ≥ attempts, f8 == 0, system_faults == 0`; X: `system_faults` 검사 없음, `full-task base_only` 예외); §2 보충 사슬 | `[의심]` | `base_only`/`zero` 통과 기준에 `system_faults == 0`을 명시적으로 복원하고, residual 활성 `full`은 `mock → dry → base_only → zero` 전체 통과를 강제 |
| MB-09 | P2 | F, I | `docs/merge/plan.md:§4(N6), §5` | `safety/checks.py:65-102`에서 추종 오차가 토크·전류·작업공간보다 먼저 검사되는 문제(`Y B11`, `X B10`)를 `§5`에서 누락함. `§4(N6)`으로 `f8_reason`을 기록하게 된 이상, 보드 충돌·과부하 시 추종 오차와 토크 초과가 동시에 나면 물리적 과부하 원인이 추종 오차로 오분류됨 | `docs/merge/analysis_Y.md:§4(B11)`; `docs/merge/analysis_X_6632c14.md:§2(B10)` | `[의심]` | `safety/checks.py`에서 토크·전류 및 작업공간/`over_insertion` 검사를 추종 오차 검사보다 앞에 배치 |
| MB-10 | P2 | D, E | `docs/merge/plan.md:§1(9행), §5` | 시연 `a_base` 사전계산이 사람 키(`align_start_frame`)에서 chunk를 시작하고 온라인은 자동 게이트에서 시작하는 위상 불일치(`X B7`)가 `§5`에서 누락됨. `plan.md:§1(9행)`은 "자동 경계를 다시 계산한다"고 적고 `claude_self_review.md:§1(D)`는 "온라인과 같은 chunk 위상"이라 했으나, `analysis_X_6632c14.md:§2(B7), §3(N5)`에 따르면 자동 경계는 15프레임 오차 검사용일 뿐 시작 위상이 다를 수 있음 | `docs/merge/analysis_X_6632c14.md:§2(B7), §3(N5)`; `docs/merge/analysis_Y.md:§2(9행)`(`test_demo_starts_at_key_and_stops_in_episode`); `docs/crossval/claude_self_review.md:§1(D)` | `[정적 확인]` | `precompute_base_actions.py`의 chunk 시작 기준을 자동 게이트 경계로 맞출지 키 기준을 유지할지 확정하고 문서·테스트·코드를 일치시킴 |
| MB-11 | P2 | H, J | `docs/merge/plan.md:§1(1행), §5(X N2)` | X 6632c14 녹화 래퍼를 채택하면서 (1) `u`(정렬 표시 취소)·`f`(실패 표시)·녹화 중 `n`(메모)을 근거 없이 제거해 `note=""` 고정으로 15프레임 불일치 시연의 사전계산 실패 부담(`X N5`)을 유발하고, (2) `n` 키 의미 역전(메모→종료)에 따른 운영자 오입력 위험(`X N3`)을 `§5`에서 누락했으며, (3) `X N2`(SSH 지연 시 화살표 분리)에 대해 Esc 단독 무시만 적용해 지연 시 화살표 무반응 및 잔여 바이트(`[`, `A/B/C/D`) 처리 문제가 남음 | `docs/merge/analysis_X_6632c14.md:§0, §3(N2, N3, N5), §6`("문자 키 n/r/q를 쓰게 해야 한다") | `[정적 확인]` | `u`(취소)와 메모 키(예: `m`)를 복원하고, 런북에서 화살표 대신 문자 키(`n/r/q`)를 기본으로 안내하며 분리된 escape 시퀀스 잔여 바이트 무시 테스트를 추가 |
| MB-12 | P2 | J, F | `docs/merge/plan.md:머리말, §0, §1(12·14·15행), §6, §8` | (1) **작성자 편향 통제 미흡**: Y 작성자가 통합을 맡으며 근거가 약한 행에 `"약함"`을 표기하겠다고 했으나 `§1`에 0건이며, Y 분석 에이전트가 `git log`를 실행해 블라인드가 훼손됨(`§8`). (2) Y `robot_run` 뼈대를 유지하느라 X의 `full`·`zero`·`stages`·`catalogue`·영상·`ab` 바인딩을 대거 재구현(비용 M×6, L×1)했고 X 회귀 테스트 일부가 원형대로 이식되지 못함. Y `MockHoldRby1`이 `_send_command`를 덮어써 mock 통합 테스트가 실제 SDK 명령 빌더를 검증하지 못하는 약점도 승계됨. (3) `Y B13`(`residual_on`/`step`·Alg1 docstring), `Y B14`(상수 하드코딩·`rl.yaml` 중복), `Y B18`(날짜 형식 미검증)이 `§5`에서 누락됨 | `docs/merge/analysis_Y.md:머리말, §4(B13, B14, B18), §6`; `docs/crossval/claude_self_review.md:§2(#1)` | `[정적 확인]` | `MockHoldRby1`이 실제 명령 빌더를 통과하도록 mock 경계를 낮추고, 누락된 `B13·B14·B18`의 수정 또는 명시적 유보 사유를 기록 |

---

## 3. Pass 2 결과

### (a) 통합 결정 이의

1. **실행 CLI 및 실장비 어댑터 (`plan.md:§0, §1 12·14행`) — Y `robot_run` + `HoldRby1`/`Rby1Env` 채택**
   - **이의 근거**: `plan.md:§0`은 플러그인 명령 동역학(ADR-008)과 리셋 `t` 흐름(Q4)을 들어 Y 뼈대를 택했다. 그러나 Y의 정지(`hold_here`/`keep_holding`)와 리셋(`retreat`/`move_to_ready_pose`) 구현은 ADR-036·038로 **전부 폐기**되었고, 반대로 X에 이미 구현·테스트된 `full` 작업(`V2`), `stages` 사슬, `zero` 전송 전 비트 동일 검사, 시작 자세 목록, 시도별 영상, `ab` 배정 바인딩을 Y 869줄 CLI 위에 다시 구현해야 했다(비용 M×6, L×1). 그 과정에서 Y `Rby1Env`/`HoldRby1`의 결함(`dry` 서보·호밍 문제 `MB-01`, `Y B10` 가짜 관측 시각·`Y B15` 무조율 게이트 폴링 `MB-03`, `MockHoldRby1`의 명령 빌더 우회 `MB-12`)이 수정 목록에서 누락되었고 X 회귀 테스트 일부도 원형대로 옮기지 못했다(`claude_self_review.md:§2(#1)`). Y 작성자의 편향 방지 장치("약함" 표기)가 단 한 행에도 적용되지 않았으며, 최소한 `dry`는 Y `HoldRby1.connect()`가 아닌 X 방식의 읽기 전용 경로를 택했어야 한다.
2. **녹화 래퍼 및 키 리스너 (`plan.md:§1 1행, "버리는 구현" 표`) — X 6632c14 채택 + `data/key_listener.py` 삭제**
   - **이의 근거**: "공식 도구 우선(원칙 9)"을 이유로 X 6632c14를 택했으나, 정작 `TerminalKeyListener`의 20 ms Esc 버그(`X N2`)를 피하려고 Esc 무시를 덧붙여 공식 동작을 어차피 수정했고, 동시에 운영에 유용한 `u`(정렬 표시 취소)·`f`·`note`를 이유 없이 제거(`X N3`, `X N5`)했다. 더 심각하게, `data/key_listener.py`를 삭제 목록에 올리면서 이에 의존하는 Y의 `executor/operator.py`(`§1 13행`)를 어떻게 대체할지 누락했다(`MB-06`).
3. **체크포인트 교환 대기 정책 (`plan.md:§1 18행, §2, §5 X N4`) — 타임아웃 단순 제거**
   - **이의 근거**: X의 120 s `TimeoutError` 종료를 없앤 방향은 타당하나, Y의 결함이었던 SSH `ConnectTimeout` 부재(`Y B1`)를 해결하지 않고 무기한 대기로 바꾸어 네트워크 hang 시 운영자 `q`가 먹히지 않을 위험을 남겼고, X `learner_service.py`의 `fsync` 누락(`X N8`)도 고치지 않았다(`MB-05`).
4. **ResFiT 학습기 (`plan.md:§1 11행, §2`) — Y 채택 및 수치 대조 오류**
   - **이의 근거**: `plan.md:§2`가 `gradient clip = 1.0`이라고 `analysis_Y.md:§5`(`없음`)와 정반대로 기재해 공식 레시피(`rlpd.py:115-116`) 위반을 은폐했다(`MB-02`).
5. **v3→v2.1 변환 및 지시문 통일 (`plan.md:§1 2·3행`)**
   - **이의 근거**: `plan.md:§1(3행)`은 "`third_party`를 고치지 않는다"고 했으나 실제로는 `third_party/lerobot_conversion`이 QA를 import하는 구조로 변했고(`claude_self_review.md:§1(H)`), ADR-044(순서 기록 없는 옛 지시문 시연 제외)가 `plan.md`에 반영되지 않았다(`MB-07`).

### (b) 자체 검토 누락

해당 없음(다른 Pass 2 호출에서 본다).

### (c) 버려진 구현이 더 나은 부분

| 버려진 구현 (출처) | 사라진 동작 | 그로 인한 위험 |
|---|---|---|
| **X `dry`의 `Live` 미생성 읽기 전용 경로** (`analysis_X_6632c14.md:§8`) | `dry` 단계에서 제어기·서보·그리퍼 호밍을 초기화하지 않고 순수 관측만 수행 | Y `HoldRby1.connect()`를 공유하면 `dry` 실행 시 서보가 켜지고 그리퍼가 호밍되어 ADR-039(읽기 전용) 위반 및 파지 커넥터 낙하 위험 (`MB-01`) |
| **Y `StageLog`의 `system_faults == 0` 통과 조건** (`analysis_X_6632c14.md:§5`) | `base_only`/`zero` 통과 시 무효 시도(`SystemFault`) 0건을 강제 | X `stages.py`만 이식하면 관측 지연·추론 timeout이 빈발해도 유효 횟수만 채워 `train`에 진입할 위험 (`MB-08`) |
| **Y / X-051의 녹화 키 `u`(정렬 취소), `f`(실패 표시), `n`(녹화 중 메모)** (`analysis_X_6632c14.md:§3 N3, N5, §6`) | 오입력된 정렬 표시 취소, 종료 없는 실패 표시, 녹화 시점 메모 기록 | 실수로 누른 `a`를 되돌릴 수 없고, `n` 키 의미 역전으로 시연 조기 종료 위험, `note=""` 고정으로 15프레임 초과 경계 불일치 시연이 사전계산에서 실패 (`MB-11`) |
| **Y `data/key_listener.py`의 즉시 입력 및 터미널 EOF 감지** (`analysis_Y.md:§2 13행`) | 20 ms Esc 대기 없는 단일 키 판독과 터미널 종료 시 watchdog 비활성화 | `executor/operator.py`가 `TerminalKeyListener`로 대체되거나 의존성이 깨지면 소프트웨어 정지(`s`) 지연 또는 터미널 단절 시 정지 누락 위험 (`MB-06`) |
| **X `executor/loop.py` + `robot/live.py`의 통합 회귀 테스트 구조** (`claude_self_review.md:§2 #1`, `analysis_Y.md:§6`) | X의 `full`/평가/회귀 테스트를 그대로 실행할 수 있는 진입점과 실제 명령 경로 검증 | Y `robot_run`에 재구현하면서 X 테스트 일부를 새 테스트로 대체했고, Y `MockHoldRby1`이 `_send_command`를 우회해 mock 통합 테스트가 SDK 명령 빌더를 타지 않음 (`MB-12`) |

---

## 4. 사양 재검토

1. **시도 간 장시간 대기 및 리셋 중 독립 watchdog 수명주기 (ADR-036, ADR-037, ADR-038)**
   - §2 보충은 정지를 `cancel_control`(ADR-036), watchdog을 독립 프로세스(ADR-037), 리셋 `t`를 안전 검사 동반 저속 관절 이동(ADR-038)으로 확정했다. 그러나 `plan.md:§1(12행)`은 watchdog을 "시도마다" 켠다고 적었고 `§5(X N4)`는 learner 대기를 무기한으로 바꿨다.
   - **안전 쟁점**: (a) 리셋(`t` → 후퇴 → ready → 텔레옵) 중 watchdog이 꺼져 있으면 독립 프로세스 토크·전류 감시가 비게 되며, 반대로 무기한 learner 대기 중 켜져 있으면 heartbeat 처리 방식이 정의되어야 한다. (b) `cancel_control` 뒤 장시간(수 분, `learning_starts` critic warmup 구간) 유지 시 팔 처짐 여부·그리퍼 파지 유지·다음 스트림 재개 동작이 SDK 문서에도 1줄뿐이고 실기 미확인이다(`claude_self_review.md:§1(F), §2(#2)`). 실로봇 `train` 전 안전한 공중 자세에서 `cancel_control` 장시간 유지 및 watchdog의 리셋 구간 포함 여부를 명시적으로 확정해야 한다.

---

## 5. 커버리지 표

| 체크리스트 항목 | 확인함/못함 | 방법(정적 읽기, 첨부 범위) |
|---|---|---|
| 컴포넌트 1~19 브랜치 채택 근거·우선순위(사양>테스트>공식>품질) 대조 | 확인함 | `plan.md`, `analysis_X_6632c14.md`, `analysis_Y.md`, `claude_self_review.md` 정적 대조 |
| 작성자 편향(Y 채택 행 근거·"약함" 표기·블라인드 훼손) 검토 | 확인함 | `plan.md:머리말, §0, §1, §8`, `analysis_Y.md:머리말`, `claude_self_review.md:§2` 정적 읽기 |
| `plan.md:§2` 구현 수치 vs `analysis_Y.md:§5` 공식 코드 대조 | 확인함 | `plan.md:§2` ↔ `analysis_Y.md:§5` 항목별 대조 (`gradient clip` 모순 발견) |
| `analysis_X_6632c14.md` 및 `analysis_Y.md` 결함의 `plan.md:§5` 반영 여부 전수 점검 | 확인함 | X(`S1~S8, B1~B17, N1~N8`)·Y(`V1~V4, B1~B18`) 전 항목 ↔ `plan.md:§5` 매핑 |
| 버려진 구현 목록(`plan.md:§1`)과 이로 인한 기능·안전 손실 점검 | 확인함 | `plan.md:§1("버리는 구현")` ↔ 양쪽 분석 보고서 대조 |
| `plan.md` vs §2 사용자 확정 사양(ADR-035~045) 및 `claude_self_review.md` 일관성 점검 | 확인함 | §2, `plan.md:§3`, `claude_self_review.md:§1~§2` 대조 |
| X 초기 분석(`analysis_X.md`) 및 `baseline.md` 원문 대조 | 못함 | 미첨부 |
| 통합본(`integration/final`) 및 X/Y 실제 소스 코드 직접 확인 | 못함 | 미첨부 (의심 항목은 §7에 `unittest` 재현 코드 제시) |

---

## 6. 확인하지 못한 것과 이유

- **`docs/merge/analysis_X.md`(051fbb1) 및 `docs/merge/baseline.md`**: 본 호출에 첨부되지 않아 X 초기 결함(B2, B5, B7, B8, B9 등)의 원문 근거와 `a24e451` 공통 기준선 세부 내역을 직접 확인하지 못했다(`analysis_X_6632c14.md` 요약 표만 참조).
- **`docs/12_decisions.md`(ADR-008, ADR-027~045) 및 `docs/merge/verify_result.md`**: 미첨부. ADR-008의 명령 동역학 근거, ADR-044의 정확한 문구, 149개 테스트와 e2e 1~10 실제 검증 범위는 `plan.md`와 `claude_self_review.md` 서술에 의존했다.
- **통합본(`integration/final`)과 X·Y의 실제 Python 소스 코드 및 공식 레포(`rby1-openpi`, `rby1-lerobot`, `rby1-sdk`, `third_party/`)**: 본 Pass 2 호출은 통합 문서만 첨부되어, `plan.md`에서 누락·모순된 결함들(`MB-01, 02, 03, 05, 06, 08, 09`)이 실제 통합 코드에서 수정되었는지 잔존하는지 직접 확인하지 못했다(§7 재현 테스트로 검증 필요).
- **X `Live.observe()`의 실제 카메라 타임스탬프 처리 여부 및 `rby1-lerobot` 플러그인의 `latency_timer` 설정 여부**: 첨부 문서에 명시되지 않아 확인하지 못했다.

---

## 7. 재현 테스트 코드

아래 테스트는 `integration/final`에서 `plan.md`의 누락·모순이 실제 코드에 잔존하는지 검증한다(`tests/crossval_gemini/test_pass2_merge_choices.py`로 저장해 실행).

### MB-01 (`dry` 경로의 서보 활성화·그리퍼 호밍 차단 여부)

```python
import ast
import inspect
import unittest


class TestMB01DryReadOnly(unittest.TestCase):
    def test_dry_stage_does_not_enable_servos_or_home_grippers(self):
        from rby1_resfit.executor import robot_run

        dry_fn = getattr(robot_run, "stage_dry", None) or getattr(robot_run, "dry", None)
        self.assertIsNotNone(dry_fn, "robot_run에 dry 진입 함수를 찾을 수 없음")

        src = inspect.getsource(robot_run)
        dry_src = inspect.getsource(dry_fn)
        # build()가 dry에서도 HoldRby1.connect()를 호출하는지 확인
        build_fn = getattr(robot_run, "build", None)
        build_src = inspect.getsource(build_fn) if build_fn is not None else src

        # dry 전용 읽기 전용 연결 분기(read_only / dry_connect / power_off / no homing)가 있는지 정적 검사
        has_readonly_branch = any(
            kw in (dry_src + "\n" + build_src)
            for kw in ("read_only", "readonly", "connect_readonly", "skip_homing", "no_control")
        )
        # 또는 dry가 build()/HoldRby1.connect()를 전혀 타지 않고 SDK read-only만 여는지 확인
        calls_hold_connect = "connect(" in build_src and "build(" in dry_src
        self.assertFalse(
            calls_hold_connect and not has_readonly_branch,
            "dry가 읽기 전용 분기 없이 HoldRby1/Rby1.connect()(서보 켜짐·그리퍼 호밍)를 호출함",
        )
```

- **기대 결과**: `assertFalse`가 실패하면 `dry`가 읽기 전용 분기 없이 일반 `connect()`(서보 켜짐·그리퍼 호밍)를 호출하는 결함(P0)이 통합본에 그대로 남아 있음을 의미한다.

---

### MB-02 (`rl/learner.py`의 gradient clipping 존재 여부)

```python
import inspect
import unittest


class TestMB02GradientClipping(unittest.TestCase):
    def test_learner_clips_actor_and_critic_gradients(self):
        from rby1_resfit.rl import learner

        src = inspect.getsource(learner)
        self.assertIn(
            "clip_grad_norm_",
            src,
            "rby1_resfit/rl/learner.py에 gradient clipping(clip_grad_norm_)이 없음 (plan.md §2 오기)",
        )
        # critic과 actor 양쪽 업데이트에 최소 2회 적용되는지 확인
        self.assertGreaterEqual(
            src.count("clip_grad_norm_"),
            2,
            "critic과 actor 모두에 gradient clipping(공식 1.0)이 적용되지 않음",
        )
```

- **기대 결과**: `assertIn` 또는 `assertGreaterEqual`이 실패하면 `plan.md:§2`의 `gradient clip = 1.0` 기재가 허위이며 공식 ResFiT 레시피(`rlpd.py:115-116`)가 누락된 결함이다.

---

### MB-03 (`Rby1Env`의 가짜 관측 시각 `CAMERA_AGE` 및 `episode_runner` 시작 게이트 무조율 폴링)

```python
import ast
import inspect
import unittest


class TestMB03EnvTimestampAndGatePacing(unittest.TestCase):
    def test_rby1_env_does_not_fabricate_camera_age_constant(self):
        from rby1_resfit.executor import rby1_env

        self.assertFalse(
            hasattr(rby1_env, "CAMERA_AGE"),
            "Rby1Env가 실제 카메라 수신 시각 대신 고정 상수 CAMERA_AGE(1/30 s)를 사용함 (Y B10)",
        )

    def test_start_gate_loop_paces_or_waits_for_fresh_state(self):
        from rby1_resfit.executor import episode_runner

        src = inspect.getsource(episode_runner.collect)
        tree = ast.parse(src)
        # collect 내 시작 게이트 대기 루프(while) 중 sleep/pace/wait 호출이 있는지 확인
        has_paced_wait = any(
            kw in src for kw in ("sleep", "pace", "wait_fresh", "next_tick", "period")
        )
        self.assertTrue(
            has_paced_wait,
            "episode_runner.collect 시작 게이트 n_on 폴링에 30 Hz pace/대기가 없음 (Y B15)",
        )
```

- **기대 결과**: 첫 번째 assert 실패 시 `Y B10`(가짜 관측 시각)이, 두 번째 assert 실패 시 `Y B15`(무조율 게이트 폴링 → `no fresh robot state`)가 통합본에 잔존하는 결함이다.

---

### MB-05 (`exchange.py` SSH `ConnectTimeout` 및 `learner_service.py` `fsync` 유무)

```python
import inspect
import unittest


class TestMB05ExchangeTimeoutAndFsync(unittest.TestCase):
    def test_exchange_sets_ssh_connect_timeout(self):
        from rby1_resfit.executor import exchange

        src = inspect.getsource(exchange)
        self.assertIn(
            "ConnectTimeout",
            src,
            "executor/exchange.py rsync ssh 옵션에 ConnectTimeout이 없어 SSH hang 시 무기한 블록됨 (Y B1 / X N4)",
        )

    def test_learner_service_fsyncs_before_atomic_replace(self):
        from rby1_resfit.rl import learner_service

        src = inspect.getsource(learner_service)
        self.assertIn(
            "fsync",
            src,
            "rl/learner_service.py가 latest.json/체크포인트 rename 전 os.fsync를 호출하지 않음 (X N8)",
        )
```

- **기대 결과**: 첫 번째 assert 실패 시 SSH 접속 hang 동안 운영자 `q`가 먹히지 않는 결함이, 두 번째 assert 실패 시 전원/크래시로 `latest.json`이 손상되어 실행기가 종료되는 결함(`X N8`)이 잔존한다.

---

### MB-06 (`operator.py` 키 리스너 의존성 및 EOF 안전 정지)

```python
import importlib
import inspect
import unittest


class TestMB06OperatorKeyListener(unittest.TestCase):
    def test_operator_imports_cleanly_and_handles_closed_terminal(self):
        op_mod = importlib.import_module("rby1_resfit.executor.operator")
        src = inspect.getsource(op_mod)

        # 삭제 계획인 data.key_listener를 여전히 import하는지 확인
        uses_old_listener = "key_listener" in src
        # 공식 TerminalKeyListener(20ms Esc 대기)를 실행기 비상 정지 경로에 직접 썼는지 확인
        uses_lerobot_esc_listener = "TerminalKeyListener" in src

        self.assertFalse(
            uses_lerobot_esc_listener,
            "실행기 operator.py가 20 ms Esc 파싱 대기가 있는 TerminalKeyListener를 직접 사용함",
        )
        if uses_old_listener:
            # data/key_listener.py가 실제로 존재하고 import 가능한지 확인
            kl = importlib.import_module("rby1_resfit.data.key_listener")
            self.assertIsNotNone(kl)
            self.fail(
                "operator.py가 여전히 data/key_listener.py에 의존함 (plan.md §1 삭제 계획과 불일치)"
            )
```

- **기대 결과**: `ImportError`가 나면 삭제 계획 이행으로 `operator.py`가 파손된 것이고, `assertFalse` 실패 시 비상 정지 경로에 20 ms 대기가 유입된 것이며, `self.fail` 도달 시 `plan.md`의 삭제 계획과 실제 코드가 모순됨을 확인한다.

---

### MB-08 (단계 강제 `system_faults == 0` 조건 및 `full`의 `zero` 전제 조건)

```python
import inspect
import unittest


class TestMB08StageChainAndSystemFaults(unittest.TestCase):
    def test_stage_pass_requires_zero_system_faults_and_full_requires_zero(self):
        from rby1_resfit.executor import stages

        src = inspect.getsource(stages)
        self.assertTrue(
            any(k in src for k in ("system_faults", "invalidated", "invalid_count")),
            "executor/stages.py 통과 판정에 system_faults == 0 검사가 누락됨 (Y 기준 유실)",
        )
        # full 단계(residual 활성)가 zero 통과를 전제로 요구하는지 확인
        self.assertIn("full", src, "stages.py에 full 단계 정의가 없음")
        self.assertIn("zero", src, "stages.py에 zero 단계 정의가 없음")
```

- **기대 결과**: 첫 번째 assert 실패 시 `base_only`/`zero`에서 무효(`SystemFault`)가 다수 발생해도 다음 단계가 열리는 결함이며, 뒤 assert 실패 시 `full` 단계가 `zero` 사슬에 묶이지 않았음을 의미한다.

---

### MB-09 (`safety/checks.py` 검사 순서: 토크·전류·작업공간이 추종 오차보다 앞서는지)

```python
import inspect
import unittest


class TestMB09SafetyCheckOrder(unittest.TestCase):
    def test_torque_and_workspace_checked_before_tracking_error(self):
        from rby1_resfit.safety import checks

        src = inspect.getsource(checks.check)
        idx_track = min(
            (src.find(k) for k in ("tracking", "follow", "err_q") if src.find(k) != -1),
            default=-1,
        )
        idx_torque = min(
            (src.find(k) for k in ("torque", "current") if src.find(k) != -1),
            default=-1,
        )
        idx_ws = min(
            (src.find(k) for k in ("workspace", "over_insertion", "margin") if src.find(k) != -1),
            default=-1,
        )
        self.assertNotEqual(idx_track, -1, "checks.check에서 추종 오차 검사를 찾을 수 없음")
        self.assertNotEqual(idx_torque, -1, "checks.check에서 토크/전류 검사를 찾을 수 없음")
        self.assertLess(
            idx_torque,
            idx_track,
            "추종 오차 검사가 토크/전류 검사보다 앞에 있어 충돌 시 f8_reason이 오분류됨 (Y B11)",
        )
        if idx_ws != -1:
            self.assertLess(
                idx_ws,
                idx_track,
                "추종 오차 검사가 작업공간/과삽입 검사보다 앞에 있음 (Y B11)",
            )
```

- **기대 결과**: `assertLess`가 실패하면 충돌·과부하와 추종 오차가 동시에 발생할 때 `f8_reason`이 토크/작업공간 대신 추종 오차로 기록되는 결함(`Y B11`)이 잔존한다.

