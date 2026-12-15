---
reviewer: gemini (gemini-4-neon-high, agy)
type: blind
tag: area_C1
date: 20261215
inputs: [docs/crossval/CODEMAP.md docs/crossval/reviews/_inputs/rby1_resfit/rl/learner.py docs/crossval/reviews/_inputs/rby1_resfit/configs/rl.yaml docs/crossval/reviews/_prompts/ref/resfit_q_agent.txt docs/crossval/reviews/_prompts/ref/resfit_residual_td3_config.txt docs/crossval/reviews/_prompts/ref/resfit_paper_excerpt.txt]
---

## 1. 요약

- **심각도별 개수**: P0 0건, P1 1건, P2 4건, P3 1건 (총 6건)
- **실로봇 RL 진입 가능 여부**: **조건부 보류 (C1 범위 한정)** — `rl/learner.py` 자체에 안전 우회나 즉각적 크래시(P0)는 없으나, `_normalize_action`의 성공 시연 min/max 강제 클립(`C1-01`, P1)이 온라인 탐험·복구 구간에서 critic 행동 에일리어싱과 actor 그래디언트 소실을 조용히 유발하고, `noise_clip=1.5`(`C1-02`, P2)가 target policy smoothing 클리핑을 사실상 무효화하므로 최소 `C1-01`·`C1-02` 수정 후 진입해야 한다(버퍼·재개·안전·실행기는 C1 미첨부 범위이므로 타 영역 검증 결과와 합산 판정 필요).

---

## 2. 지적 표

