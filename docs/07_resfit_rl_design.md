# 07 ResFiT RL 설계 (손 B 정렬~삽입 구간)

> 목적: MDP, residual 공간과 합성식, 네트워크, 하이퍼파라미터, 버퍼, a_base 사전계산, warmup, actor/learner 통신, 체크포인트, 로깅 지표를 정한다.
> 논문 근거는 `docs/01`, 코드 근거는 `docs/02` §6에 있다. 하이퍼파라미터는 `rby1_resfit/configs/`에만 두고, 바꾸면 이 문서 §5 표를 고친다.

- [통합 구현](../rby1_resfit/README.md)은 시연과 온라인 시도의 NPZ, 로컬 Actor, 에피소드 단위 학습을 제공한다. §6~9 중 실장비 일정, Actor 서버, 자동 전송과 원격 로깅은 목표다.
- 마지막 수정: 2026-12-14

## 1. MDP

| 요소 | 정의 | 비고 |
|---|---|---|
| 에피소드 시작 | 정렬 시작 조건(`docs/04` §3). 시작 검사에서 자동 규칙이 참이어야 한다 | 리셋은 `docs/04` §6 |
| 제어 주기 | 30 Hz(1스텝 33.3 ms) | ADR-011 |
| 관측 s | ① 손 B 손목 영상 84×84 RGB ② proprio: 16D 관절 상태(정규화) + 손 B EE의 T_port 기준 위치 오차 3D와 회전 오차 3D(axis-angle). 자세 오차는 시연 평균·표준편차로 z-score한다(하한 1 mm, 0.01 rad). 미터 그대로면 1e-3 크기라 망이 거의 보지 못한다 ③ a_base 16D(정규화) | front 카메라 추가 여부는 [결정 필요]. 기본은 손목 1대(`docs/01` §3) |
| 행동 a_res | Δx ∈ ℝ³: 손 B EE 병진 보정, **T_port 좌표계**(z = 삽입축). 선택 사항으로 삽입축 회전 1D를 더할 수 있다 [결정 필요] | 스텝 단위 보정이며 누적하지 않는다 |
| 보상 r | 완전 체결 스텝에서 1, 그 외 0 | 운영자 `1`/`0` 키(`docs/09` §1) |
| 종료 d | 성공, 실패(F2~F8), T_max(450스텝 가정), residual OFF 전환(F4) | 시간 초과도 done=1로 두고 bootstrap하지 않는다. ResFiT 코드와 같다(`docs/02` §6-4) |
| 할인 γ | 0.995 | 450스텝 horizon. `docs/01` §3 |

