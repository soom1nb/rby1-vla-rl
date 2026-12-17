# 08 안전

> 목적: 실로봇 실행의 한계값, 정지 절차, 3중 힘 보호와 임계 산출법, 보드·커넥터 손상 방지책, 실행 전 체크리스트를 정한다.
> 안전 파라미터(action_scale, clip, 힘·속도 한계, 작업공간 박스)는 사용자 승인 후에만 바꾸고, 바꾸면 §7 변경 기록에 남긴다.

- [현재 통합 범위](13_integration.md)를 먼저 확인한다. 실장비 실행기(`executor/robot_run.py`)는 작성했지만 로봇에서 한 번도 돌려 보지 않았다. mock 모드로만 검증했다. 정지 동작은 §3 시험 전까지 설계다. 검사기는 한계 초과 시 명령을 거부한다(clip하지 않는다).
- 마지막 수정: 2026-12-14

## 0. 실행 모드

| 모드 | 로봇 연결 | 명령 전송 | 용도 | 실행 주체 |
|---|---|---|---|---|
| `mock` | 없음. 녹화 데이터셋 재생 또는 합성 관측, 로봇·리더암·π0.5·learner 대역 | 안 함(대역에만 보냄) | 파이프라인, 지연, 로깅, 녹화 래퍼 검증(ADR-010). 실행기 사슬의 첫 단계(ADR-039) | Claude 직접 실행 가능(ADR-024) |
| `dry` | 연결(`--real` 필수), 관측만 읽음 | 안 함(계산하고 로그만 남김) | 실관측으로 안전 검사 검증 | **사용자**(ADR-024) |
| `base_only` | 연결 | a_base만 | π0.5 단독 평가 | **사용자** |
| `real` | 연결 | a_base + residual | RL, A/B | **사용자** |

- 로봇에 접속하는 모든 단계(dry 포함)에는 **CLI `--real` 플래그와 `configs/robot.yaml`의 `executor.allow_real: true`가 모두** 필요하다. 기본값은 `false`다. dry도 접속하면 서보가 켜지고 그리퍼가 호밍하기 때문이다(ADR-039).
- 안전 값은 `configs/safety.yaml`에 있다(로더 `safety/config.py`). null(= [결정 필요])이 하나라도 있으면 실행기는 시작하지 않는다. 명령을 보내는 단계는 `approved_by`, `approved_date`도 있어야 한다. 실행기는 시작할 때 값의 해시(digest)를 출력하고 모든 기록에 남긴다.

**실행기 단계 강제** (`python -m rby1_resfit.executor.robot_run <단계>`)

| 단계 | 앞 단계 | 명령 | 통과 기준(`safety.yaml` `stages`, ADR-041) |
|---|---|---|---|
| `mock` | – | 대역에만 | 같은 코드로 base_only·zero·train·eval·full·ab를 대역으로 한 번씩 통과 |
| `dry` | mock | 안 함 | `dry_seconds`(30 s) 동안 시스템 오류 0, 토크·전류 거부 0, 관측 나이 p99 < max_age, π0.5 정지 < max_pause, `s` 입력 확인 |
| `base_only` | dry | a_base만 | 유효 시도(0/1) `base_only_attempts`회(10), F8 0, 시스템 오류 0 |
| `zero` | base_only | a_base + 학습 전 actor(출력 0) | 위 기준 + 모든 스텝 a_exec == a_base(`zero_attempts`회, 10). 0이 아닌 제안은 전송 전에 거부 |
| `train` / `eval` / `ab` / `full` | zero | a_base + residual(`full`은 재파지 게이트 뒤부터) | 통과 판정 없음(기록만) |

