---
reviewer: gemini (gemini-4-neon-high, agy)
type: blind
tag: area_D
date: 20261215
inputs: [docs/crossval/CODEMAP.md docs/crossval/reviews/_inputs/rby1_resfit/data/precompute_base_actions.py docs/crossval/reviews/_inputs/rby1_resfit/rl/replay.py docs/crossval/reviews/_inputs/rby1_resfit/rl/train.py docs/crossval/reviews/_inputs/rby1_resfit/data/qa_episodes.py docs/crossval/reviews/_inputs/rby1_resfit/executor/pi05_client.py docs/crossval/reviews/_inputs/rby1_resfit/executor/stage_detector.py docs/crossval/reviews/_inputs/rby1_resfit/executor/episode_runner.py docs/crossval/reviews/_inputs/rby1_resfit/executor/session.py]
---

# Pass 1 블라인드 교차검증 보고서 — 영역 D (시연 버퍼)

## 1. 요약

- **심각도별 지적 개수**: **P0 2건**, **P1 4건**, **P2 3건**, **P3 0건** (총 9건)
- **실로봇 RL 진입 가능 여부**: **불가 (수정 후 진입)** — `episode_runner.py`에서 `zero` 검증 실패·비정상 residual(`invalid residual`)이 `t >= 1`에서 중단 대신 `F8` 학습 데이터로 삼켜지고 `NaN`이 우회되는 결함(`D-04`), 혼합 지시문 v3 데이터셋에서 `task_index != 0` 시연이 전량 탈락하는 결함(`D-05`), 그리고 시연-온라인 간 정렬 시작 경계·chunk 위상·게이트 규칙 불일치(`D-01`, `D-03`, `D-06`)를 수정하기 전에는 실로봇 학습 및 파이프라인 진입이 안전하지 않다.

---

## 2. 지적 표

