---
reviewer: gemini (gemini-4-neon-high, agy)
type: blind
tag: area_C2
date: 20261215
inputs: [docs/crossval/CODEMAP.md docs/crossval/reviews/_inputs/rby1_resfit/rl/replay.py docs/crossval/reviews/_inputs/rby1_resfit/rl/train.py docs/crossval/reviews/_inputs/rby1_resfit/rl/learner_service.py docs/crossval/reviews/_inputs/rby1_resfit/rl/retention.py docs/crossval/reviews/_inputs/rby1_resfit/executor/exchange.py docs/crossval/reviews/_inputs/rby1_resfit/rl/learner.py docs/crossval/reviews/_inputs/rby1_resfit/configs/rl.yaml docs/crossval/reviews/_prompts/ref/resfit_paper_excerpt.txt]
---

# Pass 1 블라인드 교차검증 보고서 — 영역 C2 (n-step·종료·재개·혼합 샘플링)

## 1. 요약

- **심각도별 개수**: P0 **0건** / P1 **3건** / P2 **7건** / P3 **1건** (총 11건; C2 9건, 인접 영역 C1 2건)
- **실로봇 RL 진입 가능 여부**: **조건부 가능 (P1 2건 수정 후 진입 권장)** — n-step 경계·50:50 샘플링·체크포인트 재개(RNG/optimizer/target/stats)의 핵심 구조에는 P0 결함이 없으나, 온라인 관절이 시연 min/max를 벗어날 때 actor 기울기를 0으로 만들고 critic 입력을 에일리어싱하는 클램프(`C2-02`)와 네트워크/learner 장애 시 `timeout`을 무시하고 무한 대기하는 버그(`C2-01`)를 수정한 뒤 실로봇 학습에 진입해야 한다.

---

## 2. 지적 표

