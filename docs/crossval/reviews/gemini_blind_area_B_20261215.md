---
reviewer: gemini (gemini-4-neon-high, agy)
type: blind
tag: area_B
date: 20261215
inputs: [docs/crossval/CODEMAP.md docs/crossval/reviews/_inputs/rby1_resfit/rl/learner.py docs/crossval/reviews/_inputs/rby1_resfit/executor/kinematics.py docs/crossval/reviews/_inputs/rby1_resfit/executor/episode_runner.py docs/crossval/reviews/_inputs/rby1_resfit/safety/checks.py docs/crossval/reviews/_inputs/rby1_resfit/configs/rl.yaml docs/crossval/reviews/_inputs/rby1_resfit/configs/safety.yaml docs/crossval/reviews/_prompts/ref/resfit_residual_env_wrapper.txt docs/crossval/reviews/_prompts/ref/resfit_paper_excerpt.txt]
---

# Pass 1 교차검증 보고서 — 영역 B: Residual 합성

## 1. 요약

- **심각도별 지적 개수**: **P0: 2건**, **P1: 3건**, **P2: 4건**, **P3: 1건** (총 10건)
- **실로봇 RL 진입 가능 여부**: **불가** — `_normalize_action`의 `[-1, 1]` 클립이 시연 경계 밖에서 actor 그래디언트를 소실시키고 critic 입력을 앨리어싱하며(`B-01`), `episode_runner.py`가 첫 명령 이후의 `zero_required`·`invalid residual` 위반을 중단하지 않고 정상 F8 에피소드로 삼키는(`B-02`) P0 결함이 남아 있다.

## 2. 지적 표