| ID | 심각도 | 영역 | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| D-01 | P1 | D | `rby1_resfit/data/precompute_base_actions.py:29-45`, `102-109` | `full` 시연의 정렬 슬라이싱과 `ChunkPolicy` 시작이 자동 게이트 `boundary`가 아니라 수동 키 입력 `start` 기준이다. `build()`는 `\|boundary - start\| <= 15`(0.5초, chunk 길이 `k=20`의 75%)를 경고 없이 허용하고, `meta["note"]`가 비어 있지 않으면 임의의 오차도 통과시킨다. `start < boundary`이면 정렬 조건 미충족(재파지 미완료·포트 원거리) 프레임이 시연 버퍼에 혼입되고 온라인 `full_task`(`episode_runner.py:164-166`)의 `boundary` 기준 `policy.reset()`과 chunk 위상이 어긋난다. 또한 40줄 단락 평가(`if boundary is None and gate.update(...)`)로 인해 `boundary` 이후에는 게이트 이탈(`F2`/`F4`)을 전혀 검사하지 않는다. | `precompute_base_actions.py:29-45`, `102-109`; `episode_runner.py:157-169`; `session.py:135-136` | `[정적 확인]` | `full` 시연의 버퍼 슬라이싱·`ChunkPolicy` 시작을 `boundary`(또는 최소 `max(start, boundary)`)에 맞춰 비정렬 프레임 유입과 위상 편차를 막고, `note` 존재 시에도 오차 상한을 둔다. `boundary` 이후에도 게이트 상태를 추적해 비정상 이탈 여부를 검수한다. |
| D-02 | P1 | D/E | `rby1_resfit/rl/replay.py:62`, `258-259`; `rby1_resfit/executor/episode_runner.py:324-328`, `339-340` | `Episode`는 타임아웃(`F7`)을 `terminated=False, truncated=True`로 구분해 저장하지만, `Replay.sample`은 두 플래그를 읽지 않고 `end == len(ep)`이면 무조건 `discount = 0.0`을 준다. 관측에 경과 시간 `t`가 없으므로 타임아웃 말단 `n_step` 전이의 타깃을 `0`으로 강제하는 비마르코프 편향이 생긴다. 동시에 `episode_runner.py:326-328`은 말단 프레임 `T`에서 π0.5 추론을 생략하고 `base[T-1]`을 placeholder로 재사용해 `model.features`를 계산하므로, 부트스트랩을 켤 경우 잘못된 `next_base`·`next_jpinv`가 critic 타깃에 들어가는 결합 문제가 있다. | `rl/replay.py:62`, `69-70`, `258-259`; `executor/episode_runner.py:324-328`, `339-340` | `[의심]` | ResFiT/RLPD 원 논문·공식 코드 기준에서 타임아웃 시 부트스트랩이 의도라면: (1) `Replay.sample`에서 `ep.terminated`일 때만 `discount = 0.0`, `ep.truncated`일 때는 `self.gamma**steps` 사용, (2) `F7` 종료 시 말단 `obs`에 대해 `policy.action`을 1회 실행해 실제 `base[T]`·`features` 저장. 반대로 정체 방지를 위해 `discount=0.0`을 의도했다면 설계 근거를 명시하고 `truncated`의 역할을 정리한다. |
| D-03 | P1 | D/F | `rby1_resfit/data/precompute_base_actions.py:126`, `148`, `153-157`; `rby1_resfit/executor/session.py:49`, `74-83`, `96` | (1) `precompute_base_actions.py` CLI에서 `--safety`가 선택 인자여서 생략 시 `safety.yaml` 대신 하드코딩 기본값 `Rule()`(`empty=None` 등)로 `boundary`를 판정하고 `manifest.json`의 `alignment_rule`에 기록한다. (2) `session.py:run_attempt`는 체크포인트의 `setup`·`synthetic`·`task`는 검증하지만 `data.get("alignment_rule")`과 실행 `rule`의 일치를 검증하지 않아, 시연 사전계산과 온라인 실행이 서로 다른 게이트 규칙으로 조용히 섞일 수 있다. | `precompute_base_actions.py:126`, `148`, `153-157`; `session.py:49`, `74-83`, `96` | `[정적 확인]` | (1) `precompute_base_actions.py`에서 `--safety`를 필수(`required=True`)로 변경한다. (2) `session.py:run_attempt`에서 `checkpoint` 로드 시 `asdict(rule or Rule()) != data.get("alignment_rule")`이면 `ValueError`를 발생시킨다. |
| D-04 | P0 | B/F | `rby1_resfit/executor/episode_runner.py:217-227`, `305-310` | (1) `zero_required` 위반(`dx != 0` 또는 `proposal != base`)과 `invalid residual`(오른팔/그리퍼 변경, `dx`/`clip_q` 초과)이 `Rejected`를 던지는데, 바깥 `try:`(152줄) 안에 있어 `t >= 1`(`applied` 비어 있지 않음)에서는 `305-310줄`의 `except Rejected`에 잡혀 예외 중단 대신 정상 `F8` 에피소드로 반환된다. `zero` 단계 검증 실패가 `F8`로 삼켜지고, 정책/소프트웨어 버그에 의한 잘못된 residual도 온라인 리플레이 버퍼에 유입된다. (2) `223-225줄`의 부등식은 `NaN`에 대해 `False`를 반환하므로 `dx`나 `proposal[7:14]`에 `NaN`이 있어도 통과한다. 특히 `dx`는 `check()`에 전달되지 않아 로봇 송신(`env.step`)까지 진행한 뒤 에피소드 종료 시점 `Episode.__post_init__`에서야 크래시한다. | `executor/episode_runner.py:217-227`, `229-238`, `305-310` | `[정적 확인]` | `zero_required` 위반과 `invalid residual`은 안전 한계(`Rejected`)가 아니라 계약/소프트웨어 결함이므로 `SystemFault` 또는 `RuntimeError`를 발생시켜 즉시 정지·무효 처리한다. 또한 `219-226줄`에 `not np.isfinite(dx).all() or not np.isfinite(proposal).all()` 검사를 추가한다. |
| D-05 | P0 | A/D | `rby1_resfit/data/qa_episodes.py:135`, `165-184` | `qa_episodes.py:169-184`는 ADR-042/044에 따라 옛 지시문(`legacy_task_prompts`)과 최종 지시문(`task_prompt`)을 함께 검수해 최종 지시문으로 통일하도록 설계되었다. 그러나 동일 LeRobot v3 데이터셋에 두 개 이상의 지시문이 존재하면 두 번째 지시문부터 `task_index`가 `1` 이상이 된다. `read_frames()` 135줄의 `not np.all(np.asarray(frames["task_index"]) == 0)` 하드코딩 때문에 `task_index != 0`인 모든 에피소드가 `"inconsistent parquet indices or timestamps"`로 무조건 탈락하며 `precompute_base_actions.py:85`(`select_episodes`)에서도 제외된다. | `data/qa_episodes.py:135`, `165-184`; `data/precompute_base_actions.py:85` | `[정적 확인]` | `task_index == 0` 고정을 제거하고, 에피소드 내 모든 프레임의 `task_index`가 단일 상수이며 `meta/tasks.parquet`에서 `rec["tasks"][0]`의 인덱스와 일치하는지 검증한다. |
| D-06 | P1 | B/D | `rby1_resfit/executor/episode_runner.py:284`, `297-302`; `rby1_resfit/executor/stage_detector.py:70-74` | `episode_runner.py:297-298`은 `if gate.failure and outcome != "F8": outcome = gate.failure`로 처리한다. 커넥터 체결 직후 π0.5(+residual)가 시연대로 왼손 그리퍼를 열거나 포트에서 후퇴(`d > r.far`)하면 `n_off = 5`프레임(0.167초, 운영자 반응 시간보다 짧음) 만에 `StageDetector`가 `F2`/`F4`를 래치해 에피소드를 즉시 종료하며, 동일 스텝에 운영자가 입력한 `outcome == "success"`까지 `F2`/`F4`(보상 0)로 덮어쓴다. `precompute_base_actions.py:40`은 `boundary` 이후 `gate.update`를 호출하지 않으므로 시연에서는 통과한 정상 완료 동작이 온라인에서만 자동 실패 처리되는 비대칭이 발생한다. | `executor/episode_runner.py:284`, `297-302`; `executor/stage_detector.py:70-74`; `data/precompute_base_actions.py:40` | `[의심]` | (1) `episode_runner.py:297`에서 운영자의 명시적 `outcome == "success"`는 `gate.failure`로 덮어쓰지 않도록 조건을 `if gate.failure and outcome not in ("F8", "success"):` 등으로 수정한다. (2) `gate.failure`로 조기 종료된 경우에도 운영자가 실제 체결 완료 여부를 확인·라벨링할 수 있게 하거나, 시연 종료 조건과 게이트 해제 조건을 정합시킨다. |
| D-07 | P2 | B/D | `rby1_resfit/executor/session.py:138-142` | `FullTaskPreview.propose`는 `not active`일 때 `np.zeros(3, np.float32)`를 고정 크기 3으로 반환하지만, `active` 이후에는 `self.actor.act(...)`가 `width = 3 + len(rotation_axes)`(4 또는 5) 차원의 `dx`를 반환한다. 회전 보정 플래그 활성화 시 정렬 전후 `dx` shape이 불일치한다. | `executor/session.py:138-142` | `[정적 확인]` | `width = self.actor.config.width if self.actor is not None else 3`으로 계산해 `np.zeros(width, np.float32)`를 반환한다. |
| D-08 | P2 | D/E | `rby1_resfit/rl/train.py:115-117`, `189`; `rby1_resfit/rl/replay.py:169-172` | (1) `train.py:189`의 `device.startswith("cuda")`는 `torch.device` 객체 전달 시 `AttributeError`를 낸다(같은 파일 132줄은 `self.learner.device.type == "cuda"` 사용). (2) `train.py:115-117`은 `git` 바이너리가 없는 배포 환경에서 `FileNotFoundError`가 나며 ADR-045 커밋 스탬프를 참조하지 않는다. (3) `replay.py:169-172`의 `Episode.save`는 `Trainer.save`(137줄)와 달리 `os.fsync` 없이 `hardlink_to`를 호출해 전원 차단 시 빈/손상 NPZ가 남을 위험이 있다. | `rl/train.py:115-117`, `132`, `189`; `rl/replay.py:169-172` | `[정적 확인]` | (1) `189줄`을 `trainer.learner.device.type == "cuda" and ckpt["cuda_rng"]`로 통일한다. (2) `git` 호출 시 `FileNotFoundError` 처리 및 배포 스탬프 폴백을 둔다. (3) `Episode.save`에 `os.fsync(tmp.fileno())`를 추가한다. |
| D-09 | P2 | D/B | `rby1_resfit/executor/episode_runner.py:261-262`; `rby1_resfit/data/precompute_base_actions.py:37-39`, `152` | (1) `episode_runner.py:261-262`는 post-action 관측 타임스탬프 역전/중복 시 바로 다음 줄 `feedback()`(128-129줄)의 `SystemFault` 대신 `ValueError`를 먼저 발생시켜 시스템 결함 예외 분류가 불일치한다. (2) `precompute_base_actions.py:37-39`는 `episode_runner.py:57`과 달리 `state[14:]` 그리퍼 값의 `[0, 1]` 범위를 검증하지 않는다. (3) `precompute_base_actions.py:152`는 `rl.yaml`에 `rotation_axes: null`이 들어올 경우 `tuple(None)`으로 `TypeError`가 난다. | `executor/episode_runner.py:128-129`, `261-262`; `data/precompute_base_actions.py:37-39`, `152` | `[정적 확인]` | (1) `episode_runner.py:261-262`의 중복 검사를 제거해 `feedback()`의 `SystemFault`로 통일한다. (2) `precompute_base_actions.py`에 `0 <= state[14:] <= 1` 검증을 추가한다. (3) `152줄`을 `tuple(yaml.safe_load(...)["learner"].get("rotation_axes") or ())`로 수정한다. |