- "앞 단계 통과"는 `runs/stage_log.jsonl`에 같은 키의 완료된 통과 기록이 있고, 그 증거 파일의 sha256이 그대로이며, 증거가 위 기준을 다시 만족한다는 뜻이다. 키는 코드(git 커밋과 `rby1_resfit` 변경 해시), safety digest, 포트 보정 id, π0.5 체크포인트 id, init.pt sha256, mock 여부다. `mock` 통과는 코드로만 묶인다. 하나라도 바뀌면 그 단계부터 다시 쌓는다. 사슬 단계를 다시 시작하면 그 뒤 통과가 취소된다. 기준은 CLI로 낮출 수 없다(ADR-039).
- dry는 접속할 때 그리퍼가 호밍해 커넥터를 쥔 정렬 시작 자세를 만들 수 없다. 그래서 작업공간, step, 속도 거부는 기록만 하고 통과를 막지 않는다. 자세와 무관한 토크·전류 거부만 막는다.
- 보정을 켠 **전체 작업**은 `robot_run full`이 같은 동기 실행기로 돌린다. residual은 재파지(왼손 → 오른손 → 왼손) 뒤 정렬 규칙이 켜진 스텝부터 더한다(ADR-035, ADR-043).
- 로봇에 접속하는 모든 실행(위 `dry` 이하, 녹화, 텔레옵)은 Claude가 명령만 제시하고 사용자가 실행한다(ADR-024).
- 제어 모드는 시연과 실행 모두 **position 모드**다(`use_impedance=false`, `LRR/config_rby1.py:152`, ADR-022).

## 1. 한계값 표

| # | 검사 | 한계 | 정하는 법 | 위반 시 |
|---|---|---|---|---|
| 1 | NaN/Inf | 관측, a_base, Δx, q_cmd 어디에도 없을 것 | – | 정지 |
| 2 | 관측 신선도 | 상태·영상 나이 < 50 ms [결정 필요] | – | 그 스텝 건너뜀(이전 명령 유지). 3회 연속이면 정지 |
| 3 | residual 크기 | \|Δx\| ≤ action_scale(축별, tanh로 보장). 가정 x·y 2 mm, z 3 mm | `docs/07` §2 | clip + 기록 |
| 4 | residual 관절 변화 | \|J⁺Δx\| ≤ 0.02 rad(관절별) [결정 필요] | 특이점 방지 | clip + 기록 |
| 5 | 관절 한계 | lerobot 상수 범위에서 0.05 rad 안쪽 [결정 필요] | `LRR/constants.py:67-77`(lerobot도 이미 clip함, `LRR/command_builders.py:290-314`) | clip + 기록 |
| 6 | 스텝 간 명령 변화(속도) | 일반: \|q_cmd(t) − q_cmd(t−1)\| ≤ 시연 p99.9 × 1.5 [결정 필요]. **포트 근처**: §4 (2) | 시연 행동 차분 분포, 파일럿 로그 | 일반: 정지. 포트 근처: §4 (2) |
| 7 | 작업공간 박스 | 손 B EE가 T_port 기준 박스 안에 있을 것. 가정: x·y ±4 cm, z −12 cm ~ **완전 삽입 깊이 + `over_insertion`**(가정 2 mm) [결정 필요]. 목표 명령에도 적용한다. position 모드 시연은 체결 뒤에도 더 깊게 명령할 수 있으므로 파일럿의 체결 순간 명령 깊이로 정한다 | 시연 정렬 구간 범위 + 여유 | 정지 |
| 8 | 토크·전류 | 관절별 \|τ_meas − τ_gravity\| ≤ τ_th, \|i\| ≤ i_th | §4 (1) | 정지(F8) |
| 9 | 추종 오차 | \|q_meas − q_cmd\| ≤ 시연 p99.9 × 2 [결정 필요] | 접촉·걸림 감지 | 정지 |
| 10 | π0.5 정지 시간 | chunk 요청 정지 < hold − 0.3 s | `docs/03` §4 | 정지 |

- 검사 순서는 위 번호 순서다. `.claude/rules/robot-safety.md`의 9단계에 #4(residual 관절 변화)와 #10(π0.5 정지 시간)을 더한 것이다. 손 A 명령(a_base)에도 1, 2, 5, 6, 8을 적용한다.
- 속도·가속 한계는 lerobot 기본(URDF qdot, 손목 ×10, 가속 ×30)을 그대로 쓴다(`LRR/config_rby1.py:177,182`, `LRR/command_builders.py:299-300`). 시연과 같은 동역학을 유지하기 위해서다.
- 임피던스 모드(팔 토크 한계 40 Nm, `LRR/config_rby1.py:162-164`)는 쓰지 않는다. 자유공간에서 흔들림이 크다(ADR-022).

## 2. 정지 수단과 정지 절차