| ID | 심각도 | 영역 | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| B-01 | P0 | B | `rby1_resfit/rl/learner.py:292-293`, `127-134`, `316`, `353-354`, `398` | 학습 경로의 `_normalize_action`이 오프라인 시연 min/max 밖 명령을 `[-1, 1]`로 강제 클립해 실행(`compose_action`)과 불일치하며, 경계 밖에서 actor 그래디언트 소실 및 critic 행동 앨리어싱을 유발함 | `Statistics.fit`(`learner.py:127-134`)은 오프라인 시연의 `min`/`max`를 정확히 `±1`에 매핑한다. 실행(`act`→`compose_action`, `learner.py:150, 343`)은 시연 범위로 클립하지 않지만, 학습(`_policy_action`:354, critic 입력:398, `_features`:316)은 `_normalize_action`의 `.clamp(-1, 1)`을 거친다. 삽입 끝단·시작 자세 편차·`over_insertion`에서 `base+dq`가 시연 범위를 넘으면 `∂left/∂dq = 0`이 되어 학습 신호가 죽고, 경계 밖 F8 실패 행동과 경계값이 critic에서 동일한 `±1`로 뭉개진다. 공식 ResFiT(`resfit_residual_env_wrapper.txt:134-139`)은 `base_naction + residual_naction`을 `[-1, 1]`로 재클립하지 않는다. | `[정적 확인]` | `_normalize_action`(`learner.py:293`)에서 `.clamp(-1, 1)`을 제거한다(관절 명령은 이미 `clip_q`와 URDF 한계로 유계). 필요 시 시연 분포 밖 보호는 `±1`이 아닌 도달 가능 범위를 넘는 넓은 값으로 둔다. |
| B-02 | P0 | B | `rby1_resfit/executor/episode_runner.py:217-227`, `305-310` | 첫 명령 전송 이후(`applied` 비어있지 않음) 발생한 `zero_required` 위반과 `invalid residual`(오른팔·그리퍼 누출, `clip_q`/`limit` 초과)이 외곽 `except Rejected`에 잡혀 정상 F8 에피소드로 반환됨 | `episode_runner.py:217-227`은 0-보정 검사 실패(`Nonzero proposal in zero check`) 및 비수정 채널 변경·잔차 한계 초과(`invalid residual`) 시 `Rejected`를 던진다. 그러나 외곽 `except Rejected`(`305-310`)가 `applied`가 1개 이상이면 예외를 삼키고 `outcome = "F8"`로 유효한 `Episode`를 반환한다. 이는 물리 안전 정지(F8)가 아닌 불변식·단계 검증 위반이며, `zero` 단계 검증 우회나 결함 데이터의 버퍼 유입을 초래한다. | `[정적 확인]` | `episode_runner.py:218, 227`에서 `Rejected` 대신 `SystemFault`(또는 `RuntimeError`)를 발생시켜 어느 스텝에서든 정지 후 반드시 예외가 전파되게 한다. |
| B-03 | P1 | B | `rby1_resfit/executor/episode_runner.py:228-246`, `258-260`, `305-310`, `326-355` | 송신 전 안전 검사(`check()` 등)가 residual이 포함된 `proposal_t`를 거부해 F8로 종료할 때, 위반을 일으킨 `(s_t, proposal_t, dx_t)`가 기록되지 않고 직전의 정상 행동 `a_{t-1}`에 `reward=0, terminated=True`가 귀속됨 | 스텝 `t >= 1`에서 `check()`(`229-238`)가 `proposal`을 거부하면 `241-246`에서 `rows`/`applied`/`offsets` 추가(`258-260`) 없이 즉시 `outcome = "F8"`로 `break`한다. 주석(`148-149`)은 "너무 세게 미는 residual을 숨기지 않기 위해 F8을 기록한다"고 적었으나, 정작 한계를 넘긴 `proposal_t`는 리플레이 버퍼에 들어가지 않아 `Q(s_t, proposal_t)`가 낮아지지 않고, 정상 완료된 직전 행동 `a_{t-1}`의 Q값이 0으로 왜곡된다. | `[정적 확인]` | 송신 전 `obs` 자체가 아닌 `proposal_t`의 한계 위반으로 거부된 경우, 명령은 송신하지 않되 critic이 해당 residual을 억제할 수 있도록 위반 전이 `(s_t, base_t, proposal_t, dx_t, r=0, terminated=True)` 기록 정책을 분리 설계하거나(실송신 여부 별도 표기), 사양상 `a_{t-1}` 귀속이 의도라면 주석과 학습 영향 검토를 명시한다. |
| B-04 | P1 | B/C | `rby1_resfit/executor/episode_runner.py:324-340`, `rby1_resfit/rl/learner.py:372-379` | 타임아웃(`outcome == "F7"`, `terminated=False, truncated=True`) 에피소드의 마지막 행 `rows[-1]`에 `π_base(s_T)`가 아닌 직전 스텝의 stale `base_{T-1}`(및 그로 계산된 `jpinv`, `rotation`)이 저장됨. `rl/replay.py`가 `truncated=True`에서 `discount > 0`으로 부트스트랩하면 잘못된 TD 타깃이 계산됨 | `episode_runner.py:324-328`은 주석에서 `"At terminal discount=0, the last base is only a placeholder"`라고 가정하고 `obs.state`($s_T$)에 직전 루프의 `base`($a^{\text{base}}_{T-1}$)와 `model.features(obs.q, base, ...)`를 붙여 `rows[-1]`을 만든다. 반면 `339-340`은 F7에 `terminated=False, truncated=True`를 넣는다. `rl/replay.py`가 미첨부되어 F7 말단 `discount`가 `0`인지 `γ^k`인지 확인이 필요하다. `discount > 0`이면 `learner.py:375-379`의 `_target`이 stale `base_{T-1}`로 부트스트랩한다. | `[의심]` | 타임아웃 부트스트랩이 의도라면 F7 종료 후 명령 미송신 상태로 `s_T`에 대해 `policy.action`을 1회 추가 호출해 실제 `base_T`와 `features(obs.q, base_T)`를 `rows[-1]`에 저장한다. 반대로 F7을 `discount=0`으로 처리하는 것이 의도라면 `Replay`와 주석에 이를 일관되게 고정한다. |
| B-05 | P1 | B | `rby1_resfit/rl/learner.py:154-170`, `295-297`, `343`; `rby1_resfit/executor/episode_runner.py:217-221` | `compose_action`이 `float32` 배열을 반환해, `base`가 `float64`일 때 `dx_res = 0`이어도 `np.array_equal(proposal, base)` 및 비수정 채널 동등 검사가 실패할 위험이 있음 | `learner.py:295-297`의 `_tensor`가 `finite_array` 결과를 dtype 지정 없이 `float32` 네트워크에 넣는 점으로 보아 `replay.py`의 `finite_array`는 `float32`를 반환할 가능성이 높다. `compose_action`(`162-170`)은 `finite_array(base, ...)` 결과를 `command.numpy()`로 반환하므로 입력 `base`가 `float64`이면 출력이 `float32`로 잘린다. `episode_runner.py:217, 220-221`은 `np.array_equal`을 사용하므로 `float64` `base` 입력 시 `0.1(f32) != 0.1(f64)`로 모든 스텝이 거부된다(`pi05_client.py`·`replay.py` 미첨부). | `[의심]` | `compose_action`에서 입력 `base`의 dtype을 유지하고 비수정 채널(`:7`, `14:`)을 원본 `base`에서 직접 복사(또는 `episode_runner.py`에서 `base`를 명시적으로 `np.float32`로 고정)한다. |
| B-06 | P2 | B | `rby1_resfit/rl/learner.py:150` | `_compose`의 `dq.clamp(-clip_q, clip_q)`가 관절별(element-wise) 클립이라 한 관절만 포화돼도 `J @ dq_clamped`의 포트 좌표계 이동 방향이 왜곡됨 | `learner.py:150`은 각 관절 `dq_i`를 독립적으로 `[-clip_q, clip_q]`에 자른다. 특이점 근처나 지렛대가 짧은 손목 관절에서 한 축만 `0.02 rad`에 걸리면 순수 `+z` 삽입 명령에 측면(x/y) 성분이 섞여 벽면 접촉을 유발할 수 있고, 해당 관절의 actor 그래디언트만 선택적으로 0이 된다. | `[정적 확인]` | element-wise `clamp` 대신 L∞-노름 비례 축소(`scale = (clip_q / dq.abs().amax(-1, keepdim=True).clamp(min=1e-12)).clamp(max=1.0); dq = dq * scale`)를 사용해 `|dq_i| <= clip_q`를 보장하면서 포트 이동 방향을 보존한다. |
| B-07 | P2 | B | `rby1_resfit/rl/learner.py:37-38`, `348-351`; `rby1_resfit/configs/rl.yaml:14-15` | TD3 target policy smoothing의 `noise_clip = 1.5`가 정규화 단위 공간 `[-1, 1]`에서 `target_noise = 0.25`의 6σ에 해당해 `noise.clamp(-limit, limit)`가 사실상 무력화됨 | `learner.py:348-351`에서 `noise ~ N(0, 0.25^2)`를 `[-1.5, 1.5]`로 자르는데 `|noise| > 1.5` 확률은 약 `2e-9`이며 행동 반폭(`1.0`)보다 크다. 표준 TD3(`noise_clip ≈ 2~2.5σ`) 대비 과대 설정되어 꼬리 노이즈 절단이 작동하지 않는다. | `[정적 확인]` | `noise_clip`을 `0.5`(2σ, action scale의 50%) 수준으로 조정하고 단위 정의를 명확히 한다. |
| B-08 | P2 | B/D | `rby1_resfit/rl/learner.py:335-342`; `rby1_resfit/safety/checks.py:69-70`, `112-117`; `rby1_resfit/configs/safety.yaml:18-20` | `warmup`/`explore`의 30 Hz i.i.d. 백색 잡음이 스텝당 최대 `4.1 mm`(`0.124 m/s`) 점프를 만들어 `near-port speed`·`step` 안전 한계와 충돌할 위험이 큼 | `learner.py:335-342`는 매 30 Hz 스텝마다 독립적으로 `U(-0.5, 0.5)`(`warmup`) 또는 `N(0, 0.25^2)`(`explore`)를 샘플링한다. `action_scale=(0.002, 0.002, 0.003)` m에서 연속 스텝 차 `||dx_t - dx_{t-1}|| * 30`은 최대 `0.124 m/s`다. `safety.yaml:18-19`처럼 느린 삽입 구간 파일럿 기준(`p99 × 1.2`)으로 `port_speed_mps`/`step_rad`를 정하면 `warmup` 시도가 포트 진입 직후 대량 F8로 중단될 수 있다. | `[정적 확인]` | 파일럿 로그에서 `port_speed_mps`·`step_rad`를 확정할 때 `warmup_scale`·`exploration_noise`·`action_scale`의 최악 30 Hz 점프량을 함께 검증하고, 필요 시 `warmup_scale` 축소 또는 시간 상관 탐색 잡음을 검토한다. |
| B-09 | P2 | D/E | `rby1_resfit/safety/checks.py:101-111`; `rby1_resfit/executor/episode_runner.py:155`, `229`, `265`; `rby1_resfit/configs/safety.yaml:8`, `21-22` | `full_task=True` 실행의 게이트 비활성 구간(책상 집기·재파지)에도 정렬용 `left_min`/`left_max` 포트 작업공간 검사가 그대로 적용됨 | `episode_runner.py`는 `full_task=True`에서도 모든 스텝에 `check()`를 호출하며 `safety/checks.py:105-107`은 `left_min`/`left_max`를 무조건 검사한다. `safety.yaml`은 단일 파일이고 digest 변경 시 `dry`부터 단계 기록을 초기화(`safety.yaml:8`)하므로, 좁은 정렬 박스(±4 cm)와 전체 작업(책상→포트)을 동시에 만족시킬 수 없다. | `[정적 확인]` | `safety.yaml`에 전체 작업공간과 정렬 포트 작업공간을 분리 정의하고, `check()`에서 `gate.active`(또는 `not full_task`)일 때만 좁은 포트 박스를 추가 적용한다. |
| B-10 | P3 | B | `rby1_resfit/executor/kinematics.py:11`, `118-121` | 회전 residual 활성화 시 병진 자코비안(`m/rad`)과 회전 자코비안(`rad/rad`)에 동일한 스칼라 감쇠 `DAMPING = 0.01`을 적용함 | `kinematics.py:119-120`은 선속도 블록 `R.T @ J[3:]`과 각속도 블록 `(R.T @ J[:3])[rotation_axes]`를 쌓은 행렬에 `DAMPING**2 * np.eye(len(stacked))`를 더한다. 기본(회전 off)에서는 미사용이나, 회전 on 시 물리 단위가 다른 두 블록의 특이점 감쇠 비율이 불균형할 수 있다. | `[정적 확인]` | 회전 residual 활성화 시 병진·회전 감쇠 계수를 분리(`diag([λ_t^2]*3 + [λ_r^2]*k)`)한다. |

