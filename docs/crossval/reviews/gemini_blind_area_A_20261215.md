---
reviewer: gemini (gemini-4-neon-high, agy)
type: blind
tag: area_A
date: 20261215
inputs: [docs/crossval/CODEMAP.md docs/crossval/reviews/_inputs/rby1_resfit/executor/pi05_client.py docs/crossval/reviews/_inputs/rby1_resfit/executor/episode_runner.py docs/crossval/reviews/_inputs/rby1_resfit/executor/session.py docs/crossval/reviews/_inputs/rby1_resfit/data/stage_recorder.py docs/crossval/reviews/_inputs/rby1_resfit/robot/recording_rby1.py docs/crossval/reviews/_inputs/rby1_resfit/robot/hold_rby1.py docs/crossval/reviews/_inputs/rby1_resfit/tools/mock_pi05_server.py docs/crossval/reviews/_inputs/rby1_resfit/data/precompute_base_actions.py docs/crossval/reviews/_inputs/rby1_resfit/configs/robot.yaml docs/crossval/reviews/_prompts/ref/openpi_rby1_config.txt docs/crossval/reviews/_prompts/ref/openpi_rby1_policy.txt docs/crossval/reviews/_prompts/ref/openpi_zmq_policy_server.txt docs/crossval/reviews/_prompts/ref/lerobot_rby1_command_builders.txt]
---

## 1. 요약

- **심각도별 개수**: P0 **4건**, P1 **4건**, P2 **4건**, P3 **0건** (총 12건: `[정적 확인]` 6건, `[의심]` 6건)
- **실로봇 RL 진입 가능 여부**: **불가** — 녹화 경로(`RecordingRby1`)가 로봇 DB 쓰기(`set_parameter`)를 차단하지 못할 가능성이 있고(`A-01`), 실행기(`episode_runner.py`)에서 `zero_required`/residual 불변식 위반이 `t >= 1`에서 F8로 삼켜지며 `dx`의 `NaN` 검사가 누락되어 있고(`A-02`), 연속형 π0.5의 그리퍼 출력 미세 초과가 실기 오탐 F8을 유발할 수 있으며(`A-03`), 타임아웃(`F7`) 종료 시 마지막 스텝 `base`가 이전 스텝의 stale 값으로 저장된다(`A-04`).

---

## 2. 지적 표