| ID | 심각도 | 영역(A~J) | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| C2-01 | P1 | C2 | `rby1_resfit/executor/exchange.py:175-184, 218-229` | `Exchange.receive()`가 `latest()` 또는 `sync()`의 `RETRYABLE` 예외 발생 시 `timeout`을 완전히 무시하고 무한 루프에 빠짐 | `deadline` 검사는 `exchange.py:228-229`에만 존재하나, `latest()` 예외 처리(`181-184`)와 `sync()` 예외 처리(`221-224`)가 `time.sleep(retry)` 후 `continue`로 `228`행을 건너뜀. learner 미기동·SSH 단절 시 `timeout` 인자가 동작하지 않음 | `[정적 확인]` | `while` 루프 상단과 `except RETRYABLE` 내부 모두에서 `deadline`을 검사해 `TimeoutError`를 발생시키고, `sleep` 시간도 남은 `deadline` 이하로 제한 |
| C2-02 | P1 | C1 | `rby1_resfit/rl/learner.py:127-133, 292-293, 354, 398` | `_normalize_action()`이 시연 min/max 범위에서 `[-1, 1]`로 하드 클램프하여, 시연 범위를 벗어난 온라인 행동의 actor 기울기가 0이 되고 critic 입력이 에일리어싱됨 | `Statistics.fit`(`learner.py:127-133`)은 여유 마진 없이 시연의 정확 min/max로 `action_center`/`action_half_range`를 정의하고, `_normalize_action`(`293`)이 `.clamp(-1, 1)`을 적용. 온라인 시작 자세나 residual 보정이 시연 경계를 조금만 넘어도 (1) `_policy_action`(`354`)에서 actor gradient=0, (2) `critics`(`398`)가 경계 직후 안전 행동과 F8 유발 큰 이탈을 동일한 `±1.0`으로 인식 | `[정적 확인]` | `_normalize_action`의 `.clamp(-1, 1)`을 제거(critic에 LayerNorm이 이미 존재)하거나 z-score 정규화 / 충분히 넓은 범위(예: `[-5, 5]`) 클램프로 교체 |
| C2-03 | P1 | C2 | `rby1_resfit/rl/train.py:134-138, 210-220` | `train()` 재실행/재개 시 기존 중간 체크포인트(`.epNNNNNN.pt`)와 충돌해 학습 도중 `FileExistsError` 크래시 | `train.py:210`은 최종 `output` 존재 여부만 검사하지만, `219-220`에서 10에피소드마다 저장하는 `output.with_name(f"{output.stem}.ep{i+1:06d}.pt")`는 `Trainer.save`의 `path.hardlink_to`(`138`)를 사용. 이전 실행이 `ep000010.pt` 저장 후 중단되고 이전 체크포인트에서 같은 `--output`으로 재개하면 10에피소드 학습 뒤 크래시 | `[정적 확인]` | `train()` 시작 시 생성될 중간 체크포인트 경로들의 사전 충돌을 검사하거나, 명시적으로 별도 출력 경로를 요구하도록 사전 검증 추가 |
| C2-04 | P2 | C2 | `rby1_resfit/rl/replay.py:62, 129-136, 258-259` | (a) timeout(`truncated=True`, `F7`)을 무조건 terminal(`discount=0.0`, bootstrap 없음)로 처리하며 관측에 경과 시간이 없음 (b) `Episode`가 `truncated=True, failure_code=""` 조합을 검증 누락 | (a) `replay.py:259`는 `ep.terminated`/`ep.truncated`를 구분하지 않고 `end == len(ep)`이면 `discount=0.0`을 설정(`replay.py:62` 주석상 의도적이나, 시간 정보가 없는 상태에서 timeout을 `d=1`로 두면 포트 근접 상태의 Q값이 에피소드 중반과 timeout 시점에 충돌; `docs/07` 의도와 대조 필요). (b) `replay.py:135`의 `(failure_code == "F7") != truncated` 검사가 `if self.failure_code:`(`129`) 안에 있어 빈 문자열이면 통과 | `[의심]` | (a) `docs/07`에서 timeout의 bootstrap 여부를 확인하고, bootstrap이 의도라면 `end == len(ep) and ep.terminated`일 때만 `0.0`으로 수정 (b) `if self.truncated and self.failure_code != "F7":` 검사를 `if self.failure_code:` 밖으로 이동 |
| C2-05 | P2 | C2 | `rby1_resfit/executor/exchange.py:59-61, 208-217, 255-258` | 로컬 모드 `_copy()` 재시도 실패 시 `.tmp` 파일이 계속 누수되고, `binding.json` 최초 생성이 비원자적임 | `_copy()`(`exchange.py:59-61`)는 `delete=False` 임시 파일을 만든 뒤 `shutil.copyfile` 실패(`FileNotFoundError` 등) 시 삭제하지 않아, learner 대기 중 2초마다 `cache/actor/*.tmp`가 누적됨(`215-217`, `255-258`도 예외 시 동일). `binding.json` 최초 생성(`209-210`)은 `pin.open("x")`에 직접 `json.dump`하여 중간 중단 시 손상된 JSON이 남아 영구 실패. `fsync`도 누락 | `[정적 확인]` | `exchange.py:152-160`과 동일하게 `try/finally`로 실패 시 임시 파일 `unlink(missing_ok=True)` 처리, `flush()`+`os.fsync()` 추가, `binding.json` 최초 생성도 임시 파일+`hardlink_to`로 원자화 |
| C2-06 | P2 | C2 | `rby1_resfit/rl/learner_service.py:100-101, 128-153` | `Service` 정상 재시작 시 이미 유효한 `actor/epNNNNNN.pt`와 `latest.json`을 덮어쓰고 `learner_log.jsonl`에 허위 레코드를 추가 | `learner_service.py:101`이 `resume` 여부와 무관하게 `_publish(self.done, None, 0.0, {}, save=False)`를 무조건 호출하여 기존 `latest.json`의 `episode_id`를 `null`, `learner_seconds`를 `0.0`으로 덮어쓰고 `learner_log.jsonl`에 중복 에피소드 행을 기록 | `[정적 확인]` | `actor/latest.json`과 `actor/ep{self.done:06d}.pt`가 이미 존재하고 `run_id`/`episodes`/`updates`/`steps`/`sha256`이 일치하면 재발행을 생략 |
| C2-07 | P2 | C2 | `rby1_resfit/rl/retention.py:17-44` | `best_evaluated()`가 1회 평가(`valid=1`, 1/1=100%)만으로 기존 다회 평가 최고 체크포인트를 삭제시킬 수 있고, `keep(latest=0)`에 슬라이스 버그가 있음 | `retention.py:27-29`는 `valid < 1`만 걸러내고 `success / valid` 단순 비율로 비교하므로, 평가 중단이나 중간 `publish_scores()`로 `1/1`이 기록되면 `19/20` 최고 체크포인트의 `ckpt/`·`actor/`가 영구 삭제됨. 또한 `eval_scores.json` 손상/키 누락 시 `Service._publish`가 크래시해 재시작 루프 유발. `keep()`(`40`)는 `latest=0`이면 `numbers[-0:]`이 전체를 반환하고 `every<=0`이면 `ZeroDivisionError` | `[정적 확인]` | `best_evaluated`에 최소 평가 횟수 기준(또는 완료된 eval 라운드만 반영) 및 JSON/키 예외 방어 추가; `keep()`에서 `latest >= 1`, `every >= 1` 검증 |
| C2-08 | P2 | C1 | `rby1_resfit/rl/learner.py:36-38, 348-351`, `rby1_resfit/configs/rl.yaml:14-15` | `noise_clip = 1.5`(`target_noise = 0.25` 대비 `6σ`)로 설정되어 target policy smoothing 노이즈 클립이 사실상 무효화됨 | `learner.py:349-351`에서 `unit ∈ [-1, 1]` 공간의 `N(0, 0.25)` 노이즈를 `[-1.5, 1.5]`로 클립한 뒤 다시 `[-1, 1]`로 클립. `|N(0, 0.25)| > 1.5` 확률은 `~2e-9`이며 TD3 표준(`σ=0.2, clip=0.5`)과 달리 노이즈 클립이 전혀 작동하지 않음(`1.5 * target_noise = 0.375`를 의도한 혼동으로 보임) | `[정적 확인]` | `docs/07` 설계 의도를 확인해 `noise_clip`을 `unit` 공간 기준 `0.5`(TD3 표준) 또는 `0.375`(`1.5σ`)로 조정하고 주석 단위 명확화 |
| C2-09 | P2 | C2 | `rby1_resfit/rl/train.py:115-117`, `rby1_resfit/rl/replay.py:169-172` | (a) `Trainer.save()`가 `git` 미설치 환경에서 `FileNotFoundError`로 크래시하며 스탬프 폴백 미사용 (b) `Episode.save()`에 `os.fsync()` 누락 | (a) `train.py:115-117`은 `subprocess.run(["git", ...], check=False)`만 써서 `git` 바이너리 부재 시 `FileNotFoundError`를 잡지 못하며 `tools/deploy_stamp.py`도 참조하지 않음(§2 보충). (b) `replay.py:171-172`는 `tmp.flush()`만 호출하고 `os.fsync(tmp.fileno())` 없이 `hardlink_to` 수행(`train.py:137`과 불일치) → UPC 전원 차단 시 빈/손상 `.npz` 위험 | `[정적 확인]` | (a) `git` 호출을 `try/except OSError`로 감싸고 `deploy_stamp.stamped_version` 폴백 적용 (b) `Episode.save`에 `os.fsync(tmp.fileno())` 추가 |
| C2-10 | P2 | C2 | `rby1_resfit/executor/exchange.py:180, 218-227` | `Exchange.receive()`가 `sync()`보다 `latest()`를 먼저 호출하고 `max_lag=1`이면 재조회 없이 즉시 반환하여, 빠른 learner에서도 항시 1에피소드 지연이 고정될 수 있음 | `exchange.py:180`에서 `latest()`로 `n`을 읽은 뒤 `220`에서 `sync()`를 수행하고, `226`에서 `len(files) - n <= 1`이면 `latest()`를 다시 읽지 않고 직전 스냅숏을 반환. 호출자(`robot_run.py`)가 리셋 전 `sync()`를 선행 호출하지 않으면 learner가 리셋보다 빨라도 최신 스냅숏을 못 받음 | `[의심]` | `robot_run.py`에서 에피소드 종료 직후(리셋 전) `exchange.sync()`를 선행 호출하는지 확인하고, `receive()`도 이미 바인딩된 상태라면 `sync()` 후 `latest()`를 조회하도록 순서 정리 |
| C2-11 | P3 | C2 | `rby1_resfit/rl/train.py:132, 189` | `prepare()`의 `device.startswith("cuda")`가 `torch.device` 객체 전달 시 `AttributeError` 발생 | `train.py:132`는 `self.learner.device.type == "cuda"`를 쓰지만 `189`는 `device.startswith("cuda")`로 문자열을 가정 | `[정적 확인]` | `train.py:189`를 `trainer.learner.device.type == "cuda"`로 통일 |