| ID | 심각도 | 영역 | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| C1-01 | P1 | C | `rby1_resfit/rl/learner.py:121,127-136,292-293,354,398` | `_normalize_action`이 성공 시연의 경험적 min/max 기준 `[-1, 1]`로 강제 클립하여 실행기(`compose_action`)와 불일치하며, 데모 관절 외피 경계·외부에서 critic 행동 에일리어싱과 actor 그래디언트 소실이 발생함 | `Statistics.fit`(`learner.py:116,127-133`)은 성공 시연의 `ep.action`과 `ep.base[:-1]`(마지막 `ep.base[-1]` 제외)만의 `min`/`max`로 `action_center`·`action_half_range`를 계산하고, `_normalize_action`(`learner.py:293`)이 `.clamp(-1, 1)`을 적용한다. 실제 실행 경로인 `_compose`/`compose_action`(`learner.py:150,167`)은 데모 범위로 클립하지 않는다. 공식 ResFiT(`resfit_q_agent.txt:328-329,442-443`)의 `[-1, 1]` 클립은 시뮬레이터 물리 행동 범위와 일치시키기 위한 것이나, 여기서는 온라인 실패·이탈 상태나 신규 시작 자세에서 왼팔 관절이 성공 시연 `[low, high]`를 조금만 벗어나도 서로 다른 실행 명령이 모두 `±1.0`으로 매핑되고 `.clamp` 미분이 0이 되어 경계 안쪽 복귀 보정조차 학습되지 않는다. | `[정적 확인]` | `_normalize_action`의 `.clamp(-1, 1)`을 제거(`state`/`pose_error`와 동일하게 비클립 정규화)하거나, 이상치 방지가 필요하면 데모 min/max가 아닌 `safety.yaml` 물리 관절 한계 또는 충분한 여유 범위(예: `[-5, 5]`)로 클립. `Statistics.fit`에는 `ep.base` 전체(마지막 스텝 포함)를 반영. |
| C1-02 | P2 | C | `rby1_resfit/rl/learner.py:36-38,348-351`, `rby1_resfit/configs/rl.yaml:14-15` | `noise_clip = 1.5`가 `unit ∈ [-1, 1]` 공간에서 `target_noise = 0.25`의 `6σ`이자 잔차 최대 반폭의 1.5배로 적용되어 target policy smoothing 클리핑이 사실상 무효화됨 | `learner.py:347-351`에서 `unit = policy(x).tanh()`는 `[-1, 1]` 범위이고 `noise = randn_like(unit) * 0.25`에 `noise.clamp(-1.5, 1.5)`가 그대로 적용된다. `±1.5`는 `±6σ`(`P(\|Z\| > 6) ≈ 2×10⁻⁹`)여서 클리핑이 거의 일어나지 않으며, `unit` 반폭(`1.0`)보다 커서 이상치 노이즈를 제어하지 못한다(`1.5 * target_noise = 0.375`를 의도했거나 TD3 표준 `0.5`와의 혼동으로 추정). | `[정적 확인]` | `noise_clip`을 unit 공간 기준 `0.5`(2σ) 또는 `0.625`(2.5σ) 수준으로 하향하거나, σ 배수가 의도라면 `limit = self.config.noise_clip * self.config.target_noise`로 수정하고 주석·`configs/rl.yaml`에 단위를 명시. |
| C1-03 | P2 | C | `rby1_resfit/rl/learner.py:206-207,222-245` | `_Vision`이 1-block ViT 출력에 전역 평균 풀링(`.mean(1)`)을 적용하고 `_Critics.trunk`가 `left_command`까지 10개 헤드 간에 공유하여, ResFiT 공식 구조(`SpatialEmb` + 독립 헤드) 대비 미세 공간 위치 정보 보존과 REDQ 다양성이 약화되고 주석과 구현이 불일치함 | 공식 ResFiT(`resfit_q_agent.txt:66-73,234`)는 `VitEncoder.forward(data, flatten=False)`로 패치 공간 차원을 유지해 다운스트림에 전달한다. 반면 `learner.py:207`은 `9×9` 패치를 `.mean(1)`으로 전역 평균 풀링해, FK `pose_error`로 잡히지 않는 그리퍼 내 커넥터 슬립의 밀리미터 단위 영상 오프셋 정보를 희석한다. 또한 `_Critics` 주석(`learner.py:225`)은 ResFiT의 `SpatialEmbQEnsemble`과 같은 레이아웃이라 적었으나, 실제 구현(`learner.py:234-242`)은 시각 특징만이 아니라 `state, pose, base, left_command`까지 단일 128D 공유 `trunk`에 혼합한 뒤 10개 헤드에 전달한다. | `[정적 확인]` | `_Vision`에 패치 공간 좌표를 보존하는 `SpatialEmb`(또는 Spatial Softmax) 적용을 검토하고, `_Critics.trunk`는 시각 임베딩 축소에만 쓰거나 최소한 주석을 실제 구현과 일치시킨다. |
| C1-04 | P2 | C | `rby1_resfit/rl/learner.py:178,349,377,454-473` | `Learner.state_dict()`가 PyTorch CPU/CUDA RNG 상태를 저장·복원하지 않아, 호출 측(`rl/train.py`)이 별도로 RNG를 저장하지 않으면 체크포인트 재개 시 동일 배치에서도 다른 증강·노이즈·REDQ 부분집합이 적용됨 | `Learner.update()`는 매 호출마다 `_random_shift`의 `torch.randint(..., device=rgb.device)`(`learner.py:178`), target smoothing의 `torch.randn_like`(`learner.py:349`), REDQ 부분집합의 CPU `torch.randperm`(`learner.py:377`)을 사용한다. 그러나 `state_dict()`/`load_state_dict()`(`learner.py:454-473`)는 네트워크·타겟·옵티마이저·`stats`·카운터만 저장·복원하고 RNG 상태는 포함하지 않는다(`rl/train.py` 미첨부로 외부 저장 여부 미확인). | `[의심]` | `rl/train.py`에서 `torch` CPU/CUDA RNG 상태를 저장·복원하는지 확인하고, 없다면 체크포인트에 포함하거나 `Learner` 내부 `torch.Generator` 상태를 `state_dict()`에 추가. |
| C1-05 | P2 | C | `rby1_resfit/rl/learner.py:27,34,281-284,379,422`, `rby1_resfit/configs/rl.yaml:5,12,29` | 공식 ResFiT 대비 `actor_lr` 5배(`5e-6` vs `1e-6`), `Adam` vs `AdamW`(무 weight decay), `critic_warmup` 절반(`5000` vs `10000`), `clip_q_target_to_reward_range`(`[0, 1]`)·`action_l2_reg`·LR warmup 부재 등 다수 수치·정규화 차이가 있으며 문서 근거 미확인 | `resfit_residual_td3_config.txt:49,93-95`는 `actor_lr=1e-6`, `critic_warmup_steps=10_000`이고, `resfit_q_agent.txt:111-113,120-141,338-339,438`은 `AdamW`, `LinearLR` warmup, 희소 `{0, 1}` 보상용 `target_q` `[0, 1]` 클리핑, residual L2 정규화를 제공한다. 반면 `learner.py`는 `Adam` + `actor_lr=5e-6`에 `target_q` 범위 클립(`learner.py:379`)이 없어 초기 Q 음수 드리프트나 과추정이 그대로 Bellman target에 전파된다(`docs/07`·`rlpd.py` 미첨부로 변경 근거 미확인). | `[의심]` | `docs/07`에 `actor_lr=5e-6`, `gamma=0.995`, `critic_warmup=5000`, `Adam` 선택 근거가 명시돼 있는지 확인하고, 희소 `{0, 1}` 보상 설정에서는 `target_q.clamp(0.0, 1.0)` 옵션 도입을 검토. |
| C1-06 | P3 | C | `rby1_resfit/rl/learner.py:464-465,479-480` | `load_state_dict`가 `data["config"] != asdict(self.config)` 원시 dict 비교를 사용하여 `list`/`tuple` 직렬화 경유 시 오탐 실패함 | `LearnerConfig.__post_init__`(`learner.py:63,73-74`)는 `action_scale`, `rotation_axes`, `rotation_scale`을 `tuple`로 변환한다. 만약 체크포인트 메타가 JSON/YAML 등을 거쳐 `list`로 들어오면 `from_state_dict`(`learner.py:479-480`)가 `LearnerConfig(**data["config"])`로 생성한 직후 `load_state_dict`에서 `list != tuple`로 `ValueError`를 발생시킨다. | `[정적 확인]` | `learner.py:464`를 `if LearnerConfig(**data["config"]) != self.config:`로 변경. |