| ID | 심각도 | 영역 | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| A-01 | P0 | C (안전·사양) | `rby1_resfit/robot/recording_rby1.py:56-104` (대조: `rby1_resfit/robot/hold_rby1.py:17-18,88-95`) | `RecordingRby1`이 `Rby1.configure()`를 오버라이드하지 않아, 녹화 접속 시 플러그인이 `set_parameter`로 로봇 DB(5 Hz 필터)를 쓸 위험이 있음(§2 "로봇 DB 값을 변경하는 코드가 있으면 안 된다" 위반). | `hold_rby1.py:17-18` 주석이 "plugin rby1.py:441 writes it on connect"라 명시하고 `HoldRby1.configure()`만 `get_parameter` 읽기 전용으로 덮어씀. `RecordingRby1`은 `Rby1`을 직접 상속하며 `configure()`가 없음. | `[의심]` | `configure()` 읽기 전용 검증(5 Hz 확인만 수행, 쓰기 금지)을 상위 클래스 `RecordingRby1`로 올려 녹화·실행기 모두 DB 쓰기를 차단. |
| A-02 | P0 | A / C | `rby1_resfit/executor/episode_runner.py:217-227,305-310` | (1) `zero_required=True` 위반 또는 residual이 오른팔(`0:7`)·그리퍼(`14:16`)를 변경한 불변식 위반이 `t >= 1`에서 `Rejected`로 잡혀 F8 에피소드로 삼켜짐. (2) `dx` 또는 `proposal[7:14]`에 `NaN`이 들어가면 `>` 비교가 `False`가 되어 223–225행 검사를 통과하며, 특히 `dx`는 `check()`에 전달되지 않아 `NaN`이 `dx_res`에 그대로 저장됨. | 218·227행이 `Rejected`를 발생시키는데, 바깥쪽 305–310행 `except Rejected`가 `applied`가 비어 있지 않으면 예외를 삼키고 `outcome = "F8"` 에피소드를 반환함. 또한 `np.any(np.abs(NaN) > limit + 1e-8)`과 `NaN > clip_q + 1e-6`은 모두 `False`임. | `[정적 확인]` | 219행에 `not np.isfinite(dx).all() or not np.isfinite(proposal).all()`을 추가하고, 218·227행은 `Rejected` 대신 `SystemFault`(또는 `RuntimeError`)를 발생시켜 무효 중단 처리. |
| A-03 | P0 | A / C | `rby1-openpi/src/openpi/policies/rby1_policy.py:73-74`, `rby1_resfit/executor/pi05_client.py:138-140`, `rby1_resfit/executor/episode_runner.py:221,229-246` | 연속형 flow-matching 모델인 π0.5는 출력에 `[0, 1]` 클리핑이 없어 그리퍼 값(`14:16`)이 `-0.005`나 `1.005`처럼 미세하게 범위를 벗어날 수 있음. `ChunkPolicy`도 클리핑하지 않으므로 `safety.checks.check()`가 `[0, 1]`을 엄격하게 거부하면 `t=0` 실패 또는 `t >= 1` 오탐 F8 정지가 빈발함. | `rby1_policy.py:74`는 `data["actions"][:, :16]`을 클리핑 없이 반환하고 `pi05_client.py:138`은 shape·finiteness만 검사함. `episode_runner.py:221`은 `proposal[14:] == base[14:]`를 강제한 뒤 229행 `check()`에 넘김. | `[의심]` | `ChunkPolicy.action()` 또는 `RBY1Outputs`에서 그리퍼 차원(`14:16`)을 `[0, 1]`로 클리핑(또는 `check()`에서 허용 오차 내 클리핑 후 송신)하고, `precompute_base_actions.py`와 동일하게 적용. |
| A-04 | P0 | A / E | `rby1_resfit/executor/episode_runner.py:299-302,324-340` | `outcome == "F7"`(타임아웃)일 때 `terminated=False, truncated=True`로 저장하지만, 마지막 관측 `obs_T`에 짝짓는 `rows[-1]`의 `base`와 `model.features`에 직전 스텝의 stale `base_{T-1}`을 넣음. `Replay`/learner가 `truncated=True`에서 부트스트랩하면 틀린 `a_base`와 자코비안 특징으로 target Q를 계산함(반대로 `discount=0`이면 타임아웃 편향 발생). | 324–325행 주석이 "At terminal discount=0, the last base is only a placeholder"라 가정하고 326–328행에서 `obs_T`에 이전 스텝 `base`를 재사용하나, 339–340행은 `F7`을 `terminated=False, truncated=True`로 기록함. | `[의심]` | `F7`에서 부트스트랩을 한다면 `obs_T`에 대한 유효한 `base_T`(예: `max_steps=450`처럼 chunk 내부이면 이미 캐시된 `policy.actions[index % 20]` 사용, 경계면 추론 또는 `max_steps`를 `PREFIX` 비배수로 유지)로 `rows[-1]`을 채우거나, `Replay`의 `truncated` 처리 정책을 명시적으로 일치시킴. |
| A-05 | P1 | A / E | `rby1_resfit/executor/episode_runner.py:148-150,228-246,256-260,332-349` | `t >= 1`에서 residual이 한계 위반(`proposal_t, dx_t`)을 제안해 송신 전 `check()`(229행)에서 `Rejected`되면, 위반한 `(proposal_t, dx_t)`는 버려지고 직전에 정상 실행된 안전 행동 `(applied[-1], dx_{t-1})`이 `reward=0, terminated=True(F8)` 전이로 잘못 귀속됨. | 241–246행이 258–260행(`rows`/`applied`/`offsets` 추가) 이전에 `break`함. 주석 148–150행 의도("hide exactly the residuals that push too hard")와 반대로, 실제로 한계를 넘긴 residual은 버퍼에 들어가지 않고 직전 안전 행동이 처벌됨. | `[정적 확인]` | 송신 전 `check()` 위반 F8의 경우 `terminated=True`(`discount=0`)이므로 위반을 일으킨 `(row_t, proposal_t, dx_t)`를 마지막 F8 전이로 기록하거나(물리 미송신 플래그 병기), 직전 안전 행동에 F8이 귀속되지 않도록 분리 설계. |
| A-06 | P1 | A / C | `rby1_resfit/robot/hold_rby1.py:97-99,125-131,133-141` | `HoldRby1._send_joint_action`이 `self._action_start_time is None`일 때 플러그인의 저속 스타트업 램프(`_ramp_minimum_time`)를 시작하고, `cancel()`은 `_action_start_time`을 초기화하지 않음. 텔레옵 워밍업 없이 바로 에피소드를 시작하거나 `restart_ramp()` 직후 에피소드를 시작하면 1번째 에피소드 초반만 느리게 추종되어 이후 에피소드와 동역학이 달라짐(A/B 1회차 편향 및 추종 지연). | 127–131행은 첫 `_send_joint_action`에서 `_action_start_time = now`를 설정해 `_ramp_minimum_time(now)`를 전달함. 97–99행 `restart_ramp()`가 `None`으로 되돌리면 다음 첫 명령이 다시 느린 램프로 시작됨. | `[의심]` | RL 정책 실행 시작 전 현재 자세 유지 명령으로 램프를 소진하거나, `_send_joint_action`에서 텔레옵과 RL 정책 실행의 `minimum_time` 경로를 분리(RL 실행은 `1/30 s` 고정, 텔레옵 전환만 램프 적용). |
| A-07 | P1 | A / C | `rby1_resfit/executor/episode_runner.py:167-197,237` | `full_task=True`에서 chunk 추론 1회(167행) 직후 `max_age` 재관측(176행)으로 정렬 게이트가 켜지면 187행에서 2번째 chunk 추론을 즉시 수행하는데, 189행과 237행이 2번째 `policy.latency`만 검사·전달하고 1차+2차 누적 정지 시간(`latency_1 + latency_2`)을 검사하지 않음. | `latency_1 = 0.6 * max_pause`, `latency_2 = 0.6 * max_pause`이면 각 검사는 통과하지만 실제 제어 공백은 `1.2 * max_pause`가 되어 `limits.max_pause` 및 `hold_time=1.0 s`를 초과할 수 있음. | `[정적 확인]` | `total_pause = policy.latency`를 누적(`total_pause += policy.latency`)하여 189행과 237행 `check(..., pause=total_pause)` 모두 누적 시간으로 검사. |
| A-08 | P1 | A / C | `rby1_resfit/executor/episode_runner.py:57-58` | `_validate`가 관측 그리퍼 상태에 여유 공차 없이 `state[14:] < 0` 또는 `> 1`을 즉시 `ValueError`로 거부함. `lerobot_robot_rby1`이 실기 그리퍼 엔코더 정규화 값을 `[0, 1]`로 클리핑하지 않으면 `-1e-4`나 `1.0001` 같은 미세 기구 오차만으로 에피소드가 중단됨. | 57–58행: `if np.any((state[14:] < 0) | (state[14:] > 1)): raise ValueError("Invalid gripper state")`. | `[의심]` | `Rby1.get_observation()` 또는 `Rby1Env.observe()`에서 정규화 그리퍼 값의 `[0, 1]` 클리핑 여부를 확인하고, 미세 센서 오차 허용(예: `[-0.02, 1.02]` 검증 후 `[0, 1]` 클리핑)을 적용. |
| A-09 | P2 | C / D | `rby1_resfit/robot/hold_rby1.py:133-141`, `rby1_resfit/executor/episode_runner.py:311-312` | `collect()`의 `finally: env.stop()`은 명령을 한 번도 보내지 않았거나 watchdog이 이미 정지시킨 뒤에도 무조건 `HoldRby1.cancel()`을 호출함. RB-Y1 SDK의 `cancel_control()`이 이미 비활성인 상태에서 `False`를 반환하면 `finally`에서 `SystemFault`가 발생해 원래 예외를 덮어쓰거나 정상 F8 에피소드를 무효로 바꿈. | `hold_rby1.py:140-141`은 `not self._robot.cancel_control()`이면 무조건 `SystemFault`를 발생시킴. `episode_runner.py:311-312`는 모든 종료 경로에서 `env.stop()`을 호출함. | `[의심]` | `rby1-sdk`의 idle 상태 `cancel_control()` 반환값을 확인하고, 이미 비활성(제어기 Idle/스트림 없음)일 때의 멱등 정지 처리를 보강. |
| A-10 | P2 | A | `rby1_resfit/executor/session.py:138-142` | `FullTaskPreview.propose`에서 게이트 비활성(`not active`)일 때 `dx`를 `np.zeros(3, np.float32)`로 하드코딩함. `rotation_axes`가 켜져 있으면 활성 후 `dx` 차원(`3 + len(rotation_axes)`)과 불일치해 호출자가 결과를 스택할 때 크래시함. | 139행 `np.zeros(3, np.float32)` vs 141행 `self.actor.act(...)`(차원 `3 + len(rotation_axes)`). `episode_runner.py:214`는 `np.zeros(len(limit), np.float32)`를 사용함. | `[정적 확인]` | `dim = len(self.actor.config.scale) if self.actor is not None else 3`으로 바꾸어 `np.zeros(dim, np.float32)` 반환. |
| A-11 | P2 | A / B | `rby1_resfit/data/precompute_base_actions.py:37-53,148,153-157` | (1) CLI `--safety`가 선택 인자여서 생략 시 `safety.yaml` 대신 하드코딩 `Rule()` 기본값으로 `manifest.json`을 생성함. (2) `i < start` 프레임의 `state[14:]` 유한성·범위와 `frame["action"]` 유한성을 검증하지 않고 `gate.update` 및 FK 오차 계산에 넘김. | 148·153–157행에서 `--safety` 미지정 시 `rule=None` → `Rule()` 사용. 37–40행은 `state[:14]`만 `q`와 대조하고 `state[14:]` 및 49행 `action`의 finiteness 검증이 없음(`episode_runner.py:54-58`과 불일치). | `[정적 확인]` | `--safety`를 필수 인자로 바꾸고, `state` 전체와 `action`에 `finite(..., (16,))` 및 그리퍼 범위 검사를 추가. |
| A-12 | P2 | D | `rby1_resfit/executor/episode_runner.py:128-129,261-262` | 송신 직후 관측 타임스탬프가 역전·중복되었을 때 261–262행이 `ValueError`를 발생시켜 바로 다음 줄 `feedback()`(128–129행)의 `SystemFault("duplicate or reordered observation")` 분류를 가로챔. | 128–129행은 `sample.timestamp <= stamp`에 `SystemFault`를 쓰지만, 261–262행은 동일 조건에 `ValueError`를 발생시킴. | `[정적 확인]` | 중복된 261–262행을 제거해 264행 `feedback()`이 일관되게 `SystemFault`를 발생시키도록 통일. |