---

## 3. Pass 2 결과

해당 없음

---

## 4. 사양 재검토

해당 없음

---

## 5. 커버리지 표

| 체크리스트 항목 | 확인함/못함 | 방법(정적 읽기, 첨부 범위) |
|---|---|---|
| 버퍼 튜플 `(s, a_b, a, s', a_b', r, d)`가 실제로 그 스텝에 실행된 값인가 | 부분 확인 | 정적 읽기 (`replay.py:55-160, 247-260`, `train.py:59-94`). 버퍼 인덱싱·불변성·형상 검증은 정상. 단, 실행기(`episode_runner.py`) 및 사전계산(`precompute_base_actions.py`)이 미첨부되어 실제 저장되는 `base`/`action` 단위·값 일치 여부는 미확인 |
| n-step return이 에피소드 끝, timeout, F8, 무효 처리에서 올바르게 끊기는가. timeout의 terminal/bootstrap 여부 | 부분 확인 | 정적 읽기 (`replay.py:62, 115-137, 247-260`, `train.py:81-94`). 에피소드 경계 절단·F8(보상 0 포함) 정상. timeout은 `discount=0.0` 처리(`C2-04`, `docs/07` 미첨부로 의도 대조 미완). 무효 필터링은 실행기 미첨부 |
| target policy smoothing 노이즈와 클립이 residual 공간에서 적용되는가 | 확인함 (결함 발견) | 정적 읽기 (`learner.py:36-38, 345-355`, `configs/rl.yaml:14-15`). residual `unit` 공간 적용은 맞으나 `noise_clip=1.5`가 사실상 무효(`C2-08`) |
| REDQ: target은 무작위 부분집합 min, actor 업데이트는 전체 앙상블 평균인가 | 확인함, 문제 없음 | 정적 읽기 (`learner.py:372-379, 421-422`). `subset = torch.randperm(E)[:subset_size]`의 `amin(0)`과 `self.critics(x, left).mean()` 일치 |
| LayerNorm 위치, delayed actor 주기, Polyak τ, UTD 계산(새 스텝 수 × UTD)이 맞는가 | 확인함, 문제 없음 | 정적 읽기 (`learner.py:210-245, 406-427`, `train.py:95-110`). Critic trunk·각 head hidden layer마다 `Linear→LayerNorm→SiLU`, `policy_delay=4`, `tau=0.005`, `utd * (self.steps - max(before, learning_starts))` 일치 |
| 오프라인:온라인 50:50 샘플링이 온라인 데이터가 아주 적을 때 어떻게 동작하는가 | 확인함, 문제 없음 | 정적 읽기 (`replay.py:228-280`, `train.py:94-105`). 복원 추출(`rng.integers`)이므로 `len(online) < batch_size // 2`여도 크래시 없이 50:50 유지되며, 기본 `learning_starts=3000` 이후 학습 개시 |
| 정규화 통계(자세 오차 z-score 등)가 체크포인트와 함께 저장되고 eval·실행·재개 시 같은 값을 쓰는가 | 확인함 (관련 결함 발견) | 정적 읽기 (`learner.py:90-136, 286-293, 454-503`, `train.py:186`). `Statistics`가 전체/actor 체크포인트에 float32 기반으로 저장·복원되어 동일 값 사용. 단 `_normalize_action`의 `[-1, 1]` 클램프 결함 발견(`C2-02`) |
| warmup·critic 사전학습 카운터가 재개 후에도 이어지는가. 재개 시 optimizer, target network, RNG 상태가 복원되는가 | 확인함 (관련 결함 발견) | 정적 읽기 (`train.py:112-206`, `learner.py:443-474`, `learner_service.py:80-101`). `updates`, `warmup_updates`, `steps`(이력 재생), `actor/critic_opt`, `target_actor/critics/encoder`, `rng`/`torch_rng`/`cuda_rng` 모두 저장·복원됨. 단 `train()` 중간 파일 충돌(`C2-03`), `Service` 재시작 덮어쓰기(`C2-06`), `device` 타입 불일치(`C2-11`) 발견 |
| 상시 learner, 스냅숏 검증·지연, retention 정책 | 확인함 (결함 발견) | 정적 읽기 (`learner_service.py`, `retention.py`, `exchange.py`). `C2-01`, `C2-05`, `C2-06`, `C2-07`, `C2-10` 발견 |
| residual 출력 0 → `q_cmd == a_base`, 회전 플래그 off → 회전 성분 0 | 확인함, 문제 없음 | 정적 읽기 (`learner.py:76-84, 139-170, 271-272`). `actor[-1]` 0 초기화 및 `width==3` 분기로 정확히 0 유지 |
| 알고리즘 수치(γ, n, UTD 등)와 논문 III-C·공식 코드 대조 | 부분 확인 (C1 주 범위) | 정적 읽기 (`configs/rl.yaml`, `resfit_paper_excerpt.txt`). `n=3`, `UTD>1`, `τ=0.005`, `delayed actor(2-8)`, `50:50` 일치. 공식 코드 기본값 및 `docs/07` 근거는 미첨부 |