---

## 3. Pass 2 결과

해당 없음

---

## 4. 사양 재검토

해당 없음

---

## 5. 커버리지 표

| 체크리스트 항목 | 확인 여부 | 방법 및 결과 요약 |
|---|---|---|
| residual 출력 0 초기화 → `q_cmd == a_base` (왼팔 외 9채널 포함), 회전 off 시 회전 성분 0 | 확인함, 문제 없음 | 정적 읽기(`learner.py:43-44,77-78,147-151,271-272,339-343`, `configs/rl.yaml:21-22`). `actor[-1]` 0 초기화로 `dx=0`, `dq=0`, 왼팔 외 9채널 무변형, `rotation_axes=()`일 때 `width=3`으로 회전 분기 미실행. (`finite_array`의 dtype 보존은 `replay.py` 미첨부로 미확인) |
| target policy smoothing 노이즈와 클립이 residual 공간에서 적용되는가 | 확인함 (결함 `C1-02`) | 정적 읽기(`learner.py:36-38,345-354`). residual `unit` 공간 적용은 맞으나 `noise_clip=1.5`가 `6σ`로 사실상 무효화됨. |
| REDQ: target은 무작위 부분집합 min, actor 업데이트는 전체 앙상블 평균인가 | 확인함 (주의 `C1-03`) | 정적 읽기(`learner.py:377-379,422`). `randperm(10)[:2]` 비복원 표본의 `amin(dim=0)`과 전체 10헤드 평균 `-critics(x, left).mean()` 일치. 단, 공유 `trunk`에 `left_command` 포함(`C1-03`). |
| LayerNorm 위치, delayed actor 주기, Polyak τ가 맞는가 | 확인함, 문제 없음 | 정적 읽기(`learner.py:198,200,211-219,235,249-251,406-407,415-417,427`). critic/actor MLP 각 은닉층 `Linear→LayerNorm→SiLU`, `policy_delay=4`(논문 2–8 범위, warmup 제외 카운팅 정확), `dst.lerp_(src, 0.005)` 정확. |
| 정규화 통계(자세 오차 z-score 등)가 체크포인트와 함께 저장되고 eval·실행·재개 시 같은 값을 쓰는가 | 부분 확인 (결함 `C1-01`) | 정적 읽기(`learner.py:90-136,286-294,457,466-469,488,497-499`). `Learner`의 `state_dict`/`actor_state_dict` 저장·검증·복원은 정상이나, `_normalize_action`의 데모 min/max 강제 클립 결함(`C1-01`) 존재. 실행기(`session.py`)·학습기(`train.py`) 측 사용 일관성은 미첨부로 미확인. |
| warmup·critic 사전학습 카운터 및 optimizer·target network·RNG 상태 재개 복원 | 부분 확인 (결함 `C1-04`) | 정적 읽기(`learner.py:443-473`). `Learner` 내부 `updates`, `warmup_updates`, `actor_opt`, `critic_opt`, `target_*` 3종 복원은 정상. PyTorch RNG 상태는 `Learner.state_dict()`에 미포함(`C1-04`), `learning_starts`/`critic_warmup` 제어 및 전체 재개는 C2(`rl/train.py`) 미첨부로 미확인. |
| 수치(γ, n, UTD, 앙상블/부분집합 크기, actor lr, 노이즈)를 논문 III-C 및 공식 코드와 대조 | 부분 확인 (결함 `C1-02`, `C1-05`) | 정적 대조(`learner.py`, `configs/rl.yaml` vs `resfit_q_agent.txt`, `resfit_residual_td3_config.txt`, `resfit_paper_excerpt.txt`). `n=3`, `ensemble=10`, `subset=2`, `policy_delay=4`, `tau=0.005`, `critic_lr=1e-4`, MSE(논문 기준)는 일치. `actor_lr`, `Adam`, `critic_warmup`, `gamma`, `target_q` 클립 차이 발견(`C1-05`). `docs/07`·`rlpd.py` 미첨부로 일부 기본값·근거 미확인. |
| UTD 계산(새 스텝 수 × UTD), 버퍼 튜플, n-step return, timeout terminal 여부, 오프라인:온라인 50:50 샘플링 | 못함 (C2 범위) | `rl/replay.py`, `rl/train.py`, `rl/learner_service.py` 미첨부 (C2에서 검토 예정). |