---

## 3. Pass 2 결과

해당 없음

---

## 4. 사양 재검토

해당 없음 (확정 사양 §2 자체의 행동 공간·제어·안전 구조에 결함은 보이지 않음)

---

## 5. 커버리지 표

| 체크리스트 항목 | 확인함/못함 | 방법(정적 읽기, 첨부 범위) |
|---|---|---|
| 16D 순서 일관성 및 그리퍼 인덱스 일치 (녹화 → 변환 → openpi → 서버 → 실행기 → 로봇) | 부분 확인 (첨부 범위 내 순서 일관; 미첨부 파일 5종 미확인) | 정적 읽기: `recording_rby1.py`, `openpi_rby1_config.txt`, `openpi_rby1_policy.txt`, `mock_pi05_server.py`, `pi05_client.py`, `episode_runner.py`, `hold_rby1.py`, `precompute_base_actions.py`. `constants.py`의 `GRIPPER_NAMES` 순서, `convert_v3_to_v2.py`, `rby1_env.py`, `kinematics.py`, `qa_episodes.py` 미첨부. |
| delta 관절 기준 상태의 chunk 요청 시점 일관성 및 chunk 경계(20스텝) 거동 | 확인함 (결함 `A-04`, `A-06`, `A-07` 발견) | 정적 읽기: `openpi_rby1_config.txt`, `pi05_client.py`, `episode_runner.py`, `precompute_base_actions.py`, `session.py`. `openpi/transforms.py`·`policy.py` 내부 구현은 미첨부. |
| 단위(rad, m) 및 정규화/역정규화 위치 | 부분 확인 (결함 `A-03`, `A-08`, `A-10` 발견) | 정적 읽기: `recording_rby1.py`, `hold_rby1.py`, `openpi_rby1_config.txt`, `openpi_rby1_policy.txt`, `precompute_base_actions.py`, `episode_runner.py`. `openpi/transforms.py`, `safety/checks.py`, `rl/learner.py` 미첨부. |
| 녹화된 action이 실제 전송된 목표인지 | 부분 확인 (결함 `A-01` 발견) | 정적 읽기: `recording_rby1.py:67-82`, `stage_recorder.py`. `record_with_stages.py`(후킹 연결)와 `lerobot_robot_rby1/rby1.py`(`super().send_action`) 미첨부. |
| 사전계산 `a_base`와 동기 실행기 `a_base`의 일치 | 확인함 (결함 `A-04`, `A-11` 발견; 정상 스텝은 동일 `ChunkPolicy`·`k=20`·`rgb()`·`wrist()` 사용 확인) | 정적 읽기: `precompute_base_actions.py`, `pi05_client.py`, `episode_runner.py`. |