---

## 3. Pass 2 결과

해당 없음

---

## 4. 사양 재검토

- **정렬 게이트 조건과 오른손 보드 지지·삽입 완료 동작 간의 충돌 가능성** (`docs/04` 게이트 사양, `executor/stage_detector.py:53-74`):
  1. §2 사양은 정렬 게이트를 `오른손 놓음 AND 왼손 쥠 AND 포트 근접`으로 정의하면서 동시에 `오른손은 보드를 지지하는 동작을 한다`고 명시한다. 만약 오른손이 보드를 지지하기 위해 그리퍼를 닫는(예: 보드 모서리 파지 또는 닫힌 그리퍼로 누름, `right <= opened`) 동작이 왼손의 포트 근접(`d < near`)보다 먼저 일어나면 `StageDetector`가 정렬 게이트를 켜지 못할 수 있다.
  2. 또한 정렬 시작 이후 `r.holding(left)`가 5프레임(`n_off = 5`, 0.167초)만 깨져도 즉시 `F2`(낙하)로 종료되도록 구현돼 있어(`D-06`), 삽입 완료 후 왼손 그리퍼를 열어 커넥터를 놓는 정상 종료 동작이 `F2`로 오판될 위험이 있다. "체결 완료 후 왼손 놓음"을 시연/정책에서 제외할지, 혹은 게이트 종료 후 운영자 성공 판정을 허용할지 사양 차원의 명확화가 필요하다.