## 3. Pass 2 결과

해당 없음

## 4. 사양 재검토

없음 (사용자 확정 사양 자체의 안전 결함은 첨부 범위에서 발견되지 않음).

## 5. 커버리지 표

| 체크리스트 항목 (영역 B) | 확인 여부 | 방법 및 판정 |
|---|---|---|
| 실행·actor 학습·target 계산의 합성 함수 공유 여부 | 확인함 | 정적 읽기 (`rl/learner.py:139-170, 343, 353, 376, 421`). 3경로 모두 `_compose`를 공유하나, 학습 경로에만 `_normalize_action`의 `.clamp(-1, 1)`이 추가됨(**B-01**), `float64` `base` 입력 시 dtype 불일치 의심(**B-05**). |
| `J⁺` 평가 지점(`q_base` vs 현재 `q`), damping, 특이점 거동 | 확인함 | 정적 읽기 (`executor/kinematics.py:11, 86-123`, `rl/learner.py:147-170`). `J`·`R`은 `q_base = target(measured, base)`에서 평가(타당), `pose_error`는 `measured`에서 평가(타당), `DAMPING=0.01` 및 비유한값 검사 확인. element-wise `clip_q`의 방향 왜곡(**B-06**) 및 회전 on 시 감쇠 단위 혼재(**B-10**) 지적. 단, `rby1-sdk`의 `compute_body_jacobian` 행/인자 규약은 미첨부로 미확인. |
| 포트 좌표계 회전 `R`의 방향(포트→베이스 vs 베이스→포트) | 확인함, 문제 없음 (SDK 규약 전제) | 정적 읽기 (`executor/kinematics.py:29-52, 114, 118-122, 138-144`, `rl/learner.py:147-149`). `port.axes`=${}^B R_P$, `pose[:3,:3]`=${}^B R_E$, `R = pose[:3,:3].T @ port.axes`=${}^E R_P$로 포트→EE 변환이 맞으며, 회전 on 분기(`R.T @ J`, `solved[:, :3] @ R.T`)와 `Port.error`의 회전 벡터 부호도 일관됨. |
| 클립 위치(합성 전/후), 안전 모듈 이중 클립 및 학습 신호 왜곡 | 확인함 | 정적 읽기 (`rl/learner.py:150, 292-293, 342, 348-354`, `safety/checks.py:59-117`, `executor/episode_runner.py:217-246`). `safety/checks.py`는 클립 없이 거부만 수행. 반면 `_normalize_action`의 `.clamp(-1, 1)`이 시연 경계에서 학습 신호를 왜곡(**B-01**), `noise_clip=1.5` 무력화(**B-07**), 송신 전 F8 거부 시 위반 행동 미기록(**B-03**), i.i.d. 탐색 점프와 속도 한계 충돌(**B-08**) 지적. |
| 오른팔·그리퍼·토르소·헤드 residual 누출 경로 | 부분 확인 | 정적 읽기 (`rl/learner.py:16, 147-151`, `executor/kinematics.py:78-89, 98, 117`, `executor/episode_runner.py:220-221`). `_compose`와 `ModelM`에서는 왼팔(`7:14`, SDK `17:24`)만 수정. 단, `episode_runner.py:227`의 누출 검사가 `t >= 1`에서 F8로 삼켜지는 결함(**B-02**) 발견. 실제 로봇 송신 어댑터(`rby1_env.py`, `hold_rby1.py`)는 미첨부로 미확인. |
| 회전 플래그 off 시 회전 성분 정확히 0 여부 | 확인함, 문제 없음 | 정적 읽기 (`configs/rl.yaml:21-22`, `configs/safety.yaml:43-44`, `rl/learner.py:43-44, 78, 148`, `executor/kinematics.py:111-115`). 기본 `rotation_axes=()`에서 출력 차원 3(병진 전용), 7×3 병진 `J⁺` 사용, `_compose` 회전 분기 미실행. |
| 출력층 0 초기화 → 학습 전 `base`와 비트 단위 일치 | 부분 확인 | 정적 읽기 (`rl/learner.py:271-272, 338-343`, `executor/episode_runner.py:217-218`). `actor[-1]` 가중치·편향 0 초기화로 `dx=0` 보장. 단, `base`가 `float64`일 때 다운캐스트 불일치 의심(**B-05**), `zero_required` 실패가 `t >= 1`에서 F8로 삼켜지는 결함(**B-02**) 발견. |