---

## 6. 확인하지 못한 것과 이유

아래 파일들은 이번 Pass 1(영역 A) 프롬프트에 첨부되지 않아 직접 검증하지 못했다.

1. **`rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/constants.py` 및 `rby1.py`**:
   - `GRIPPER_NAMES`가 실제로 `["right_gripper_0", "left_gripper_0"]` 순서인지(오른쪽=14, 왼쪽=15).
   - `Rby1.configure()`가 실제로 `set_parameter`를 호출하는지(`A-01`).
   - `Rby1.send_action()`이 그리퍼 명령을 어떤 스케일/방향(1=열림)으로 송신하는지, `RecordingRby1`이 받는 반환값이 실제 SDK 송신값과 일치하는지.
   - `Rby1.get_observation()`이 그리퍼 정규화 값을 `[0, 1]`로 클리핑하는지(`A-08`).
   - `Rby1._ramp_minimum_time()`의 지속 시간과 램프 곡선(`A-06`).
2. **`rby1_resfit/data/record_with_stages.py` 및 `rby1_resfit/data/qa_episodes.py`**:
   - `record_with_stages.py`가 실제로 `RecordingRby1.resfit_take_command()`를 호출해 LeRobot 데이터셋의 `action` 필드를 송신 목표값으로 덮어쓰는지.
   - `qa_episodes.py`의 `JOINTS` 정의와 `select_episodes`가 옛 지시문(ADR-042)을 최종 `task_prompt`로 통일해 `meta["task"]`에 반영하는지, `align_start_frame < num_frames - 1`을 보장하는지.
3. **`third_party/lerobot_conversion/convert_v3_to_v2.py`**:
   - LeRobot v3 → v2.1 변환 시 `observation.state` / `action` 16D 컬럼 순서와 `task` 지시문이 보존되는지.
4. **`rby1-openpi/src/openpi/transforms.py` 및 `policies/policy.py`, `policies/policy_config.py`**:
   - 추론 시 `Unnormalize`가 `AbsoluteActions`보다 먼저 실행되어 `state`와 `actions`가 올바른 물리 단위(rad)로 합산되는지, `make_bool_mask(14, -2)`의 정확한 마스크 길이·순서.