---

## 5. 커버리지 표

| 체크리스트 항목 | 확인함/못함 | 방법 (정적 읽기, 첨부 범위) |
|---|---|---|
| `a_base` 사전계산의 chunk 위상이 온라인과 같은가 (`k=20`, 정렬 시작 프레임 기준) | 확인함 (결함 `D-01` 발견) | 정적 읽기 (`precompute_base_actions.py`, `pi05_client.py`, `episode_runner.py`, `session.py`, `train.py`). `align_only`는 `start=0`과 온라인 `t=0`이 일치(`PREFIX=20`). `full` 시연은 수동 키 `start` vs 온라인 자동 게이트 `boundary` 불일치(`D-01`). 온라인 `max_age` 초과 재관측 시 `obs_new`에 직전 `obs_old` 기반 `base`가 결합되는 동작 확인. |
| 정렬 구간 슬라이싱 경계, 마지막 프레임의 보상·종료 라벨 | 확인함 (결함 `D-01`, `D-02`, `D-06` 발견) | 정적 읽기 (`precompute_base_actions.py`, `qa_episodes.py`, `rl/replay.py`, `episode_runner.py`). 시연 말단 `i=n-1`은 `action` 미기록·`reward[-1]=1`·`terminated=True`로 `T+1` 관측 구조 일관됨. 단, `start < boundary` 비정렬 프레임 유입(`D-01`), 타임아웃 `F7`의 `discount=0.0` 및 말단 `base` placeholder(`D-02`), 삽입 후 `gate.failure`의 `success` 덮어쓰기(`D-06`) 발견. |
| 시연 전이의 행동 `a`가 critic 입력 형식(실행된 왼팔 명령 등)과 같은 공간인가 | 일부만 확인함 (`rl/learner.py` 등 미첨부) | 정적 읽기 (`precompute_base_actions.py:49-53`, `episode_runner.py:219-227, 250, 257`, `rl/replay.py:59, 244, 256`). `precompute_base_actions.py`와 `episode_runner.py` 모두 `action`과 `base`를 16D 배열로 `Episode.action`에 저장하고 `model.target(q, ...)`에 동일하게 넘기는 것까지 확인. 그러나 `rl/learner.py`의 critic 실제 입력 슬라이싱(`action[:, 7:14]` vs 전체 16D), `kinematics.py`의 `ModelM.target`, `rby1-openpi`/`record_with_stages.py`의 delta/absolute 변환 여부는 미첨부로 미확인. |
| (연계 확인) 한계 위반 F8 저장·시스템 결함 무효·`zero` 0 보정·회전 플래그 off·재개 결정론 | 일부 확인함 (결함 `D-03`, `D-04`, `D-05`, `D-07`, `D-08`, `D-09` 발견) | 정적 읽기 (`episode_runner.py`, `rl/replay.py`, `rl/train.py`, `qa_episodes.py`, `session.py`). `zero_required`/`invalid residual` F8 삼킴 및 NaN 우회(`D-04`), `qa_episodes.py` `task_index==0` 차단(`D-05`), `--safety` 생략 및 `alignment_rule` 미검증(`D-03`) 확인. `safety/config.py`, `safety/checks.py`, `rl/learner.py` 내부 구현은 미첨부. |