- RL 에피소드 중에 자동 규칙이 OFF로 바뀌면(d_off 초과 또는 B 그리퍼 열림) 그 스텝에서 실패로 종료한다(F4 또는 F2). 그래서 온라인 전이는 모두 residual ON 상태다.
- 손 A, 그리퍼, 토르소에는 residual이 없다. a_base를 그대로 쓴다(`docs/02` §8 #5).

## 2. residual 합성식

```
q_cmd_B = q_base_B + clip_q( J⁺(q_base) · R_EE←port · Δx )
J⁺ = J_vᵀ (J_v J_vᵀ + λ² I)⁻¹          # DLS, J_v = body Jacobian의 병진 3행 × 손 B 팔 7열
Δx = action_scale ⊙ tanh(f_θ(s))         # 출력층 0-초기화 → 시작 시 Δx = 0
a_exec = a_base 에서 손 B 팔 7차원만 q_cmd_B로 바꾼 16D → safety → 로봇
```

| 항목 | 내용 | 근거 |
|---|---|---|
| Jacobian | `compute_body_jacobian(state, ref_idx, target_idx)` → 6×DOF, 행 순서 [ω; v]. 병진은 아래 3행이다 | [확인됨] `SDK/python/dynamics.cpp:1486`, 행 순서는 `docs/02` §4 |
| 상태 준비 | `dyn = robot.get_dynamics()`, `make_state(["base", "ee_left"], model.robot_joint_names)`, `set_q`, `compute_forward_kinematics` | [확인됨] `SDK/examples/python/19_dynamics_robot.py:28-50`, `SDK/python/dynamics.cpp:1219`. 링크 이름은 `model_v1.2.urdf` |
| 손 B 열 | 손 B = **왼팔**(ADR-020). Model M 26DOF 기준 17~23, 16D 행동에서는 7:14 | [확인됨] `docs/02` §4. 구현할 때 `model.right_arm_idx`/`left_arm_idx`로 가져온다(`LRR/rby1.py:330-331`) |
| 좌표 변환 | body Jacobian의 v는 EE 좌표계 기준이다 → Δx_EE = R_baseEEᵀ · R_basePort · Δx_port | Model M 1.2 URDF의 왼팔 7개 관절을 수치 미분해 확인했다. 실물 보정은 별도다 |
| J를 계산하는 자세 | **q_base**(π0.5 목표 자세). 측정 자세를 쓰지 않으므로 같은 a_base면 같은 J⁺가 나온다 → 버퍼에서 재현할 수 있다 | 설계 결정 |
| λ | 0.01 [결정 필요] | 특이점 근처에서 Δq 폭주 방지 |
| clip_q | 관절별 \|Δq\| ≤ 0.02 rad [결정 필요] | `docs/08` §1 |
| 계산 비용 | FK, J, 변환 1회에 약 4 µs | [확인됨] `docs/02` §1 |

**action_scale(미터 단위) 정하는 법** [결정 필요]
1. a_base 사전계산(§4)이 끝나면 시연 정렬 구간의 각 프레임에서 e = p_EE(q_demo_B) − p_EE(q_base_B)를 T_port 좌표계로 구한다.
2. 축별로 |e|의 p90을 action_scale로 쓴다. 1~5 mm로 clip한다.
3. 가정값은 x·y 2 mm, z(삽입축) 3 mm다.
4. ResFiT 코드의 0.1/0.2는 정규화 공간 값이므로 그대로 옮기지 않는다(`docs/02` §8 #6, ADR-017).

## 3. 네트워크

| 구성 | 내용 | 근거 |
|---|---|---|
| 인코더 | MinViT, 84×84, 카메라마다 1개, 처음부터 학습한다. 현 구현은 9×9 토큰, 1층 Transformer를 사용한다. **critic loss로만** 갱신한다. DrQ random shift pad 4 | `RF/off_policy/networks/min_vit.py`, `RF/off_policy/common_utils/data_aug.py:9` |
| actor | [인코더 특징(stop-grad), proprio, a_base] → MLP(LayerNorm) → tanh × action_scale. 마지막 층 초기화 스케일 0 | `RF/off_policy/rl/actor.py:155-172`, `RF/config/residual_td3.py:98` |
| critic | [인코더 특징, proprio, a_base, a_crit] → 공유 trunk + Q head 10개, LayerNorm. 각 head 입력은 [trunk 출력, proprio, a_base, a_crit]다(skip). mm 단위 residual이 LayerNorm bottleneck을 거치지 않고 head에 닿는다 | `RF/off_policy/rl/critic.py:250,573`(`SpatialEmbQEnsemble`의 `cat(z, prop, action)`) |
| **critic 행동 a_crit** | **실제 실행된 손 B 팔 7D 명령 q_cmd_B**(시연 통계로 [-1,1] 정규화). 시연 전이는 시연 행동의 손 B 7D | ADR-018. EE 공간 Δx와 관절 공간 a_base는 더할 수 없으므로 실행 명령으로 통일한다 |
| actor 기울기 경로 | a_crit = norm(q_base_B + Jpinv_t · R · Δx_θ). J⁺는 버퍼에 저장된 상수 행렬이라 미분할 수 있다 | 설계 |
| 은닉 크기, 층 수 | 은닉층 2개, 폭 1024, 영상 임베딩 128 | `RF/config/rlpd.py`. `rby1_resfit/configs/rl.yaml` |

## 4. 버퍼와 a_base 사전계산

**전이 형식**
- 기본 튜플은 (s, a_base, a_exec, s', a_base', r, d)다.
- 보조 필드는 `dx_res`, `Jpinv_t`(7×3), `Jpinv_tp1`, `R_t`, `residual_on`, `episode_id`, `step`, `weights_version`, `chunk_idx`다.
- target 계산: a'_crit = norm(q_base_B' + Jpinv_tp1 · R_tp1 · clip(π_targ(s') + ε)). 그래서 `Jpinv_tp1`와 `R_tp1`를 저장한다.

**오프라인 버퍼(시연)**

| 단계 | 내용 |
|---|---|
| 구간 | 전체 시연은 `align_start_frame`~마지막 프레임, 정렬 전용 시연은 0~마지막 프레임. 마지막 프레임 = 체결 완료(보조자가 체결 직후 `1`, `docs/05` §2). `success=false` 에피소드는 제외한다. 값은 `<root>_resfit_meta/episodes/*.json`(`docs/05` §4) |
| a_base | [옆PC] π0.5 서버에 시연 관측을 재생하며 요청한다. **구간 시작 프레임을 기준으로** k=20마다 chunk를 요청하고, 각 chunk의 0~19번째를 그대로 쓴다. 블렌딩은 하지 않는다. 온라인 동기 실행기와 같은 스케줄이다(ADR-002) |
| a_exec | 시연 GT 행동(ResFiT와 같음, `RF/config/residual_td3.py:19`) |
| r, d | 마지막 관측에 도달하는 직전 행동에만 r=1, d=1. 관측 N개에 전이는 N−1개다 |
| J⁺, R | q_base에서 계산해 저장한다 |
| 도구 | `rby1_resfit/data/precompute_base_actions.py`가 기본 행동 계산과 시연 버퍼 생성을 함께 처리한다 |

- π0.5 체크포인트가 바뀌면 a_base를 **다시 계산**한다. 체크포인트 id를 파일에 기록한다.
- 온라인 버퍼는 에피소드 파일(`docs/09` §4)을 learner가 읽어 추가한다. `x`(무효) 에피소드는 넣지 않는다.
- 샘플링은 오프라인:온라인 = 50:50, batch 256, n-step 3이다(`RF/config/rlpd.py:146,159,165`).

## 5. 하이퍼파라미터 (시작값)

| 항목 | 값 | 근거 | 바꿀 때 |
|---|---|---|---|
| UTD | 4 | 논문 Fig. 6, `rlpd.py:154` | learner가 리셋 시간 안에 끝나지 않으면 줄인다 |
| n-step | 3 | III-C, `rlpd.py:165` | – |
| Q 앙상블 / subset | 10 / 2 | `rlpd.py:48,58` | – |
| actor 업데이트 | critic 4회마다 1회 | III-C | – |
| τ | 0.005 | `residual_td3.py:95` | – |
| γ | 0.995 | README 실행값 | – |
| lr actor / critic | 5e-6 / 1e-4 | README 실행값 | – |
| batch / 오프라인 비율 | 256 / 0.5 | `rlpd.py:146,159` | – |
| buffer 크기 | 200k | `rlpd.py:147`. 온라인 예상 최대 약 300 ep × 450 = 135k | – |
| action_scale (m) | x·y 2 mm, z 3 mm (가정) | §2 절차 | **승인 필요**(`docs/08`) |
| 탐색 noise σ | 0.25 × action_scale | `docs/01` §3 | **승인 필요** |
| target smoothing σ / clip | σ와 같음 / 1.5 × action_scale(= 6σ) | 코드의 clip/std 비율(0.3/0.05 = 6, `rlpd.py:102`)을 옮김 [추정] | – |
| warmup 노이즈 | U(±0.5 × action_scale) | Alg.1 L2-3 | **승인 필요** |
| learning_starts | 3k step(약 10~20 에피소드) | 30 Hz 기준으로 다시 계산. `docs/01` §3 | – |
| critic warmup | 5k update | `residual_td3.py:49`(10k)의 절반 | – |
| DLS λ / clip_q | 0.01 / 0.02 rad | §2 | **승인 필요** |
| T_max | 450 step | `docs/04` §5 | – |

## 6. 학습 진행 단계

| 단계 | 조건 | 행동 |
|---|---|---|
| 0. zero-init 실행(12/18, `real` 모드) | 학습하지 않은 actor(출력 0) | a_exec = a_base인지 확인한다(차이 < 1e-6). 실행 경로, 지연, 로깅을 검사한다 |
| 1. warmup 수집 | 온라인 < learning_starts | Δx = U(±0.5·scale). 전이를 저장한다 |
| 2. critic warmup | learning_starts 도달 직후 | critic만 5k update한다(오프라인+온라인) |
| 3. RL | 이후 | 에피소드마다 UTD × (그 에피소드 스텝 수)회 update. 탐색 noise σ를 쓴다 |
| 평가 | `docs/10` | 탐색 noise 0, 결정론적 actor |

- 예상 예산: 논문은 134~343 에피소드(`docs/01` §4). 12/21~22 이틀 동안 **200 에피소드**를 목표로 한다. [결정 필요]
- 에피소드 15 s + 리셋 30 s ≈ 45 s → 시간당 약 80 에피소드다.

## 7. actor/learner 통신 (논문 IV-B 방식, 공식 코드에 없음)

| 항목 | 기본안 |
|---|---|
| 배치 | [옆PC]에 learner 프로세스와 actor 서버 프로세스를 둔다. [UPC]에는 executor를 둔다(`docs/03` §2) |
| 에피소드 전송 | 에피소드가 끝나면 executor가 에피소드 디렉토리를 [옆PC] `episodes/`로 rsync한다. 끝나면 `DONE` 마커 파일을 만든다 |
| learner 루프 | `episodes/`를 감시한다 → 새 에피소드를 온라인 버퍼에 추가한다 → update를 하고 `actor_v{N}.pt`를 저장하고 `latest` 링크를 원자적으로 교체한다 |
| actor 서버 | **에피소드 시작 때만** `latest`를 다시 로드한다. 에피소드 안에서는 가중치를 고정한다. 응답에 `weights_version`을 넣는다 |
| 지연 허용 | learner가 늦으면 다음 에피소드는 이전 버전으로 돈다. off-policy라 허용한다. `weights_version` 차이를 로그에 남긴다 |
| GPU 공유 | 옆PC 한 장으로 π0.5 서버, actor 추론, learner를 함께 돌린다. VRAM이 부족하면 learner를 GPU서버로 옮긴다 [결정 필요] |

## 8. 체크포인트

- learner는 10 에피소드마다 저장하고, 종료할 때도 저장한다.
  - 저장 항목: actor, critic, 타깃 네트워크, 인코더, optimizer 상태, update 횟수, config 사본, `git rev-parse HEAD`, π0.5 체크포인트 id, action_scale.
- 저장 위치: `[옆PC] ~/rb_runs/<run_name>/ckpt/step_<N>/` [기본안]
- 온라인 에피소드 파일 자체가 버퍼 백업이다. 재시작하면 디렉토리 전체를 다시 읽는다.

## 9. 로깅 지표

| 분류 | 지표 |
|---|---|
| 학습 | critic loss, Q 평균, head 간 Q 표준편차, target Q, actor loss, update 횟수, update 1회 시간 |
| residual | \|Δx\| 축별 평균과 최대, tanh 포화 비율(\|·\| > 0.95), \|J⁺Δx\| 관절별 최대, clip_q 발동 횟수 |
| 성과 | 성공 이동평균(최근 20 ep), 에피소드 길이, 실패 코드 분포, 무효(`x`) 수 |
| 안전 | 안전 이벤트 유형별 횟수(`docs/08` §2), 토크 최대 비율(측정/임계) |
| 지연 | 관측, residual 왕복, send, π0.5 정지 시간의 p50/p99, 30 Hz 초과 스텝 수, `weights_version` 차이 |

- 도구는 wandb 또는 tensorboard 중에서 고른다. [결정 필요] 오프라인 환경이면 tensorboard를 쓴다.