---

## 6. 확인하지 못한 것과 이유

- **`rby1_resfit/rl/replay.py` 미첨부**: `finite_array`, `obs_shapes`, `OBS_SHAPES`, `check_rotation`, `Episode` 구현을 확인하지 못함. 특히 `compose_action`에 `float64` `base`가 들어올 때 `finite_array`가 `float32`로 캐스팅하는지(비트 단위 동일성 영향)와 버퍼 튜플·n-step·50:50 샘플링(C2 범위)은 미확인.
- **`rby1_resfit/rl/train.py`, `rby1_resfit/rl/learner_service.py` 미첨부**: `utd` 루프(새 스텝 수 × UTD), `learning_starts`/`critic_warmup` 카운터 운용, `LearnerConfig.gamma`와 `Replay`의 `gamma` 일치 여부, 체크포인트 재개 시 외부에서 PyTorch/NumPy RNG 상태를 저장·복원하는지(`C1-04` 해소 여부) 미확인.
- **`rby1_resfit/executor/kinematics.py`, `episode_runner.py`, `session.py`, `pi05_client.py`, `data/precompute_base_actions.py` 미첨부**:
  - `_compose`(`learner.py:147-149`)의 `jpinv` 열 규약(`0:3`은 EE 프레임, `3:`은 포트 축 각도 직접 입력)과 `rotation` 방향($R_{\text{EE} \leftarrow \text{port}}$)이 `kinematics.py`와 실제로 일치하는지 미확인.
  - π0.5의 delta 관절 출력이 `Learner`에 들어오기 전 절대 목표 관절 각도(`base`)로 일관되게 변환되는지, 실행기·평가기에서 체크포인트의 `stats`를 그대로 쓰는지 미확인.
- **`docs/07` (설계 문서) 미첨부**: `learner.py:24,42`와 `configs/rl.yaml:1`이 참조하는 설계 근거(`actor_lr=5e-6`, `gamma=0.995`, `critic_warmup=5000`, `noise_clip=1.5`, 단일 손목 카메라 등)가 문서에 정당화되어 있는지 확인하지 못함.
- **공식 ResFiT 코드 일부 파일 미첨부**: `config/rlpd.py`(기본 `gamma`, `n_step`, `utd`, `stddev_clip`, `ensemble_size`, `clip_q_target_to_reward_range`), `rl/critic.py`(`SpatialEmbQEnsemble`), `rl/actor.py`, `networks/encoder.py`와 논문 부록(하이퍼파라미터 표)이 첨부되지 않아 해당 기본값들은 직접 대조하지 못함.

---

## 7. 재현 테스트 코드

### `C1-04` 재현 테스트: `Learner.state_dict()` 저장→재개 시 RNG 상태 미복원으로 동일 배치 loss 불일치