---

## 6. 확인하지 못한 것과 이유

1. **`docs/07` (RL 설계 문서) 미첨부**: `C2-04`(timeout을 `discount=0.0`으로 둘지 bootstrap할지) 및 `C2-08`(`noise_clip=1.5`의 의도)이 설계 문서와 일치하는지 대조하지 못함.
2. **`rby1_resfit/executor/episode_runner.py`, `rby1_resfit/executor/robot_run.py`, `rby1_resfit/safety/checks.py` 미첨부**:
   - 실제 실행기가 `Episode`에 기록하는 `(state, base, action)`이 delta→absolute 변환 및 안전 클립 이후 실제 송신 값과 일치하는지.
   - `F8`(안전 한계 위반)이 스텝 0(송신 전)에서 발생할 때 `len(action) == 0`을 어떻게 처리하는지, 시스템 결함(`SystemFault`)이 `online/`에 저장되지 않고 무효로 제외되는지.
   - `robot_run.py`가 에피소드 종료 직후(리셋 전) `exchange.sync()`를 선행 호출하는지(`C2-10` 확인 필요), 그리고 `cycle_log.jsonl`의 `trial["snapshot"]`이 항상 basename(`epNNNNNN.pt`)인지 경로인지.
3. **`rby1_resfit/data/precompute_base_actions.py`, `rby1_resfit/executor/pi05_client.py` 미첨부**:
   - 동기 실행기의 `a_base`와 사전계산 `a_base`가 동일 관측 열에서 일치하는지, 전체 시연(80개)에서 정렬 구간 시작 시 `chunk_idx` 위상이 `np.arange(len(ep)) // PREFIX` 조건(`train.py:66`)과 어떻게 맞춰지는지.