---

## 6. 확인하지 못한 것과 이유

다음 파일들이 이번 호출에 첨부되지 않아 직접 확인할 수 없었다.

1. **`rby1_resfit/rl/learner.py`**:
   - Critic이 `batch["action"]` 중 왼팔 `7:14`만 쓰는지 16D 전체를 쓰는지(시연의 오른팔·그리퍼 텔레옵 행동이 온라인의 `base[:7]`/`base[14:]`와 다른 분포로 critic에 들어가는지 여부).
   - `Statistics.fit(demos)`가 말단 placeholder `base[T]`/`pose_error[T]`를 포함하는지 여부.
   - `compose_action`의 0 초기화 비트 일치 여부, 회전 플래그 off 시 회전 성분 0 보장, `load_state_dict`가 재개 시 `LearnerConfig`(`gamma` 등) 불일치를 검증하는지 여부.
2. **`rby1_resfit/executor/kinematics.py`**:
   - `ModelM.target(q, action)`과 `ModelM.features(q, base, port, rotation_axes)`가 `action`/`base`를 절대 관절 위치로 해석하는지 delta로 해석하는지(§2 사양의 "관절은 delta, 그리퍼는 absolute"와 `pi05_client.py:139`의 "absolute actions" 간 경계 변환 위치 확인 필요).