## 6. 확인하지 못한 것과 이유

- **`rby1_resfit/rl/replay.py`** (미첨부): `finite_array`의 반환 dtype(`B-05` 확정 필요), `Episode` 검증 로직(`check_rotation` 호출 여부), `Replay`가 `F7`(`terminated=False, truncated=True`)에서 `discount`를 `0`으로 두는지 `γ^k`로 부트스트랩하는지(`B-04` 확정 필요).
- **`rby1_resfit/executor/pi05_client.py` 및 `rby1-openpi`** (미첨부): §2 사양상 π0.5 행동의 관절은 delta인데 `rby1_resfit` 전체(`kinematics.py:88`, `safety/checks.py:67`, `learner.py:267`)는 `base`를 절대 관절각으로 취급함. `pi05_client.py` 또는 openpi 출력 변환이 delta→absolute 변환을 수행하는지, 반환 dtype이 `float32`인지 `float64`인지, 온라인 chunk 위상이 `precompute_base_actions.py`와 정확히 일치하는지 미확인.
- **`rby1-sdk` (`compute_body_jacobian`, `compute_transformation`, 토크/중력 부호)** (미첨부): `compute_body_jacobian(state, 0, 1)`의 행 순서가 `[angular(0:3); linear(3:6)]`인지, 인자 순서 `(0, 1)`이 `base→ee_left`인지, `obs.torque - obs.gravity`의 부호 규약이 맞는지 미확인.
- **`rby1_resfit/executor/rby1_env.py`, `robot/hold_rby1.py`, `executor/robot_run.py`, `executor/session.py`, `executor/stage_detector.py`** (미첨부): `Rby1Env.step()` 내부에서 `proposal`을 추가 클립하는지 여부(이중 클립 확인), 토르소·헤드 미구동 보장 여부, `robot_run.py`가 `zero` 단계에서 F8 반환 시도를 어떻게 처리하는지(`B-02` 파급 범위), `base_only` 모드에서 전달되는 더미 `learner` 객체 구현, `StageDetector`가 게이트 해제 시 항상 `gate.failure`를 세팅하는지 미확인.

