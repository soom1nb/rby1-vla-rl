# 01 ResFiT 논문 노트 (구현 관점)

> 목적: Ankile et al., "Residual Off-Policy RL for Finetuning Behavior Cloning Policies"(arXiv:2509.19301v2)를 우리 구현에 바로 쓸 수 있게 정리한다.
> 논문 값, 공식 코드 값, 우리 시작값을 나란히 둔다. 코드 근거는 `docs/02_repo_survey.md` §6에 있다.

- 상태: 초안
- 마지막 수정: 2026-12-14
- 약어: `RF`=`third_party/residual-offpolicy-rl/resfit/rl_finetuning`

## 1. 핵심 아이디어 (III-B)

- BC로 학습한 base 정책 π_b는 동결해 블랙박스로 쓴다. 그 위에 **스텝 단위 residual** π_θ(s, a_b)를 off-policy RL로 학습한다.
- 실행 행동은 a = a_b + a_r이다. critic은 Q(s, a_b + π_θ(s, a_b))를 학습한다(식 2, 3).
- residual은 chunk 크기나 base 정책의 구조와 무관하다. 크기를 직접 제한할 수 있어 탐색이 안전하다(Fig. 2).

## 2. Algorithm 1 → 우리 모듈 대응

모듈 이름은 `rby1_resfit/README.md`를 따른다(코드는 아직 없음).

| Alg.1 줄 | 내용 | 공식 코드 | 우리 모듈 |
|---|---|---|---|
| Init | π_b 로드, π_θ·Q 앙상블·인코더·타깃 초기화 | `RF/scripts/train_residual_td3.py:220-231,365-372` | `rl/agent.py`, `executor/pi05_client.py` |
| 1–6 | warmup: a = a_b + U(±noise), 전이를 D_online에 저장 | `train_residual_td3.py:718-792` | `executor/episode_runner.py` (mode=warmup) |
| (코드) | critic만 warmup | `train_residual_td3.py:925-937` | `rl/learner.py` |
| 8 | a_b ~ π_b(s), a_r ~ π_θ(s, a_b) | `train_residual_td3.py:945-947` | `executor/chunk_scheduler.py`, `rl/actor_server.py` |
| 9 | a = a_b + a_r로 env step | `RF/wrappers/residual_env_wrapper.py:136` | `executor/residual_hook.py` → `safety/` → 로봇 |
| 10 | (s, a_b, a, s', a_b', r, d) 저장 | `train_residual_td3.py:978-991` | `executor/episode_logger.py` → `rl/buffer.py` |
| 11–12 | UTD회 반복: D_offline과 D_online에서 반반 샘플 | `train_residual_td3.py:1027-1043` | `rl/buffer.py`, `rl/learner.py` |
| 13–17 | critic 업데이트: subset min 타깃, n-step | `RF/off_policy/rl/q_agent.py:302-420` | `rl/agent.py: update_critic` |
| 18 | critic 타깃 Polyak | `q_agent.py:636` | `rl/agent.py` |
| 19–20 | actor 업데이트: 앙상블 평균 Q 최대화(지연) | `q_agent.py:424-510`, `train_residual_td3.py:1046` | `rl/agent.py: update_actor` |
| 21 | actor 타깃 Polyak | `q_agent.py:651` | `rl/agent.py` |

## 3. III-C 설계 결정: 논문 값 · 공식 코드 값 · 우리 시작값