5. **`rby1_resfit/executor/rby1_env.py`, `executor/kinematics.py`, `executor/stage_detector.py`**:
   - `Rby1Env.step()`이 16D ndarray를 `HoldRby1.send_action()` dict로 매핑하는 순서와 반환 `final` 구성, `Rby1Env.observe()`의 `obs.state` / `obs.q` / `obs.images` 매핑.
   - `ModelM.arms` 인덱스(`right_arm_idx` + `left_arm_idx`), `ModelM.target()`, `ModelM.features()`, `Port.error()`.
6. **`rby1_resfit/safety/checks.py` 및 `rby1_resfit/rl/learner.py`, `rl/replay.py`**:
   - `check()`가 그리퍼 `[0, 1]` 범위 초과를 `Rejected`로 거부하는지(`A-03`).
   - `Replay`가 `truncated=True, terminated=False`(`F7`) 에피소드에서 `base[-1]`로 부트스트랩하는지 여부(`A-04`).
   - `compose_action`이 `rotation_axes=()`일 때 회전 성분을 정확히 0으로 유지하고 출력층 0 초기화 시 `q_cmd == a_base`를 비트 단위로 보장하는지.
7. **`rby1-sdk` 바인딩 (`robot.h`, `robot.cpp`)**:
   - 이미 제어기가 정지된 상태에서 `cancel_control()`의 반환값(`A-09`) 및 `RobotCommandFeedback.Status` 전이 조건.

---

## 7. 재현 테스트 코드

### A-01: `RecordingRby1.configure()`의 로봇 DB 쓰기(`set_parameter`) 호출 여부

- **기대 결과**: `test_recording_rby1_configure_must_not_write_robot_db`에서 `AssertionError: RecordingRby1.configure() called set_parameter(...)`가 발생하면 결함 재현됨.

```python
import unittest
from unittest.mock import MagicMock

from rby1_resfit.robot.recording_rby1 import RecordingRby1


class TestA01RecordingConfigureNoDbWrite(unittest.TestCase):
    def test_recording_rby1_configure_must_not_write_robot_db(self):
        robot_wrapper = RecordingRby1.__new__(RecordingRby1)
        fake_sdk_robot = MagicMock()
        fake_sdk_robot.get_parameter.return_value = "5"

        def forbid_set_parameter(*args, **kwargs):
            raise AssertionError(f"RecordingRby1.configure() called set_parameter({args}, {kwargs})")

        fake_sdk_robot.set_parameter.side_effect = forbid_set_parameter
        robot_wrapper._robot = fake_sdk_robot
        robot_wrapper._config = MagicMock()
        robot_wrapper._is_connected = True

        # 사양 §2: 로봇 DB 값을 변경하는 코드가 있으면 안 된다.
        robot_wrapper.configure()
        fake_sdk_robot.set_parameter.assert_not_called()
```

### A-03: π0.5 연속 그리퍼 출력 미세 범위 초과(`-0.005`, `1.005`) 시 `check()` / `collect()` 거부 여부

- **기대 결과**: `test_slight_gripper_overshoot_from_pi05_not_rejected`에서 `Rejected`가 발생하거나 반환 에피소드의 `failure_code == "F8"`이면 결함 재현됨.