3. **`rby1_resfit/data/record_with_stages.py`, `data/stage_recorder.py`, `data/validate_samples.py`, `robot/recording_rby1.py`, `rby1-openpi`**:
   - LeRobot v3 parquet의 `action`이 절대 목표인지 delta인지, `frames["timestamp"]`가 합성 타임스탬프(`i/30`)인지 실측 시계인지(`qa_episodes.py:134`의 `atol=1e-5` 통과 여부).
   - `stage_recorder.py`가 `episode_{i:06d}.json`에 `repo_id`를 항상 기록하는지(`qa_episodes.py`는 미검증, `precompute_base_actions.py:97`은 `meta["repo_id"]` 필수 참조).
   - `validate_samples.py`가 `keys` 로그의 `"a"`/`"1"` 존재 여부를 검증하는지.
4. **`rby1_resfit/executor/rby1_env.py`, `executor/robot_run.py`, `executor/exchange.py`, `safety/checks.py`, `safety/config.py`, `configs/*.yaml`**:
   - `env.step(proposal)`이 반환하는 `final`이 실제 전송된 절대 관절 명령인지 여부.
   - `robot_run.py`가 `collect()` 반환 후 `gate.failure`(`F2`/`F4`)를 운영자 확인으로 `success`로 재판정할 수 있는지(`D-06` 영향 범위).
   - `exchange.py`/`robot_run.py`가 `alignment_rule`을 별도 검증하는지(`D-03` 보완 여부).
   - `safety.yaml` placeholder 거부 로직 및 실제 설정값.
5. **참조 원본 발췌(`_prompts/ref/` — ResFiT 논문/공식 코드, RLPD/HIL-SERL)**:
   - 타임아웃(`truncated=True`) 전이의 부트스트랩 여부(`D-02`)와 n-step·할인율 처리 기준 대조 불가.

---

## 7. 재현 테스트 코드

### `D-02` 재현 테스트 (`truncated=True` 타임아웃 전이의 `discount=0.0` 및 말단 `base` placeholder 확인)