| 수단 | 내용 | 근거 |
|---|---|---|
| **EMO(E-stop)** | 원격형을 보조자가 손에 들고 대기한다. 전원을 차단한다. deadman 장치는 쓰지 않는다(Q10, ADR-034) | https://rainbowrobotics.github.io/rby1-dev/getting-started/estop-basics.html |
| 운영자 키 | `s`: 즉시 소프트웨어 정지. 진행 중 시도는 F8(보상 0). F8은 운영자가 다른 판정이나 `x`로 바꿀 수 없다 | `docs/09` §1 |
| 안전 모듈 | §1의 "정지" 항목. 첫 명령 이후의 한계 위반과 운영자 정지(`s`)는 F8(보상 0)로 저장한다. 관측 지연, 추론 시간 초과, watchdog 상실은 시스템 오류라 저장하지 않는다(`x`) | `safety/checks.py` `Rejected`/`SystemFault` |

**소프트웨어 정지 절차** (ADR-036) [구현함. 로봇에서 정지 경로 전체는 아직 돌리지 않음]
1. 새 정책 명령을 끊는다(π0.5, residual 모두).
2. 명령 스트림을 취소하고 `cancel_control()`을 한 번 부른다(`HoldRby1.cancel`, `rby1_resfit/robot/hold_rby1.py:133`). 반환값이 False면 시스템 오류로 처리한다. 주기적으로 다시 보내는 정지 명령은 없다.
3. 그리퍼 명령은 바꾸지 않는다. 그리퍼는 별도 Dynamixel 경로라 `cancel_control`이 그리퍼 목표를 바꾸지 않는다 [추정: `rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/rby1.py:373-378`].
4. 시도 중이면 첫 명령 이후 F8(보상 0)로 저장하고, 운영자 입력을 기다린다. 다음 명령은 새 command stream으로 보낸다.
5. 독립 watchdog(ADR-037)은 자기 SDK 연결로 같은 `cancel_control`을 부른다.

- `cancel_control` 이후 팔 힘이 빠지지 않는다. [확인됨: 사용자, 2026-12-15] `cancel_control`은 bool을 돌려준다(`rby1-sdk/include/rby1-sdk/robot.h:329`, `rby1-sdk/src/robot.cpp:1063`).
- **`Rby1.disconnect()`는 정지 절차로 쓰지 않는다.** control manager를 끄고 tool flange 전압을 0으로 내린다(`rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/rby1.py:409-413`). 그러면 그리퍼 전원이 끊겨 커넥터가 떨어질 수 있다. [추정] 실행기 코드에는 disconnect 호출이 없다(`python -m rby1_resfit.e2e 10`이 정적·동적으로 확인한다).
- `StopCommandBuilder`(`SDK/python/robot_command_builder.cpp:1349`)는 쓰지 않는다.

## 3. 명령 유지 시간(hold) ~1 s와 만료 동작

- 결정(ADR-009): hold를 600 s(`LRR/command_builders.py:40`)에서 약 1 s로 줄인다. 조건은 hold > π0.5 chunk 요청 최대 정지 시간이다.
- 구현: `robot/hold_rby1.py`의 `HoldRby1`(Rby1 서브클래스)이 `_send_joint_action`을 재정의하고, `build_limb_command(..., hold_time=hold.hold_time_s)`를 직접 호출한다. 관절 clip, 한계, 시작 ramp는 공식과 같다.
  - 연결 설정은 position 모드, 양팔+그리퍼, `move_to_ready_on_connect=false`만 받는다(`check_config`).
  - 공식 `build_body_command`는 `hold_time`을 넘기지 않는다(`LRR/command_builders.py:290-324`).
  - 그래서 상수 `_CONTROL_HOLD_TIME`을 바꿔도 소용없다. 기본값은 함수를 정의할 때 이미 정해진다.
- 공식 문서의 설명은 "목표 도달 후 유지 시간. 이 시간 동안 새 명령이 없으면 제어가 종료된다"까지다(rby1-dev `/sdk/controllers/generated/control_hold_time_and_minimum_time.html`). **종료 후 팔이 제자리를 유지하는지 힘이 빠지는지는 [미확인]이다.**

**만료 동작 시험** (12/16, 사용자가 실행하고 EMO를 손에 든다)
1. 팔을 보드에서 멀리 떨어진 빈 공간, 팔꿈치를 굽힌 자세에 둔다. 아래 바닥과 책상을 비운다.
2. hold 1 s로 관절 명령 1회를 보내고, 그 뒤로는 명령을 보내지 않는다.
3. 3 s 동안 관찰하고 `get_control_manager_state`를 기록한다(`SDK/python/robot.cpp:1236`).
4. `cancel_control` 호출과 `StopCommandBuilder` 전송도 각각 같은 방식으로 시험한다.
5. 결과를 아래 표에 적고, §2 정지 절차를 확정한다.