```python
import unittest

import numpy as np
import torch

from rby1_resfit.rl.learner import Learner, LearnerConfig


def _make_batch(n: int = 8, seed: int = 0) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(seed)
    rot = np.broadcast_to(np.eye(3, dtype=np.float32), (n, 3, 3)).copy()
    batch = {
        "action": rng.normal(0.0, 0.1, (n, 16)).astype(np.float32),
        "reward": np.zeros((n,), dtype=np.float32),
        "discount": np.full((n,), 0.995**3, dtype=np.float32),
    }
    for prefix in ("", "next_"):
        batch[prefix + "state"] = rng.normal(0.0, 0.1, (n, 16)).astype(np.float32)
        batch[prefix + "base"] = rng.normal(0.0, 0.1, (n, 16)).astype(np.float32)
        batch[prefix + "pose_error"] = rng.normal(0.0, 0.01, (n, 6)).astype(np.float32)
        batch[prefix + "jpinv"] = rng.normal(0.0, 0.1, (n, 7, 3)).astype(np.float32)
        batch[prefix + "rotation"] = rot.copy()
        batch[prefix + "images"] = rng.integers(0, 256, (n, 3, 84, 84), dtype=np.uint8)
    return batch


class TestC104LearnerResumeRng(unittest.TestCase):
    def test_resume_from_state_dict_matches_uninterrupted_loss(self):
        torch.manual_seed(42)
        cfg = LearnerConfig(hidden_dim=32, embed_dim=16, ensemble_size=4, subset_size=2)
        learner = Learner(cfg, device="cpu")
        batch1 = _make_batch(n=8, seed=1)
        batch2 = _make_batch(n=8, seed=2)

        learner.update(batch1)
        ckpt = learner.state_dict()

        # 중단 없이 이어서 학습
        m_continued = learner.update(batch2)

        # 프로세스 재시작을 모사해 전역 torch RNG 시드가 달라진 상태에서 복원
        torch.manual_seed(9999)
        resumed = Learner.from_state_dict(ckpt, device="cpu")
        m_resumed = resumed.update(batch2)

        # Learner.state_dict()가 RNG를 저장하지 않으므로 이 단언이 실패함
        self.assertAlmostEqual(m_continued["critic_loss"], m_resumed["critic_loss"], places=7)


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `self.assertAlmostEqual(m_continued["critic_loss"], m_resumed["critic_loss"], places=7)`가 실패하면 `Learner` 체크포인트 단독으로는 RNG 상태(`_random_shift`, `target_noise`, REDQ `subset`)가 복원되지 않음이 확인된다(따라서 `rl/train.py`에서 외부 RNG 저장이 없다면 재개 재현성 결함 확정).

---

### `C1-05` 재현 테스트: 희소 보상 `{0, 1}` 환경에서 `target_q`가 `[0, 1]` 범위를 이탈함

```python
import unittest

import numpy as np
import torch

from rby1_resfit.rl.learner import Learner, LearnerConfig


class TestC105TargetQRange(unittest.TestCase):
    def test_sparse_reward_target_q_stays_within_unit_interval(self):
        torch.manual_seed(0)
        cfg = LearnerConfig(hidden_dim=32, embed_dim=16, ensemble_size=4, subset_size=2)
        learner = Learner(cfg, device="cpu")

        # 타겟 크리틱이 음수(또는 >1)로 드리프트한 상태 모사
        with torch.no_grad():
            for head in learner.target_critics.heads:
                head[-1].bias.fill_(-2.0)

        rng = np.random.default_rng(0)
        n = 8
        rot = np.broadcast_to(np.eye(3, dtype=np.float32), (n, 3, 3)).copy()
        batch = {
            "action": np.zeros((n, 16), dtype=np.float32),
            "reward": np.zeros((n,), dtype=np.float32),
            "discount": np.full((n,), 0.995**3, dtype=np.float32),
        }
        for prefix in ("", "next_"):
            batch[prefix + "state"] = np.zeros((n, 16), dtype=np.float32)
            batch[prefix + "base"] = np.zeros((n, 16), dtype=np.float32)
            batch[prefix + "pose_error"] = np.zeros((n, 6), dtype=np.float32)
            batch[prefix + "jpinv"] = np.zeros((n, 7, 3), dtype=np.float32)
            batch[prefix + "rotation"] = rot.copy()
            batch[prefix + "images"] = rng.integers(0, 256, (n, 3, 84, 84), dtype=np.uint8)

        metrics = learner.update(batch)

        # 공식 ResFiT(clip_q_target_to_reward_range)와 달리 [0, 1] 클립이 없어 실패함
        self.assertGreaterEqual(metrics["target_mean"], 0.0)
        self.assertLessEqual(metrics["target_mean"], 1.0)


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `self.assertGreaterEqual(metrics["target_mean"], 0.0)`가 실패(`target_mean ≈ -1.97`)하면 희소 `{0, 1}` 보상 설정에서도 TD target이 `[0, 1]` 밖으로 제한 없이 전파됨이 확인된다.