```python
import time
import unittest
from unittest.mock import patch

import numpy as np

from rby1_resfit.executor.episode_runner import Observation, collect
from rby1_resfit.executor.stage_detector import Rule
from rby1_resfit.rl.replay import Episode, Replay


class TestD02TimeoutDiscountAndTerminalBase(unittest.TestCase):
    def test_timeout_truncated_episode_bootstraps_last_transitions(self):
        """D-02: F7(truncated=True, terminated=False)의 말단 전이가 discount=0.0으로 잘리는지 확인."""
        t = 5
        gamma = 0.995
        n_step = 3
        rot = np.broadcast_to(np.eye(3, dtype=np.float32), (t + 1, 3, 3)).copy()
        ep = Episode(
            state=np.zeros((t + 1, 16), np.float32),
            base=np.zeros((t + 1, 16), np.float32),
            action=np.zeros((t, 16), np.float32),
            reward=np.zeros((t,), np.float32),
            terminated=False,
            truncated=True,
            images=np.zeros((t + 1, 3, 84, 84), np.uint8),
            pose_error=np.zeros((t + 1, 6), np.float32),
            jpinv=np.zeros((t + 1, 7, 3), np.float32),
            rotation=rot,
            checkpoint_id="ckpt-1",
            episode_id="ep_timeout_001",
            dx_res=np.zeros((t, 3), np.float32),
            chunk_idx=np.arange(t) // 20,
            failure_code="F7",
            calibration_id="cal-1",
            source="online",
        )
        replay = Replay(capacity=100, n_step=n_step, gamma=gamma)
        replay.add(ep)

        # 마지막 3개 전이(인덱스 2, 3, 4)가 모두 샘플링되도록 충분히 추출
        batch = replay.sample(512, np.random.default_rng(0))
        # 타임아웃(truncated=True)에서 부트스트랩을 기대한다면 discount == 0.0인 샘플이 없어야 함.
        # 현재 rl/replay.py:259는 end == len(ep)일 때 무조건 discount = 0.0을 반환하므로 실패한다.
        self.assertTrue(
            np.all(batch["discount"] > 0.0),
            f"Expected nonzero bootstrap discount for truncated F7 timeout, got min={batch['discount'].min()}",
        )

    def test_timeout_terminal_base_is_placeholder_not_fresh_inference(self):
        """D-02 결합 확인: F7 타임아웃 말단 프레임의 base[T]가 새 추론이 아니라 base[T-1] 복사본인지 확인."""
        t0 = time.monotonic() - 1.0
        img = np.zeros((16, 16, 3), np.uint8)

        def make_obs(step):
            s = np.zeros(16, np.float32)
            s[14] = 0.9  # right open
            s[15] = 0.1  # left holding
            return Observation(
                state=s,
                images={"front": img, "left": img, "right": img},
                q=np.zeros(26, np.float32),
                torque=np.zeros(26, np.float32),
                gravity=np.zeros(26, np.float32),
                current=np.zeros(26, np.float32),
                timestamp=t0 + 0.01 * step,
            )

        class FakeEnv:
            is_mock = True
            allow_real = False

            def __init__(self):
                self.k = 0

            def watchdog_active(self):
                return True

            def observe(self):
                self.k += 1
                return make_obs(self.k)

            def step(self, cmd):
                self.k += 1
                return cmd.copy(), make_obs(self.k), ""

            def stop(self):
                pass

        class FakePolicy:
            latency = 0.0

            def __init__(self):
                self.calls = 0

            def reset(self):
                pass

            def action(self, state, images):
                self.calls += 1
                return np.full(16, float(self.calls), np.float32)

        class FakeConfig:
            rotation_axes = ()
            scale = (0.005, 0.005, 0.005)
            clip_q = 0.05

        class FakeLearner:
            updates = 0
            config = FakeConfig()

        class FakeModel:
            arms = np.arange(14)

            def fk(self, q):
                return np.eye(4, dtype=np.float32)

            def features(self, q, base, port, axes):
                return (
                    np.zeros(6, np.float32),
                    np.zeros((7, 3), np.float32),
                    np.eye(3, dtype=np.float32),
                )

        class FakePort:
            id = "cal-1"

            def error(self, pose):
                return np.zeros(6, np.float32)

        class FakeLimits:
            max_pause = 1.0
            max_age = 10.0

        policy = FakePolicy()
        with patch("rby1_resfit.executor.episode_runner.check"):
            ep = collect(
                FakeEnv(),
                policy,
                FakeLearner(),
                FakeModel(),
                FakePort(),
                FakeLimits(),
                mode="base_only",
                rng=np.random.default_rng(0),
                episode_id="ep_timeout_base",
                checkpoint_id="ckpt-1",
                max_steps=3,
                rule=Rule(n_on=1, n_off=5),
            )
        self.assertTrue(ep.truncated)
        self.assertEqual(ep.failure_code, "F7")
        # 부트스트랩 시 말단 상태 s_T의 실제 base[T]가 필요하다면 base[-1] != base[-2]여야 함.
        # 현재 episode_runner.py:326은 직전 base를 재사용하므로 실패한다.
        self.assertFalse(
            np.array_equal(ep.base[-1], ep.base[-2]),
            "Terminal base[T] reused base[T-1] placeholder instead of inferring on final obs",
        )


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**:
  - `test_timeout_truncated_episode_bootstraps_last_transitions`에서 `self.assertTrue(np.all(batch["discount"] > 0.0))`가 실패(`min=0.0`)하면 `Replay.sample`이 `truncated=True` 타임아웃 전이에 대해 부트스트랩을 끄고(`discount=0.0`) 있음이 재현된다.
  - `test_timeout_terminal_base_is_placeholder_not_fresh_inference`에서 `self.assertFalse(np.array_equal(ep.base[-1], ep.base[-2]))`가 실패하면 `F7` 종료 시 말단 `base[T]`가 실제 관측 추론값이 아닌 placeholder 복사본임이 재현된다. (ResFiT 원 구현이 타임아웃 부트스트랩을 요구할 경우 두 실패가 함께 결함으로 확정된다.)

---

### `D-06` 재현 테스트 (삽입 완료 직후 그리퍼 열림 시 `gate.failure`가 운영자 `success`를 `F2`·보상 0으로 덮어쓰는 현상)

```python
import time
import unittest
from unittest.mock import patch