| 시험 | 팔 동작 | control manager 상태 | 그리퍼 | 날짜 |
|---|---|---|---|---|
| hold 만료 | [미확인] | [미확인] | [미확인] | – |
| `cancel_control` | 자세 유지, 힘 빠지지 않음 [확인됨: 사용자] | [미확인] | [미확인] | 2026-12-15 |
| `StopCommandBuilder` | [미확인] | [미확인] | [미확인] | – |

- 정지는 `cancel_control`이라 hold 만료에 기대지 않는다. hold 만료 시험은 실행기가 멈춰 명령이 끊긴 경우의 거동을 확인하기 위한 것이다. 만료 후 팔이 처지는 것으로 나오면 hold를 늘리는 대신 watchdog의 heartbeat 정지(`cancel_control`)가 먼저 일어나는지 확인하고 ADR-009에 덧붙인다.

## 4. 힘 보호 3중 구조 (position 모드, F/T 없음: ADR-012, ADR-022)

position 모드는 접촉해도 순응하지 않는다. 목표 위치가 막힌 쪽으로 가면 추종 오차만큼 힘이 커진다. 그래서 다음 세 가지를 함께 쓴다.

| 층 | 무엇을 막나 | 검사 | 위반 시 | 시작값(후보) |
|---|---|---|---|---|
| **(1) 관절 토크·전류 감시** | 걸림, 과삽입, 보드 밀기 | 양팔 관절별 τ_ext = τ_meas − τ_gravity, 전류 \|i\| | 정지(F8) | τ_th, i_th: 아래 절차. [결정 필요] |
| **(2) 포트 근처 속도 제한** | 입구 충돌 시 충격력 | ‖p_EE_B − p_port‖ < d_slow이면, 명령 기준 손 B EE 병진 속도 v_cmd = ‖FK(q_cmd(t)) − FK(q_cmd(t−1))‖ × 30 ≤ v_port | v_port 초과: 손 B 명령을 직전 명령 쪽으로 줄여 v_port에 맞추고 기록한다. 2배 초과: 정지 | d_slow 3 cm, v_port: 아래 절차. [결정 필요] |
| **(3) residual 크기 제한** | RL 탐색이 base보다 더 미는 것 | \|Δx\| ≤ action_scale(tanh), \|J⁺Δx\| ≤ clip_q, 삽입축(+z) 성분은 별도 상한 | clip + 기록 | action_scale x·y 2 mm, z 3 mm(가정, `docs/07` §2). clip_q 0.02 rad. [결정 필요] |