```python
import time
import unittest
from types import SimpleNamespace

import numpy as np

from rby1_resfit.executor.episode_runner import Observation, collect
from rby1_resfit.executor.pi05_client import ChunkPolicy
from rby1_resfit.executor.stage_detector import Rule
from rby1_resfit.safety.checks import Limits, Rejected, check


class _FakeModel:
    arms = np.arange(10, 24)

    def fk(self, q):
        T = np.eye(4, dtype=np.float64)
        return T

    def target(self, q, action):
        q2 = q.copy()
        q2[self.arms] = action[:14]
        return q2

    def features(self, q, base, port, axes):
        return (
            np.zeros(6, dtype=np.float32),
            np.zeros((7, 3 + len(axes)), dtype=np.float32),
            np.eye(3, dtype=np.float32),
        )


class _FakePort:
    id = "cal-test"

    def error(self, T):
        return np.zeros(6, dtype=np.float64)


class _FakeEnv:
    is_mock = True
    allow_real = False

    def __init__(self, state):
        self._state = state.astype(np.float32)
        self._t = time.monotonic()

    def watchdog_active(self):
        return True

    def _obs(self):
        self._t += 0.001
        q = np.zeros(26, dtype=np.float64)
        q[10:24] = self._state[:14]
        imgs = {k: np.zeros((16, 16, 3), dtype=np.uint8) for k in ("front", "left", "right")}
        return Observation(
            state=self._state.copy(),
            images=imgs,
            q=q,
            torque=np.zeros(26, dtype=np.float64),
            gravity=np.zeros(26, dtype=np.float64),
            current=np.zeros(26, dtype=np.float64),
            timestamp=self._t,
        )

    def observe(self):
        return self._obs()

    def step(self, command):
        clipped = command.copy()
        clipped[14:] = np.clip(clipped[14:], 0.0, 1.0)
        self._state = clipped.astype(np.float32)
        return clipped, self._obs(), "success"

    def stop(self):
        pass


class _ZeroLearner:
    updates = 0
    config = SimpleNamespace(rotation_axes=(), scale=(0.003, 0.003, 0.003), clip_q=0.05)


class TestA03GripperOvershootFromPi05(unittest.TestCase):
    def test_slight_gripper_overshoot_from_pi05_not_rejected(self):
        state = np.zeros(16, dtype=np.float32)
        state[14] = 1.0  # 오른손 열림
        state[15] = 0.0  # 왼손 닫힘

        def infer_with_gripper_overshoot(s, imgs, prompt):
            chunk = np.tile(s, (40, 1)).astype(np.float32)
            chunk[:, 14] = 1.005   # 연속 flow-matching 모델의 미세 상한 초과
            chunk[:, 15] = -0.005  # 연속 flow-matching 모델의 미세 하한 초과
            return chunk

        env = _FakeEnv(state)
        policy = ChunkPolicy(infer_with_gripper_overshoot, "test prompt")
        # 실제 safety.checks.Limits 기본값 또는 safety.yaml 기준 한계 사용
        from pathlib import Path
        from rby1_resfit.safety.config import load_safety

        limits = Limits() if callable(Limits) else load_safety(Path("rby1_resfit/configs/safety.yaml")).limits
        try:
            ep = collect(
                env,
                policy,
                _ZeroLearner(),
                _FakeModel(),
                _FakePort(),
                limits,
                mode="base_only",
                rng=np.random.default_rng(0),
                episode_id="ep_gripper_overshoot",
                checkpoint_id="ckpt-test",
                max_steps=5,
                rule=Rule(n_on=1),
                real=False,
            )
        except Rejected as exc:
            self.fail(f"Slight π0.5 gripper overshoot (-0.005 / 1.005) raised Rejected: {exc}")
        self.assertIsNotNone(ep)
        self.assertNotEqual(ep.failure_code, "F8", "Slight π0.5 gripper overshoot caused spurious F8")
```

### A-04: 타임아웃(`F7`, `truncated=True`) 종료 시 `ep.base[-1]` stale 재사용 및 `Replay` 부트스트랩 검증

- **기대 결과**:
  1. `test_timeout_f7_terminal_base_is_stale`에서 `ep.base[-1]`이 `obs_T`에 해당하는 `chunk[max_steps]`가 아니라 이전 스텝 `chunk[max_steps - 1]`과 같아 `assertFalse`가 실패하면 stale placeholder 결함 재현됨.
  2. `test_replay_bootstraps_on_truncated_f7`에서 `batch["discount"]`(또는 해당 discount 필드)가 `> 0`이면서 `next_base`로 stale `ep.base[-1]`을 참조하면 P0 학습 오염 확정, 반대로 `discount == 0`이면 타임아웃 종단 편향(영역 E)으로 확인됨.