4. **`rby1_resfit/safety/config.py`, `configs/safety.yaml` 미첨부**: `safety.yaml` placeholder 거부 동작.
5. **ResFiT 공식 코드 원문 미첨부**: 논문 III-C·V-B 발췌만 첨부되어 공식 코드의 기본 하이퍼파라미터(특히 `noise_clip`, `critic_warmup`, `action` 정규화 방식)와 직접 대조하지 못함.

---

## 7. 재현 테스트 코드

### `C2-04`: timeout(`truncated=True`) 에피소드의 `discount=0.0` 처리 및 `failure_code=""` 검증 누락

```python
import unittest
import numpy as np

from rby1_resfit.rl.replay import Episode, Replay


def _make_episode(*, steps=5, terminated=False, truncated=True, failure_code="F7", reward_last=0.0):
    t = steps
    rot = np.broadcast_to(np.eye(3, dtype=np.float32), (t + 1, 3, 3)).copy()
    reward = np.zeros(t, dtype=np.float32)
    reward[-1] = reward_last
    return Episode(
        state=np.zeros((t + 1, 16), dtype=np.float32),
        base=np.zeros((t + 1, 16), dtype=np.float32),
        action=np.zeros((t, 16), dtype=np.float32),
        reward=reward,
        terminated=terminated,
        truncated=truncated,
        images=np.zeros((t + 1, 3, 84, 84), dtype=np.uint8),
        pose_error=np.zeros((t + 1, 6), dtype=np.float32),
        jpinv=np.zeros((t + 1, 7, 3), dtype=np.float32),
        rotation=rot,
        checkpoint_id="pi05-test",
        episode_id="000001",
        dx_res=np.zeros((t, 3), dtype=np.float32),
        chunk_idx=np.arange(t, dtype=np.int64) // 20,
        failure_code=failure_code,
        calibration_id="cal-1",
        source="online",
    )


class TestC2_04TimeoutAndValidation(unittest.TestCase):
    def test_timeout_truncated_episode_does_not_bootstrap(self):
        # timeout(truncated=True, terminated=False) 마지막 스텝에서
        # bootstrap(discount=gamma)을 기대한다면 아래 assert가 실패한다.
        ep = _make_episode(steps=1, terminated=False, truncated=True, failure_code="F7")
        replay = Replay(capacity=100, n_step=3, gamma=0.995)
        replay.add(ep)
        batch = replay.sample(1, np.random.default_rng(0))
        # 현재 구현은 0.0을 반환함. 문서/의도가 timeout bootstrap이라면 이 assert가 실패.
        self.assertAlmostEqual(float(batch["discount"][0]), 0.995, places=6)

    def test_truncated_without_failure_code_is_rejected(self):
        # replay.py:135의 "F7 must correspond to a timeout" 불변식이
        # failure_code=""일 때 우회되는 결함을 검증.
        with self.assertRaises(ValueError):
            _make_episode(steps=2, terminated=False, truncated=True, failure_code="")


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**:
  - `test_timeout_truncated_episode_does_not_bootstrap`: 현재 코드에서 `batch["discount"][0] == 0.0`이므로 `assertAlmostEqual(..., 0.995)`가 실패한다(`docs/07`에서 timeout bootstrap이 의도라면 결함, `d=1`이 의도라면 해당 테스트는 사양 확인용).
  - `test_truncated_without_failure_code_is_rejected`: 현재 코드는 `ValueError`를 발생시키지 않고 통과하므로 `assertRaises(ValueError)`가 실패하면 검증 누락 결함 재현.

---

### `C2-10`: `Exchange.receive(..., max_lag=1)`가 `sync()` 후 `latest()`를 재조회하지 않아 빠른 learner 스냅숏을 놓치는 동작

```python
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