- 보조 지표로 추종 오차(§1 #9)를 함께 본다. position 모드에서는 추종 오차가 커지면 접촉력도 크다.
- 세 층 모두 손 B(왼팔)에 적용한다. (1)은 손 A(오른팔, 손목 카메라 시야 확보)에도 적용한다.

**신호와 근거**
- SDK 상태의 `torque`, `current`, `gravity`, `position`, `target_position`을 쓴다(`SDK/python/robot_state.cpp:695-699,707`). `gravity`는 중력 항이다(`SDK/include/rby1-sdk/robot_state.h:132-133`).
- τ_ext는 마찰과 가속 항을 무시한 추정값이다. [추정]
- URDF 토크 한계는 `get_limit_torque`로 얻는다(`SDK/python/dynamics.cpp:1771`).
- 녹화 중에는 같은 신호를 녹화 래퍼가 프레임마다 `<root>/resfit_meta/torque/*.npz`로 남긴다(`docs/05` §3-1, §4).

**파일럿 로그로 시작값 정하기** (12/15 파일럿 5개 → 12/16 시연 100개로 갱신 → 12/18 승인, Q15)
1. 파일럿 5개를 녹화한다(`docs/05` §7).
2. [개발PC 또는 UPC] `python -m rby1_resfit.tools.pilot_report ... --port port.npz`로 구간별 통계를 낸다. 출력의 `safety_candidates` 블록은 safety.yaml과 같은 키 이름이다(그리퍼 g_close/g_open/g_empty, step/tracking, 작업공간, over_insertion, d_on/d_off, action_scale 후보). `align_start_angle`은 정렬 시작 때 손목 각도 오차 분포다(회전 residual 판단용, `docs/07` §2-1).
   - 구간 A: 정렬 시작 전(자유공간). 구간 B: 정렬 시작~에피소드 끝(삽입).
   - 관절별 τ_ext와 \|i\|의 p50, p99, p99.9, max
   - 손 B EE 속도(FK)의 p99. 포트 거리 기준은 T_port가 생긴 뒤에 쓰고, 그 전에는 구간 B 전체를 쓴다
3. 후보 시작값을 계산한다.
   - τ_th = 구간 B p99.9 × 1.3, i_th = 구간 B p99.9 × 1.3. 상한은 URDF 토크 한계의 0.5배다.
   - v_port = 구간 B 손 B EE 속도 p99 × 1.2
   - 구간 A 잡음(p99.9) 대비 τ_th 여유가 2배 미만이면, 전류를 기준으로 쓰거나 이동평균(예: 5프레임)을 넣는다. [결정 필요]
4. 아래 표에 "파일럿 후보"로 적는다. 12/16에 시연 100개로 다시 계산한다.
5. 12/18 π0.5 단독 평가 로그로 검증한다.
   - 성공 에피소드에서 오검출 0건이어야 한다.
   - 걸림(F3)이나 부분 체결(F5) 에피소드에서 검출되는지 확인한다.
6. 승인을 받은 뒤 `rby1_resfit/configs/safety.yaml`과 §7에 기록한다.

| 값 | 파일럿 후보(5개) | 시연 100개 기준 | 승인값 |
|---|---|---|---|
| τ_th 왼팔 관절 0~6 (Nm) | – | – | [결정 필요] |
| τ_th 오른팔 관절 0~6 (Nm) | – | – | [결정 필요] |
| i_th 양팔 (A) | – | – | [결정 필요] |
| v_port (m/s), d_slow (m) | – | – | [결정 필요] |

- 토크 sidecar는 `use_torque=true`로 얻지 않는다. 관측 차원이 바뀌기 때문이다(ADR-007).

## 5. 보드·커넥터 손상 방지

| 위험 | 대책 |
|---|---|
| 과삽입, 보드 밀림 | 작업공간 z 상한 = 완전 삽입 깊이 + 2 mm(§1 #7). 보드는 클램프로 고정한다 |
| 핀 휨(비스듬한 삽입) | Δx는 작게(§4 (3)), 회전 residual은 기본 끔. 포트 근처 속도 제한(§4 (2)). 걸림은 토크·전류(§4 (1))와 추종 오차(§1 #9)로 감지한다 |
| 반복 마모 | 10 에피소드마다 핀과 표시선을 확인한다. 변형이 보이면 예비품으로 교체하고 worklog에 기록한다 |
| 손 A 카메라 시야 확보 동작 | 손 A에도 τ_th와 작업공간 박스를 적용한다 |
| 낙하 | 리셋은 작업대 위 낮은 높이에서 한다. 정지 절차에서 그리퍼를 유지한다 |
| 케이블 당김 | 케이블 여유 길이를 확보하고 경로를 고정한다(`docs/05` §1) |

## 6. 실행 전 체크리스트 (매 세션)

- [ ] EMO가 손 닿는 곳에 있고 동작한다(세션 시작 시 1회 눌렀다 해제)
- [ ] 보조자가 EMO를 손에 들고 있음. `s` 키로 정지되는지 확인
- [ ] 작업공간 주변에 사람과 물건 없음. 보드 클램프 고정
- [ ] T_port 검증(`docs/04` §2-2)
- [ ] 커넥터 표시선, 핀 상태 확인
- [ ] safety.yaml 값이 §7 마지막 승인값과 같음(실행기가 시작할 때 출력하는 digest를 비교한다)
- [ ] `dry` 30 s 통과(§0 기준)
- [ ] 리셋(`t`: 후퇴 → ready → 리더암 동기화 → 텔레옵) 1회를 EMO를 든 채 확인

## 7. 안전 파라미터 변경 기록

| 날짜 | 파라미터 | 이전 → 이후 | 이유 | 승인 |
|---|---|---|---|---|
| 2026-12-14 | control_hold_time | 600 s → 약 1 s(조건: > 최대 정지 시간) | 동기 실행기 정지 시 장시간 목표 유지 방지 | 사용자 승인(Step B) |
| 2026-12-14 | 제어 모드 | (미정) → position 모드 | 임피던스는 자유공간 흔들림이 큼 | 사용자(ADR-022) |
| 2026-12-14 | `configs/safety.yaml` 신설 | – → 모든 값 null([결정 필요]) | 실행기 한계값을 한 파일로 모음. 값은 아직 없음 | 값 승인 전(Q9, Q15) |
| 2026-12-15 | `safety.yaml` `hold.hold_time_s` | null(승인 후 입력, (0, 2] 허용) → **1.0 고정**(로더가 1.0만 허용) | 사양 확정값. 정지는 `cancel_control`이라 정지용 hold 값(`stop_minimum_time_s`, `stop_hold_time_s`)은 없앴다(ADR-036, ADR-041) | 사용자(통합 Q7) |
| 2026-12-15 | `safety.yaml` `stages` | CLI 인자(`--seconds`, `--attempts`, 하한 없음) → `safety.yaml`: dry 30 s, base_only 유효 10회, zero 유효 10회. CLI로 바꿀 수 없다 | 단계 강제 우회 방지(ADR-039, ADR-041) | 사용자(통합 Q8) |
| 2026-12-15 | `safety.yaml` `reset` | 후퇴 속도(m/s)·`move_to_ready_pose` minimum_time → `retreat_m`, `max_joint_speed_rad_s`, `ready_q`(7+7). 값은 모두 null([결정 필요]) | 리셋은 저속 관절공간 이동만, 스텝마다 리셋 검사(ADR-038) | 사용자(통합 Q4). 값은 미승인 |
| 2026-12-15 | `rl.yaml` `target_noise`, `exploration_noise` | 0.25 → 0.5(action_scale 대비 비율, 한 값을 같이 씀) | 공식 σ 0.05를 우리 단위로 환산(S-10). 탐색 noise는 실제 명령에 들어가지만 residual은 ±action_scale로 잘린다(`learner.py:344`). F8이 잦으면 0.25로 되돌린다(ADR-048) | 사용자(2026-12-15) |
| 2026-12-15 | `rl.yaml` `noise_clip` | 1.5 → 3.0(action_scale 대비 비율) | 공식 `stddev_clip 0.3`을 우리 단위로 환산(0.3 / 공식 action_scale 0.1). learner 내부 target smoothing에만 쓰고 로봇 명령에는 영향이 없다(`docs/07` §5, ADR-047) | 사용자(Step 4 결정) |
| 2026-12-15 | `safety.yaml` `stages` 하한 | 하한 없음 → dry 30 s, base_only 10회, zero 10회 미만이면 시작 거부(`STAGE_FLOORS`) | 현재 값을 최소로 고정(ADR-047) | 사용자(Step 4 결정) |
| 2026-12-15 | `safety.yaml` `reset.teleop_step_rad` 신설 | 리더암 스텝 검사에 `limits.step` 사용 → 별도 값(7+7). null([결정 필요]), `limits.step`이 상한 | 첫 비교가 측정 관절값이라 측정 잡음을 넣은 값이 필요하다(ADR-047) | 사용자(Step 4 결정). 값은 미승인 |
| 2026-12-15 | `safety.yaml` `full_task` 신설 | 전체 작업 박스·max_steps가 정렬 구간 값과 같음 → 별도 값. null이면 full 단계 시작 거부 | 값은 `pilot_report --port`의 8번 항목이 시연에서 계산한다(ADR-047) | 사용자(Step 4 결정). 값은 미승인 |
| 2026-12-17 | 실장비 녹화 `--robot.*` 안전 한계 옵션 | 명령행으로 변경 가능 → `--real`에서 거부(`robot.action_mode`, `robot.ee_dt`와 이름에 limit, stiffness, damping, impedance, min_time, ramp, threshold, hold_time, factor, gains가 들어간 `robot.*` 필드). `--mock`은 허용. `*.config_path`는 모든 모드에서 거부 | `Rby1Config`의 속도·가속·토크·강성 한계를 녹화 중 바꾸지 못하게 한다. 값 자체는 바꾸지 않았다(ADR-051) | 사용자(2026-12-17 수정 지시). 제거 가능한 추가 기능 |