## 7. 재현 테스트 코드

### B-04 재현 테스트 (`F7` 타임아웃의 stale `base[-1]` 및 `Replay` 부트스트랩 `discount` 확인)

```python
import inspect
import unittest
import numpy as np

from rby1_resfit.rl.replay import Episode, Replay


class TestB04TimeoutBootstrapTarget(unittest.TestCase):
    def _make_timeout_episode(self):
        """episode_runner.py:326-355가 F7(timeout) 종료 시 생성하는 구조 그대로 구성."""
        t = 4
        states = np.zeros((t + 1, 16), dtype=np.float32)
        states[:, 14] = 0.9
        states[:, 15] = 0.1
        # 각 스텝마다 서로 다른 base 행동, 단 마지막 행(t)은 episode_runner.py:327처럼
        # 직전 스텝(t-1)의 stale base가 placeholder로 들어간 상태.
        bases = np.stack(
            [np.full(16, 0.1 * (i + 1), dtype=np.float32) for i in range(t)]
            + [np.full(16, 0.1 * t, dtype=np.float32)]
        )
        applied = bases[:-1].copy()
        reward = np.zeros(t, dtype=np.float32)
        images = np.zeros((t + 1, 3, 84, 84), dtype=np.uint8)
        poses = np.zeros((t + 1, 6), dtype=np.float32)
        inverses = np.zeros((t + 1, 7, 3), dtype=np.float32)
        rotations = np.broadcast_to(np.eye(3, dtype=np.float32), (t + 1, 3, 3)).copy()
        dx_res = np.zeros((t, 3), dtype=np.float32)
        chunks = np.zeros(t, dtype=np.int64)
        return Episode(
            states,
            bases,
            applied,
            reward,
            False,  # outcome != "F7" -> terminated=False
            True,   # outcome == "F7" -> truncated=True
            images,
            poses,
            inverses,
            rotations,
            "ckpt_test",
            "ep_timeout",
            weights_version=0,
            dx_res=dx_res,
            chunk_idx=chunks,
            source="online",
            failure_code="F7",
            calibration_id="cal_test",
        )

    def test_f7_timeout_does_not_bootstrap_on_stale_placeholder_base(self):
        ep = self._make_timeout_episode()
        # Replay 생성자 인자 확인 후 인스턴스화
        sig = inspect.signature(Replay.__init__)
        kwargs = {}
        for name in sig.parameters:
            if name == "self":
                continue
            if name == "capacity":
                kwargs[name] = 64
            elif name == "n_step":
                kwargs[name] = 3
            elif name == "gamma":
                kwargs[name] = 0.995
            elif name == "width":
                kwargs[name] = 3
        buf = Replay(**kwargs)
        # Replay 적재 메서드(add / append 등) 호출
        add_fn = getattr(buf, "add", None) or getattr(buf, "append", None)
        self.assertIsNotNone(add_fn, "Replay에 add/append 메서드가 필요합니다")
        add_fn(ep)

        # 마지막 전이(또는 전체 샘플)를 꺼내 truncated 말단 전이의 discount 확인
        rng = np.random.default_rng(0)
        batch = buf.sample(len(buf), rng)
        # 마지막 상태(s_T)로 전이하는 항목들 중 discount > 0인 것이 있으면
        # episode_runner.py:326-328이 넣은 stale placeholder base(ep.base[-1] == ep.base[-2])로
        # 부트스트랩하게 되어 B-04 결함이 재현된다.
        stale_placeholder = np.allclose(ep.base[-1], ep.base[-2])
        self.assertTrue(stale_placeholder)
        # 기대 결과:
        # 1) episode_runner.py:324 주석("At terminal discount=0")대로라면
        #    F7 말단(s_T 도달) 전이의 discount는 0이어야 한다.
        # 2) 아래 assert가 실패하면(discount > 0), 실제로 stale placeholder base로
        #    TD target을 부트스트랩하는 결함(B-04)이 재현된 것이다.
        at_final_state = np.all(np.isclose(batch["next_base"], ep.base[-1]), axis=1)
        self.assertTrue(np.any(at_final_state), "말단 전이가 배치에 포함되어야 합니다")
        self.assertTrue(
            np.all(batch["discount"][at_final_state] == 0.0),
            f"F7 타임아웃이 stale base[-1]에서 discount={batch['discount'][at_final_state]}로 부트스트랩함",
        )
```