import numpy as np

from rby1_resfit.executor.episode_runner import Observation, collect
from rby1_resfit.executor.stage_detector import Rule


class TestD06GateFailureOverridesOperatorSuccess(unittest.TestCase):
    def test_operator_success_not_overwritten_by_post_insert_gripper_open(self):
        """D-06: 삽입 완료 후 왼손 그리퍼가 열리며 운영자가 success를 입력했을 때 F2로 덮어쓰이는지 확인."""
        t0 = time.monotonic() - 1.0
        img = np.zeros((16, 16, 3), np.uint8)

        def make_obs(step, left_gripper):
            s = np.zeros(16, np.float32)
            s[14] = 0.9           # right open
            s[15] = left_gripper  # 0.1 holding -> 0.8 opened after insertion
            return Observation(
                state=s,
                images={"front": img, "left": img, "right": img},
                q=np.zeros(26, np.float32),
                torque=np.zeros(26, np.float32),
                gravity=np.zeros(26, np.float32),
                current=np.zeros(26, np.float32),
                timestamp=t0 + 0.01 * step,
            )

        class FakeEnv:
            is_mock = True
            allow_real = False

            def __init__(self):
                self.k = 0
                # step 0: 체결 후 왼손 그리퍼 열림 시작 (outcome="")
                # step 1: 왼손 그리퍼 열림 유지 + 운영자가 체결 확인 후 success 입력
                self._steps = [
                    (0.8, ""),
                    (0.8, "success"),
                ]
                self._idx = 0

            def watchdog_active(self):
                return True

            def observe(self):
                self.k += 1
                return make_obs(self.k, left_gripper=0.1)

            def step(self, cmd):
                self.k += 1
                left_g, outcome = self._steps[self._idx]
                self._idx += 1
                return cmd.copy(), make_obs(self.k, left_gripper=left_g), outcome

            def stop(self):
                pass

        class FakePolicy:
            latency = 0.0

            def reset(self):
                pass

            def action(self, state, images):
                return state.copy()

        class FakeConfig:
            rotation_axes = ()
            scale = (0.005, 0.005, 0.005)
            clip_q = 0.05

        class FakeLearner:
            updates = 0
            config = FakeConfig()

        class FakeModel:
            arms = np.arange(14)

            def fk(self, q):
                return np.eye(4, dtype=np.float32)

            def features(self, q, base, port, axes):
                return (
                    np.zeros(6, np.float32),
                    np.zeros((7, 3), np.float32),
                    np.eye(3, dtype=np.float32),
                )

        class FakePort:
            id = "cal-1"

            def error(self, pose):
                return np.zeros(6, np.float32)

        class FakeLimits:
            max_pause = 1.0
            max_age = 10.0

        with patch("rby1_resfit.executor.episode_runner.check"):
            ep = collect(
                FakeEnv(),
                FakePolicy(),
                FakeLearner(),
                FakeModel(),
                FakePort(),
                FakeLimits(),
                mode="base_only",
                rng=np.random.default_rng(0),
                episode_id="ep_insert_release",
                checkpoint_id="ckpt-1",
                max_steps=10,
                rule=Rule(n_on=1, n_off=2),
            )

        # 운영자가 명시적으로 success를 입력했으므로 reward[-1] == 1.0, failure_code == ""여야 함.
        # 현재 episode_runner.py:297-298은 gate.failure("F2")로 outcome="success"를 덮어쓰므로 실패한다.
        self.assertEqual(ep.failure_code, "")
        self.assertEqual(float(ep.reward[-1]), 1.0)


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `self.assertEqual(ep.failure_code, "")`가 `'F2' != ''`로 실패(및 `ep.reward[-1] == 0.0`)하면, 삽입 완료 직후 그리퍼 열림 시 `StageDetector`의 `gate.failure`가 운영자의 명시적 `success` 판정을 덮어써 보상 0으로 기록하는 결함(`D-06`)이 재현된다.