from rby1_resfit.executor.exchange import Exchange
from rby1_resfit.rl.learner import LearnerConfig
from rby1_resfit.rl.learner_service import Service
from rby1_resfit.rl.replay import Episode
from rby1_resfit.rl.train import Schedule, digest


def _make_ep(ep_id, source, *, reward_last=1.0, dx=False, failure_code=""):
    t = 4
    rot = np.broadcast_to(np.eye(3, dtype=np.float32), (t + 1, 3, 3)).copy()
    reward = np.zeros(t, dtype=np.float32)
    reward[-1] = reward_last
    return Episode(
        state=np.zeros((t + 1, 16), dtype=np.float32),
        base=np.zeros((t + 1, 16), dtype=np.float32),
        action=np.zeros((t, 16), dtype=np.float32),
        reward=reward,
        terminated=True,
        truncated=False,
        images=np.zeros((t + 1, 3, 84, 84), dtype=np.uint8),
        pose_error=np.zeros((t + 1, 6), dtype=np.float32),
        jpinv=np.zeros((t + 1, 7, 3), dtype=np.float32),
        rotation=rot,
        checkpoint_id="pi05-test",
        episode_id=ep_id,
        dx_res=np.zeros((t, 3), dtype=np.float32) if dx else None,
        chunk_idx=np.arange(t, dtype=np.int64) // 20,
        failure_code=failure_code,
        calibration_id="cal-1",
        source=source,
    )