```python
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from rby1_resfit.executor.episode_runner import Observation, collect
from rby1_resfit.executor.pi05_client import ChunkPolicy
from rby1_resfit.executor.stage_detector import Rule
from rby1_resfit.rl.replay import Replay


class _FakeModel:
    arms = np.arange(10, 24)

    def fk(self, q):
        return np.eye(4, dtype=np.float64)

    def features(self, q, base, port, axes):
        return (
            np.zeros(6, dtype=np.float32),
            np.zeros((7, 3 + len(axes)), dtype=np.float32),
            np.eye(3, dtype=np.float32),
        )


class _FakePort:
    id = "cal-test"

    def error(self, T):
        return np.zeros(6, dtype=np.float64)


class _TimeoutEnv:
    is_mock = True
    allow_real = False

    def __init__(self, state):
        self._state = state.astype(np.float32)
        self._t = time.monotonic()

    def watchdog_active(self):
        return True

    def _obs(self):
        self._t += 0.001
        q = np.zeros(26, dtype=np.float64)
        q[10:24] = self._state[:14]
        imgs = {k: np.zeros((16, 16, 3), dtype=np.uint8) for k in ("front", "left", "right")}
        return Observation(
            state=self._state.copy(),
            images=imgs,
            q=q,
            torque=np.zeros(26, dtype=np.float64),
            gravity=np.zeros(26, dtype=np.float64),
            current=np.zeros(26, dtype=np.float64),
            timestamp=self._t,
        )

    def observe(self):
        return self._obs()

    def step(self, command):
        self._state = command.astype(np.float32)
        return command.copy(), self._obs(), ""

    def stop(self):
        pass


class _ZeroLearner:
    updates = 0
    config = SimpleNamespace(rotation_axes=(), scale=(0.003, 0.003, 0.003), clip_q=0.05)


class TestA04TimeoutF7TerminalBase(unittest.TestCase):
    def test_timeout_f7_terminal_base_matches_step_T_not_step_T_minus_1(self):
        state = np.zeros(16, dtype=np.float32)
        state[14] = 1.0  # 오른손 열림
        state[15] = 0.0  # 왼손 닫힘

        # 각 스텝 k마다 서로 다른 base[7] 값을 반환하는 chunk (k=0..39)
        def infer(s, imgs, prompt):
            chunk = np.tile(s, (40, 1)).astype(np.float32)
            chunk[:, 7] = np.arange(40, dtype=np.float32) * 0.001
            return chunk

        max_steps = 5  # PREFIX(20)보다 작아 chunk[5]가 이미 캐시돼 있음
        policy = ChunkPolicy(infer, "test prompt")
        limits = SimpleNamespace(max_pause=5.0, max_age=5.0)
        with patch("rby1_resfit.executor.episode_runner.check", return_value=None):
            ep = collect(
                _TimeoutEnv(state),
                policy,
                _ZeroLearner(),
                _FakeModel(),
                _FakePort(),
                limits,
                mode="base_only",
                rng=np.random.default_rng(0),
                episode_id="ep_timeout_f7",
                checkpoint_id="ckpt-test",
                max_steps=max_steps,
                rule=Rule(n_on=1),
                real=False,
            )

        self.assertEqual(ep.failure_code, "F7")
        self.assertFalse(ep.terminated)
        self.assertTrue(ep.truncated)
        # 결함: ep.base[-1]이 step 5의 base(0.005)가 아니라 step 4의 stale base(0.004)임
        self.assertAlmostEqual(
            float(ep.base[-1, 7]),
            0.005,
            places=6,
            msg=f"F7 terminal base[-1] reused stale step T-1 base ({ep.base[-1, 7]} instead of 0.005)",
        )

        # Replay가 truncated=True 에피소드의 마지막 전이에서 부트스트랩(discount > 0)하는지 동시 확인
        buf = Replay()
        buf.add(ep)
        batch = buf.sample(batch_size=max_steps, n_step=1, gamma=0.99, rng=np.random.default_rng(0))
        # 마지막 전이에서 discount > 0이면 위 stale ep.base[-1]이 곧바로 target Q 부트스트랩에 사용됨
        if "discount" in batch:
            self.assertTrue(
                np.all(np.asarray(batch["discount"]) > 0),
                "Replay zeroed discount on truncated=True (F7) episode instead of bootstrapping",
            )
```

### A-06: `HoldRby1._send_joint_action`의 첫 명령(또는 `restart_ramp` 직후) 저속 램프 적용 여부

- **기대 결과**: `test_hold_rby1_first_step_has_inflated_minimum_time_vs_steady_state`에서 첫 명령의 `minimum_time`이 정상 30 Hz 스텝(`1/30 s`)보다 현저히 크고, `cancel()` 이후에는 리셋되지 않아 1회차 에피소드만 다른 동역학으로 동작함이 확인되면 결함 재현됨.

```python
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
from lerobot_robot_rby1.constants import GRIPPER_NAMES, LEFT_ARM_NAMES, RIGHT_ARM_NAMES

from rby1_resfit.robot.hold_rby1 import HoldRby1


class TestA06HoldRby1StartupRamp(unittest.TestCase):
    def test_hold_rby1_first_step_not_slowed_by_startup_ramp(self):
        robot = HoldRby1.__new__(HoldRby1)
        robot.hold_time = 1.0
        robot._action_start_time = None
        robot._config = SimpleNamespace(acceleration_limit_scale=1.0)
        robot._model = SimpleNamespace(
            right_arm_idx=np.arange(10, 17),
            left_arm_idx=np.arange(17, 24),
        )
        robot._max_qdot = np.ones(26)
        robot._max_qddot = np.ones(26)

        sent_min_times = []

        def fake_send_arms(rby, right, left, minimum_time, hold):
            sent_min_times.append(float(minimum_time))

        robot._send_arms = fake_send_arms
        action = {k: 0.0 for k in (RIGHT_ARM_NAMES + LEFT_ARM_NAMES + GRIPPER_NAMES)}

        # 에피소드 1 첫 스텝
        robot._send_joint_action(MagicMock(), action)
        first_min_time = sent_min_times[-1]

        # 램프 종료 이후(예: 10초 경과 시뮬레이션) 정상 스텝
        robot._action_start_time = time.monotonic() - 10.0
        robot._send_joint_action(MagicMock(), action)
        steady_min_time = sent_min_times[-1]

        # 에피소드 1 시작과 이후 에피소드의 minimum_time이 크게 다르면 1회차 동역학 편향/추종 지연 발생
        self.assertAlmostEqual(
            first_min_time,
            steady_min_time,
            delta=0.05,
            msg=f"First episode step uses startup ramp minimum_time={first_min_time:.3f}s vs steady={steady_min_time:.3f}s",
        )
```

### A-08: `_validate`의 엄격한 그리퍼 `[0, 1]` 범위 검사와 실기 미세 오차 처리