| 항목 | 논문 | 공식 코드 (`rlpd.py` / `residual_td3.py` / README 실행) | 우리 시작값 |
|---|---|---|---|
| UTD | >1. 4면 대부분의 이득 (Fig. 6) | 4 / – / 4~8 | 4 |
| n-step | 3 (III-C). 1보다 크게 해야 함 (Fig. 6) | 3 / – / 3~5 | 3 |
| critic LayerNorm | 필수 (III-C, Fig. 5 ablation) | True | True |
| Q 앙상블 / subset | REDQ, subset min (III-C) | 10 / 2 | 10 / 2 |
| actor 지연 | critic 2~8회마다 1회 (III-C) | critic 4회마다 1회 | 4회마다 1회 |
| Polyak τ | 0.005 (III-C) | 0.01 / 0.005 | 0.005 |
| target smoothing | 사용 (III-C) | std = 탐색 std, clip 0.3(정규화) | σ = 0.25·scale, clip 1.5·scale |
| 인코더 | 얕은 ViT + DrQ shift (III-C) | MinViT 84×84, 카메라별, critic loss로만 학습, pad 4 | 동일. 손 B 손목 카메라 1대 |
| 시연 사용 | 대칭 샘플링 50:50 (III-C) | `offline_fraction=0.5`, batch 256 | 50:50, 256 |
| warmup 노이즈 | U(±noise_scale) + a_b (Alg.1 L2-3) | 0.2(정규화) / README 0.05 | U(±0.5·scale) |
| action_scale | 언급 없음 | 0.1 / README 0.2(정규화 공간) | **미터 단위**로 새로 정함 (docs/07 §2, ADR-017) [결정 필요] |
| 탐색 std | – | 0.05 / README 0.025(정규화) | 0.25·scale |
| lr actor / critic | – | 1e-6 / 1e-4 (README 5e-6) | 5e-6 / 1e-4 |
| γ | – | 0.99 / 0.995(긴 horizon) | 0.995 |
| learning_starts | – | 10k step | 약 3k step(약 10 에피소드). docs/07 §6 |
| critic warmup | – | 10k update | 5k update |
| 제어 주기 | sim 20 Hz (IV-A) | – | **30 Hz** (ADR-011) |
| truncation | Alg.1 d_t | 시간 초과도 done(bootstrap 안 함) | 코드와 동일 |

## 4. 실로봇 셋업 (IV-B, V-B)

- 플랫폼: Vega 휴머노이드, 29D **절대 관절 위치 제어**(팔 7×2, 손 6×2, 머리 3). base 정책은 ACT.
- 안전 장치: 손목 F/T 기반 한계와 자기충돌 검사(IV-B). → 우리는 F/T 대신 관절 토크·전류를 쓴다(ADR-012).
- 보상: 운영자가 에피소드마다 성공/실패를 표시하거나 timeout 처리하고, 리셋한다. 보상은 성공 1, 그 외 0이다.
- actor/learner 분리(IV-B)
  - 동기: 높은 UTD 때문에 병목이 모델 업데이트 쪽에 생긴다.
  - 방식: trajectory가 끝나면 learner가 최신 버퍼를 읽어 업데이트하고, 그동안 수집기는 리셋 후 다음 trajectory를 시작한다.
  - 공식 코드에는 이 구조가 **없다** [미확인] (docs/02 §6-4).
- 평가: blind A/B(IV-B "Evaluation protocol")
  1. 장면을 무작위로 정한다.
  2. A/B를 무작위로 배정한다.
  3. 같은 초기 상태에서 둘 다 실행한다.
  4. 끝난 뒤 정체를 공개한다.
- 실측 예산(V-B)
  - WoollyBallPnP: base 14% → 64%. **134 rollout ≈ 15분** 로봇 실행 데이터
  - PackageHandover: 23% → 64%. **343 episode ≈ 76분**

## 5. 한계와 우리에게 주는 의미

- 논문 VI: "cannot discover fundamentally different strategies or skills beyond what the base policy already encodes".
- → 정렬~삽입 구간에서 **π0.5 단독 성공률이 0에 가까우면 RL 효과가 없다.** 12/18 Go/No-go에서 확인한다(`docs/06` §6).
- Filtered BC는 초기 성공률 약 20%에서는 개선되지만 곧 포화한다(V-A). 주된 실패 원인이 정밀도이므로 value 최대화가 필요하다. → 우리 태스크(정밀 삽입)에 잘 맞는다.
- base 정책은 암묵적인 안전 제약 역할도 한다(VI). residual 크기 제한(action_scale)이 실로봇 안전의 핵심 장치다.
- 자동 리셋과 성공 판정이 없는 것이 확장의 병목이다(VI). → 리셋 시간 목표와 절차는 `docs/04` §6에 있다.