class TestC2_10ExchangeSyncBeforeLatest(unittest.TestCase):
    def test_receive_returns_stale_snapshot_even_if_learner_processes_sync_immediately(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            demos = root / "demos"
            demos.mkdir()
            demo = _make_ep("demo_000001", "demo", reward_last=1.0, dx=False)
            demo.save(demos / "demo_000001.npz")
            (demos / "manifest.json").write_text(
                '{"prefix": 20, "task": "t", "checkpoint_id": "pi05-test", '
                '"calibration_id": "cal-1", "rotation_axes": [], '
                '"episodes": [{"id": "demo_000001", "transitions": 4}]}'
            )
            cfg_path = root / "rl.yaml"
            cfg_path.write_text(
                "learner:\n  hidden_dim: 16\n  embed_dim: 16\n  ensemble_size: 2\n  subset_size: 2\n"
                "training:\n  batch_size: 2\n  n_step: 2\n  capacity: 100\n  utd: 1\n"
                "  learning_starts: 100\n  critic_warmup: 0\n"
            )
            remote = root / "remote"
            service = Service(remote, demos, device="cpu", config=cfg_path)
            anchor = torch.load(remote / "ckpt/ep000000.pt", weights_only=True, map_location="cpu")

            upc_online = root / "upc_online"
            upc_online.mkdir()
            _make_ep("000001", "online", reward_last=1.0, dx=True).save(upc_online / "000001.npz")

            ex = Exchange(str(remote), root / "cache")
            orig_sync = ex.sync

            def sync_and_instant_learn(folder, name):
                orig_sync(folder, name)
                service.poll()  # learner가 sync 직후 즉시 ep000001.pt 발행

            ex.sync = sync_and_instant_learn
            data, _ = ex.receive(upc_online, anchor, max_lag=1, timeout=5.0, say=lambda *_: None)
            # sync() 직후 ep000001.pt가 이미 발행되었으나, receive()는 sync 전 읽은 ep000000.pt를 반환함
            self.assertEqual(data["episodes"], 1)


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `sync()` 직후 `service.poll()`이 즉시 `ep000001.pt`를 발행했음에도 `Exchange.receive(..., max_lag=1)`는 `sync()` 이전에 읽은 `ep000000.pt`(`data["episodes"] == 0`)를 반환하여 `assertEqual(data["episodes"], 1)`이 실패한다. (`robot_run.py`가 리셋 전 `sync()`를 선행 호출하지 않는 구조라면 항시 1에피소드 지연이 고정되는 결함임을 확인.)