- **기대 결과**: `test_validate_accepts_tiny_gripper_encoder_drift`에서 `ValueError("Invalid gripper state")`가 발생하고, `test_rby1_get_observation_clips_gripper_telemetry`에서 `Rby1`이 클리핑 없이 `[0, 1]` 밖 값을 반환하면 결함 재현됨.

```python
import time
import unittest

import numpy as np

from rby1_resfit.executor.episode_runner import Observation, _validate


class _FakeModel:
    arms = np.arange(10, 24)


class TestA08GripperTelemetryBounds(unittest.TestCase):
    def test_validate_handles_tiny_gripper_encoder_drift(self):
        state = np.zeros(16, dtype=np.float32)
        state[14] = 1.0005   # 열림 끝단 엔코더 미세 초과
        state[15] = -0.0005  # 커넥터 파지 시 닫힘 끝단 미세 음수 오차
        obs = Observation(
            state=state,
            images={k: np.zeros((16, 16, 3), dtype=np.uint8) for k in ("front", "left", "right")},
            q=np.zeros(26, dtype=np.float64),
            torque=np.zeros(26, dtype=np.float64),
            gravity=np.zeros(26, dtype=np.float64),
            current=np.zeros(26, dtype=np.float64),
            timestamp=time.monotonic(),
        )
        # 미세 센서 오차(-0.0005, 1.0005)로 ValueError가 발생하면 실기에서 오탐 중단 위험
        _validate(obs, _FakeModel())
```

### A-09: 이미 비활성인 제어기에서 `HoldRby1.cancel()` 호출 시 `finally` 예외 마스킹 여부

- **기대 결과**: `test_collect_preserves_original_rejection_when_cancel_control_returns_false`에서 원래의 `Rejected("alignment start condition")` 대신 `SystemFault("SDK did not confirm control cancellation")`이 올라오면 결함 재현됨.

```python
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from rby1_resfit.executor.episode_runner import Observation, collect
from rby1_resfit.executor.pi05_client import ChunkPolicy
from rby1_resfit.executor.stage_detector import Rule
from rby1_resfit.robot.hold_rby1 import HoldRby1
from rby1_resfit.safety.checks import Rejected, SystemFault


class _FakeModel:
    arms = np.arange(10, 24)

    def fk(self, q):
        return np.eye(4, dtype=np.float64)


class _FakePort:
    id = "cal-test"

    def error(self, T):
        # 포트에서 멀리 떨어져 alignment start condition 불만족 유도
        return np.array([1.0, 1.0, 1.0, 0.0, 0.0, 0.0], dtype=np.float64)


class _EnvUsingHoldCancel:
    is_mock = True
    allow_real = False

    def __init__(self, hold_robot):
        self._hold = hold_robot
        self._t = time.monotonic()

    def watchdog_active(self):
        return True

    def observe(self):
        self._t += 0.001
        return Observation(
            state=np.zeros(16, dtype=np.float32),
            images={k: np.zeros((16, 16, 3), dtype=np.uint8) for k in ("front", "left", "right")},
            q=np.zeros(26, dtype=np.float64),
            torque=np.zeros(26, dtype=np.float64),
            gravity=np.zeros(26, dtype=np.float64),
            current=np.zeros(26, dtype=np.float64),
            timestamp=self._t,
        )

    def step(self, command):
        raise AssertionError("should not reach step")

    def stop(self):
        self._hold.cancel()


class _ZeroLearner:
    updates = 0
    config = SimpleNamespace(rotation_axes=(), scale=(0.003, 0.003, 0.003), clip_q=0.05)


class TestA09CancelOnIdleMasksException(unittest.TestCase):
    def test_collect_preserves_original_rejection_when_cancel_control_returns_false(self):
        hold = HoldRby1.__new__(HoldRby1)
        hold._stream = None
        hold._robot = MagicMock()
        # 제어기가 이미 idle 상태일 때 cancel_control()이 False를 반환하는 경우 시뮬레이션
        hold._robot.cancel_control.return_value = False

        env = _EnvUsingHoldCancel(hold)
        policy = ChunkPolicy(lambda s, i, p: np.zeros((40, 16), np.float32), "test prompt")
        limits = SimpleNamespace(max_pause=5.0, max_age=5.0)

        with patch("rby1_resfit.executor.episode_runner.check", return_value=None):
            with self.assertRaises(Rejected) as ctx:
                collect(
                    env,
                    policy,
                    _ZeroLearner(),
                    _FakeModel(),
                    _FakePort(),
                    limits,
                    mode="base_only",
                    rng=np.random.default_rng(0),
                    episode_id="ep_idle_cancel",
                    checkpoint_id="ckpt-test",
                    max_steps=5,
                    rule=Rule(n_on=1),
                    real=False,
                )
        # SystemFault가 Rejected의 하위 클래스이므로 정확히 SystemFault가 아님을 확인
        self.assertNotIsInstance(
            ctx.exception,
            SystemFault,
            "HoldRby1.cancel() in finally masked Rejected('alignment start condition') with SystemFault",
        )
```