- **기대 결과**: 마지막 `self.assertTrue(np.all(batch["discount"][at_final_state] == 0.0), ...)`가 실패하면 `Replay`가 `truncated=True`에서 `discount > 0`으로 부트스트랩하고 있으며, 이때 `episode_runner.py:326-328`이 기록한 stale placeholder `base_{T-1}`이 그대로 TD 타깃 계산에 들어가므로 **B-04 결함 확정**이다. 반대로 통과(`discount == 0`)한다면 타임아웃을 실패 종료로 다루는 설계이므로 `truncated` 처리 의도만 문서화하면 된다.

### B-05 재현 테스트 (`float64` `base` 입력 시 `compose_action`의 `dx=0` 비일치 확인)

```python
import unittest
import numpy as np

from rby1_resfit.rl.learner import compose_action


class TestB05ComposeActionDtypeMismatch(unittest.TestCase):
    def test_zero_residual_preserves_float64_base_exact_equality(self):
        # 0.1 등 float32로 정확히 표현되지 않는 float64 base 행동
        base_f64 = np.linspace(-0.3, 0.3, 16, dtype=np.float64)
        jpinv = np.zeros((7, 3), dtype=np.float32)
        rotation = np.eye(3, dtype=np.float32)
        dx_zero = np.zeros(3, dtype=np.float32)

        proposal = compose_action(base_f64, jpinv, rotation, dx_zero, clip_q=0.02)

        # episode_runner.py:217, 220-221과 동일한 검사.
        # 아래 assert 중 하나라도 실패하면 float64 base 입력 시 zero_required 및
        # 비수정 채널 검사(episode_runner.py:217-227)가 거부되는 B-05 결함이 재현된다.
        self.assertTrue(
            np.array_equal(proposal, base_f64),
            f"dx=0인데 proposal(dtype={proposal.dtype}) != base(dtype={base_f64.dtype}); "
            f"max_diff={np.max(np.abs(proposal - base_f64))}",
        )
        self.assertTrue(np.array_equal(proposal[:7], base_f64[:7]))
        self.assertTrue(np.array_equal(proposal[14:], base_f64[14:]))
```

- **기대 결과**: `self.assertTrue(np.array_equal(proposal, base_f64), ...)`가 실패하면 `compose_action`이 `float64` `base`를 `float32`로 다운캐스트해 `dx=0`에서도 `episode_runner.py:217-221`의 `np.array_equal` 검사를 깨뜨리는 **B-05 결함 확정**이다. (추가로 `pi05_client.py`가 실제로 `float64`를 반환하는지 여부도 함께 확인 필요.)

