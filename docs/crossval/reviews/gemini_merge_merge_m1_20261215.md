---
reviewer: gemini (gemini-4-neon-high, agy)
type: merge
tag: merge_m1
date: 20261215
inputs: [docs/crossval/reviews/_prompts/pass1_digest_m1.md docs/merge/plan.md docs/crossval/claude_self_review.md]
---

## 1. 요약

- **Pass 2 신규 지적 심각도별 개수**: **P0 0건 / P1 2건 / P2 2건 / P3 0건** (총 4건: `[정적 확인]` 2건, `[의심]` 2건)
- **Pass 1 지적(39건) 재평가 요약**: **유지 32건 / 변경 7건 / 철회 0건** (중복 제외 핵심 미해결 P0 4축: `RecordingRby1` DB 쓰기 미차단[`A-01`], `zero_required`·`invalid residual` F8 삼킴 및 `NaN` 우회[`A-02`/`B-02`], π0.5 그리퍼 비클립[`A-03`], `_normalize_action` 시연 min/max 하드 클립[`B-01`/`C1-01`/`C2-02`])
- **실로봇 RL 진입 가능 여부**: **불가** — 통합 계획(`docs/merge/plan.md`)이 완료·해결로 전제한 DB 쓰기 차단(`A-01`), F8 분류(`A-02`/`B-02`/`A-05`/`B-03`), `exchange` 대기 계약(`M1-01`/`C2-01`)이 실제 코드와 어긋나 있고, 교차검증으로 미룬 `_normalize_action` 클립(`B-01`/`C1-01`/`C2-02`)·단일 작업공간 박스 충돌(`B-09`)·watchdog 선제 정지 후 `cancel_control` 예외 전파(`A-09`)가 모두 미해결 상태다.

---

## 2. 지적 표 (Pass 2 신규 지적)

| ID | 심각도 | 영역(A~J) | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| M1-01 | P1 | C2 / G | `docs/merge/plan.md` (§2 교환 대기, §5 X N4/Y B1), `rby1_resfit/executor/exchange.py:175-184, 218-229` | 통합 계획은 `exchange.receive()`의 `timeout`을 제거하고 운영자 `q`로만 종료하는 무기한 대기(Y 동작)를 X 코드에 이식하기로 했으나, 실제 `exchange.py`는 `deadline`/`TimeoutError`를 남긴 채 `RETRYABLE` 예외 분기에서만 이를 건너뛰어 양쪽 계약(느린 learner 무기한 대기 및 유한 `timeout` 준수)을 모두 위반함 | `plan.md` §2("무기한 대기, 운영자 `q`로 끝냄")·§5("`exchange.receive`의 timeout을 없앤다... 운영자 `q`로만 끝낸다")와 달리, Pass 1 `C2-01`에서 `exchange.py:228-229`의 `deadline` 검사가 잔존하고 `181-184`·`221-224`가 `continue`로 이를 우회함이 확인됨. `robot_run.py`의 `timeout` 전달값 및 `receive()` 내 운영자 `q` 중단 연동 여부는 원문 미첨부로 추가 확인 필요 | `[의심]` | `plan.md` §5에 맞춰 `receive()`에 운영자 중단 콜백(`abort` 등)을 추가하고 기본값을 무기한 대기(`timeout=None`)로 정리하되, 유한 `timeout`이 주어지면 `RETRYABLE` 분기에서도 동일하게 `deadline`을 검사 |
| M1-02 | P1 | A / B | `docs/merge/plan.md` (§4 N1), `docs/crossval/claude_self_review.md` (§1 B), `rby1_resfit/executor/pi05_client.py:138-140`, `rby1_resfit/rl/learner.py:162-170`, `rby1_resfit/executor/episode_runner.py:217, 220-221` | Mock π0.5 서버가 `float32` 응답을 고정 반환해 e2e 6(`zero` 비트 동일 검사)을 통과시키지만, 클라이언트가 `float32` 변환을 강제하지 않아 실제 `rby1-openpi` 서버가 `float64`를 반환할 때 `compose_action`(`float32`)과 `np.array_equal`이 전 스텝 실패하는 결함(`B-05`)을 종단 검증이 가림 | `plan.md` §4 N1("응답은 float32 [40,16] 절대 목표")과 `claude_self_review.md` §1 B("e2e 6" 근거)에 비해, Pass 1 `A-03`은 `pi05_client.py:138`이 shape·finiteness만 검사한다고 보고했고 `B-05`는 `compose_action`이 `float32`를 반환해 `episode_runner.py:217,220-221`의 `np.array_equal`과 충돌할 위험을 지적함. 실제 `pi05_client.py`의 dtype 캐스팅 여부는 원문 미첨부 | `[의심]` | `pi05_client.py`에서 수신 chunk를 `np.asarray(..., dtype=np.float32)`로 명시 고정하고, `compose_action`도 입력 `base`의 dtype과 비수정 채널 원본값을 보존하며, `float64` 응답 단위 테스트를 추가 |
| M1-03 | P2 | B / C1 | `docs/merge/plan.md` (§2 target noise/clip), `docs/crossval/claude_self_review.md` (§1 C), `rby1_resfit/rl/learner.py:36-38, 335-351`, `rby1_resfit/configs/rl.yaml:14-15` | 공식 ResFiT의 `target_noise / noise_clip = 0.05 / 0.3`을 단위 공간 `[-1, 1]`에서 근거 없이 일괄 5배 확대(`0.25 / 1.5`, 탐색 노이즈 `0.25`)한 채 통합에서 보류함으로써, `noise_clip` 무력화(`B-07`/`C1-02`/`C2-08`)뿐 아니라 5배 증폭된 탐색·타깃 노이즈가 30 Hz 안전 한계 충돌(`B-08`)과 Q 타깃 과도 평활화를 동시에 악화시킴 | `plan.md` §2가 공식값 `0.05 / 0.3` 대비 통합본 `0.25 / 1.5 / 0.25`를 명시하고도 "변경 없음"으로 보류함. `claude_self_review.md` §1 C 역시 `1.5 > 1.0`(단위 공간 반폭 초과) 및 5배 확대의 타당성을 점검하지 못함 | `[정적 확인]` | `target_noise`·`exploration_noise`를 공식값(`0.05`~`0.1`) 또는 파일럿 `port_speed_mps`·`step_rad` 한계 내 값으로 재산정하고, `noise_clip`은 `2~2.5σ`(최대 `0.5`) 이하로 축소 |
| M1-04 | P2 | A | `docs/merge/plan.md` (§1 "버리는 구현"), `rby1_resfit/executor/session.py:138-142` | 통합 계획에서 폐기하기로 확정한 `session.FullTaskPreview`가 실제 코드에서 삭제되지 않고 잔존하며 회전 축 미지원 버그(`A-10`)를 안고 있음(문서-코드 불일치) | `plan.md` §1 "버리는 구현" 마지막 행은 `session.FullTaskPreview`를 "실행 경로가 아니다. `full` 단계가 대신한다"며 버림으로 기재했으나, Pass 1 `A-10`에서 `rby1_resfit/executor/session.py:138-142`에 `FullTaskPreview.propose`가 그대로 남아 `np.zeros(3, np.float32)`를 하드코딩함이 확인됨 | `[정적 확인]` | `plan.md` 결정대로 `FullTaskPreview`를 제거하고 관련 테스트를 `robot_run full`/`collect(full_task=True)` 경로로 이전(유지해야 한다면 `plan.md` 갱신 및 `A-10` 수정) |

---

## 3. Pass 2 결과

### (a) 동의하지 않는 통합 결정

1. **Y의 단일 작업공간 박스(`safety.yaml`) + 엄격한 `safety_digest` 단계 사슬 위에 X의 `full_task`(`robot_run full`)를 접합한 결정 (`plan.md` §1 15·16행, §5 단계 강제)**
   - Y의 `safety.yaml`은 정렬 구간 전용(전체 작업은 mock 미리보기뿐)으로 설계된 단일 `left_min`/`left_max` 박스다. 여기에 X의 실시간 `full_task`를 얹고 `safety_digest` 변경 시 `dry`부터 단계를 초기화하도록 묶은 결과, 정렬용 좁은 박스(±4 cm)를 쓰면 `full`의 책상 집기·재파지가 즉시 F8로 막히고, 박스를 넓히면 RL 정렬 학습의 작업공간 안전이 무력화되며, `safety.yaml`을 바꿔 쓰면 단계 사슬이 깨진다(`B-09`). 정렬 박스와 전체 작업 박스를 분리하지 않은 채 Y 스키마를 그대로 채택한 근거가 약하다.

2. **X `exchange.py`·`learner_service.py`·`retention.py`를 채택하고 Y의 구현을 버리면서, Y의 대기 동작 이식을 불완전하게 처리한 결정 (`plan.md` §1 18행, §2 교환 대기, §5 X N4/Y B1)**
   - X의 `run_id`·`sha256`·롤백 감지를 택한 방향 자체는 타당하나, 통합 과정에서 Y의 무기한 대기 동작이 깔끔히 이식되지 못해 `timeout` 잔존+우회 모순(`M1-01`/`C2-01`)이 생겼고, X 쪽 구현 결함인 `_copy()` `.tmp` 누수·`binding.json` 비원자 생성(`C2-05`), `Service` 재시작 시 `latest.json` 덮어쓰기(`C2-06`), `best_evaluated()` 1회 평가(`1/1`)로 최고 체크포인트 삭제(`C2-07`), `latest()` 선조회 고정 지연(`C2-10`)이 그대로 유입되었다.

3. **`collect()`의 F8 분류 수정에서 불변식 위반·송신 전 거부·물리 정지를 단일 `Rejected` 경로로 통합한 결정 (`plan.md` §1 6행, §5 F8 분류·Y B17)**
   - 첫 명령 이후 `Rejected`를 일괄 F8로 저장하도록 통합하면서, 소프트웨어 불변식 위반(`zero_required` 위반, 오른팔·그리퍼 누출, `clip_q`/한계 초과)까지 `Rejected`로 던져 `t >= 1`에서 F8 에피소드로 삼켜지는 P0 결함(`A-02`/`B-02`)을 만들었다. 또한 송신 전 `check()` 거부(`proposal_t` 미송신)를 별도 처리하지 않아 직전 안전 행동 `a_{t-1}`에 F8이 오귀속되는 결함(`A-05`/`B-03`)이 남았다.

4. **Y의 `HoldRby1` 채택 시 플러그인의 텔레옵 스타트업 램프를 분리하지 않고, X의 `cancel_control`·독립 watchdog 결합 시 멱등성을 검증하지 않은 결정 (`plan.md` §0, §1 12행, §2)**
   - 시연 동역학 일치(ADR-008)를 위해 Y 플러그인 경로(`0.07 s / ×30`)를 고른 근거는 유효하나, 텔레옵용 스타트업 램프(`_ramp_minimum_time`)가 RL 에피소드 실행 경로에 남아 1회차·`restart_ramp()` 직후 동역학이 달라지는 문제(`A-06`)를 간과했다. 또한 ADR-036(`cancel_control`)과 ADR-037(독립 watchdog)을 Y `HoldRby1` + `episode_runner.py:311-312` `finally: env.stop()`에 결합하면서, watchdog이 먼저 정지시킨 뒤 `cancel_control()`이 `False`를 반환할 때 `SystemFault`로 정상 F8이 덮어씌워지는 경로(`A-09`)를 막지 못했다.

5. **공통 기반(`a24e451`) `rl/learner.py`의 알려진 공식 대비 차이(X B5 `normalization.py:71`, `noise 0.25/1.5`)를 "변경 없음"으로 보류한 결정 (`plan.md` §0, §2, §5)**
   - 두 브랜치가 같은 기반을 공유한다는 이유로 학습기 핵심을 저위험으로 취급하고, 공식 코드(`normalization.py:71`, `0.05/0.3`)와의 명백한 괴리를 보류했다. Pass 1 B·C1·C2 모두 `_normalize_action().clamp(-1, 1)`이 시연 경계 밖에서 actor 기울기 소실과 critic 에일리어싱을 일으키는 P0 결함(`B-01`/`C1-01`/`C2-02`)임을 확인했고, `noise_clip = 1.5`는 단위 공간에서 무효(`B-07`/`C1-02`/`C2-08`, `M1-03`)임이 드러났다.

---

### (b) Claude 자체 검토가 "문제 없음"이라 했지만 Pass 1에서 문제를 찾은 항목

| 자체 검토 영역 및 주장 (`claude_self_review.md` §1) | Pass 1 / Pass 2에서 발견된 실제 문제 |
|---|---|
| **F 안전**: "DB 저역통과는 읽기만 하고 5.0이 아니면 시작하지 않는다" (`plan.md` §4 N5도 `RecordingRby1`·`HoldRby1` 모두 오버라이드 예정) | **`A-01` (P0)**: `HoldRby1`만 `configure()`를 덮어썼고, `RecordingRby1`(`recording_rby1.py:56-104`)은 누락되어 녹화 접속 시 `set_parameter` DB 쓰기 위험이 남아 있음 |
| **B residual 합성**: "보정 0이면 송신값이 base와 비트 단위로 같다(e2e 6). 오른팔·그리퍼는 `torch.cat`으로 그대로 둔다" | **`A-02` / `B-02` (P0)**: `t >= 1`에서 `zero_required` 위반·비수정 채널 변경이 `Rejected`로 잡혀 F8로 삼켜지고 `dx` `NaN` 검사가 누락됨. **`B-05` / `M1-02` (P1)**: `compose_action`이 `float32`를 반환해 실제 π0.5가 `float64` 응답 시 `np.array_equal`이 전 스텝 실패하나 mock 서버(`float32`)가 이를 가림 |
| **B residual 합성**: "안전 모듈이 거부하면 그 스텝은 F8로 끝나므로 학습 신호를 조용히 바꾸지는 않는다고 판단했다" | **`A-05` / `B-03` (P1)**: 송신 전 `check()` 거부 시 위반한 `(s_t, proposal_t, dx_t)`가 저장되지 않고 직전 안전 행동 `a_{t-1}`에 F8(`r=0, terminated=True`)이 오귀속됨. **`B-01` / `C1-01` / `C2-02` (P0)**: `_normalize_action`의 시연 min/max `.clamp(-1, 1)`이 실행과 불일치하며 학습 신호를 조용히 왜곡함 |
| **A 행동 공간**: "base_only의 송신값 = chunk 행(e2e 3)" | **`A-03` (P0)**: 연속형 π0.5 출력 그리퍼(`14:16`)에 `[0, 1]` 클리핑이 없어 미세 초과 시 `check()`가 전 스텝/빈번한 오탐 F8 유발. **`A-08` (P1)**: `_validate`가 관측 그리퍼 `[0, 1]`을 공차 0으로 거부 |
| **C 학습**: "앙상블 10, 부분집합 2... noise 0.25/1.5는 공식 기본값과 대조했지만 실로봇 규모에 맞는지는 모른다" | **`B-07` / `C1-02` / `C2-08` / `M1-03` (P2)**: `noise_clip=1.5`가 단위 공간 `[-1, 1]`에서 `6σ`이자 반폭 초과로 사실상 무효화됨. **`C1-03` (P2)**: `_Vision` `.mean(1)` 풀링과 `_Critics.trunk`의 `left_command` 공유가 주석·공식 구조와 불일치. **`C1-05` (P2)**: `target_q` `[0,1]` 클립·`AdamW`·LR warmup 부재 |
| **D 시연 버퍼**: "사전계산이 온라인과 같은 chunk 위상과 같은 재파지 게이트를 쓴다" | **`A-11` (P2)**: `precompute_base_actions.py`의 `--safety`가 선택 인자여서 생략 시 `safety.yaml` 대신 하드코딩 `Rule()`을 사용하며 `state[14:]`·`action` finiteness 검사가 누락됨 |
| **F 안전**: "송신은 `_send` 하나로 모이고 `check`·`check_reset`을 지난다. 정지는 stream cancel + `cancel_control`" | **`B-09` (P1)**: `full_task=True`에서도 정렬용 `left_min`/`left_max`가 무조건 적용되어 단계 사슬과 충돌. **`A-09` (P1)**: watchdog 선제 정지 뒤 `finally: env.stop()`의 `cancel_control()`이 `False`를 반환하면 `SystemFault`로 정상 F8을 덮어씀 |
| **G 실시간성**: "스냅숏은 임시 파일 → rename으로 발행하고 실행기가 이력·설정을 대조한다... 정지 시간 < hold 1 s 보장은 timeout 설정에 기대고" | **`C2-01` / `M1-01` (P1)**: `Exchange.receive()`가 `RETRYABLE`에서 `timeout`을 무시하고 계획된 `q` 중단도 미확인. **`C2-05` (P2)**: `_copy()` `.tmp` 누수 및 `binding.json` 비원자 생성·`fsync` 누락. **`C2-10` (P2)**: `latest()` 선조회로 상시 1에피소드 지연 위험. **`A-07` (P1)**: `full_task=True` 연속 2회 추론 시 누적 정지 시간(`latency_1 + latency_2`) 미검사 |
| **J 운영**: "체크포인트 보존(최신 3 + 25마다 1 + eval 최고 1)... git 없는 기기용 스탬프" | **`C2-07` (P2)**: `best_evaluated()`가 1회 평가(`1/1`)만으로 `19/20` 최고 체크포인트를 삭제 가능하고 `keep(latest=0)` 슬라이스 버그 존재. **`C2-09` (P2)**: `Trainer.save()`가 `git` 미설치 환경에서 `FileNotFoundError` 크래시(`deploy_stamp` 폴백 미사용) 및 `Episode.save()` `fsync` 누락. **`C2-03` (P1)**: `train()` 재개 시 기존 `.epNNNNNN.pt`와 충돌해 `FileExistsError` 크래시 |

---

### (c) 버려진 구현이 더 나은 부분

*(버려진 원시 브랜치 코드는 첨부되지 않았으므로 `docs/merge/plan.md`에 명시된 차이에 한정해 기술한다.)*

1. **Y의 `exchange.py` 대기·복구 동작 (`plan.md` §1 18행·"버리는 구현", §2 교환 대기, §5 X N4/Y B1)**
   - `plan.md` §2·§5에 따르면 Y의 `exchange.py`는 교환 실패·지연 시 `TimeoutError`로 세션을 끝내지 않고 무기한 대기하며 복구하는 동작을 구현하고 있었다. 통합에서 X의 `exchange.py`를 채택하고 Y의 대기 동작을 이식하려 했으나, 결과물은 `deadline` 잔존+`RETRYABLE` 우회(`M1-01`/`C2-01`), `_copy()` `.tmp` 누수(`C2-05`), `latest()` 선조회(`C2-10`)가 뒤섞여 운영 견고성 면에서 Y의 대기 설계보다 후퇴했다.
2. **X의 `robot/live.py`의 스타트업 램프 없는 고정 `minimum_time` 구조 (`plan.md` §2 명령 `minimum_time`)**
   - X `Live`의 `1/30 s / ×1` 수치 자체는 시연 동역학(ADR-008)과 어긋나 전체 채택은 부적절하다. 그러나 RL·A/B 에피소드 실행 경로에 텔레옵용 스타트업 램프(`_ramp_minimum_time`)를 섞지 않고 고정 `minimum_time`을 쓰는 구조 자체는, `HoldRby1`처럼 1회차 에피소드·`restart_ramp()` 직후에만 초반 동역학이 느려지는 문제(`A-06`)를 피할 수 있다는 점에서 더 낫다(수치만 ADR-008의 `0.07 s / ×30`으로 유지하고 램프를 RL 실행 경로에서 분리하는 것이 이상적).

---

### Pass 1 지적 재평가

| Pass 1 ID | 판정(유지/변경/철회) | 새 심각도 | 이유와 근거 |
|---|---|---|---|
| A-01 | 유지 | P0 | `plan.md` §4 N5가 `RecordingRby1`·`HoldRby1` 모두 `configure()` 오버라이드를 계획하고 `claude_self_review.md` §1 F가 완료로 서술했으나 실제 `recording_rby1.py:56-104`에서 누락됨. §2 DB 쓰기 금지 위반 위험 그대로 유지 |
| A-02 | 유지 | P0 | `plan.md` §5(F8 분류, Y B17) 통합 부작용으로 `zero_required`·비수정 채널 위반이 `t>=1`에서 F8로 삼켜지며 `NaN` 검사도 누락됨(`claude_self_review.md` §1 B 누락) |
| A-03 | 유지 | P0 | `claude_self_review.md` §3도 실 π0.5 출력 범위 미확인을 인정. 연속형 출력의 미세 범위 초과 시 실기 `base_only`/`zero`/`train` 즉시 중단(P0) 위험 유효 |
| A-04 | 변경 | P2 | `pass1_digest_m1.md` `C2-04`(`rby1_resfit/rl/replay.py:62, 258-259`) 및 `claude_self_review.md` §1 C에서 현재 `Replay`가 `end == len(ep)`일 때 `truncated` 여부와 무관하게 `discount=0.0`을 고정함이 확인됨. 즉시 TD 타깃을 오염시키는 P0 결함은 발생하지 않으나, `rows[-1]`에 stale `base_{T-1}`을 저장하는 데이터 불일치(향후 timeout 부트스트랩 전환 시 버그)는 P2로 유지 |
| A-05 | 유지 | P1 | `claude_self_review.md` §1 B의 "거부된 스텝이 F8로 끝난다"는 주장과 실제 코드(`episode_runner.py:241-246, 258-260`)가 정면 모순됨. 직전 안전 행동 `a_{t-1}` 처벌 결함 유효 |
| A-06 | 유지 | P1 | `plan.md` §0·§2가 ADR-008 근거로 Y `HoldRby1`을 택했으나 텔레옵 스타트업 램프가 RL 에피소드 초반 동역학 편향을 유발할 위험 반증 없음 |
| A-07 | 유지 | P1 | `claude_self_review.md` §1 G가 단일 timeout에만 의존해 `full_task=True` 연속 2회 추론의 누적 정지 시간 초과(`> hold_time`) 위험을 놓침 |
| A-08 | 유지 | P1 | `plan.md` §2(플러그인 호밍 정규화 채택)와 `claude_self_review.md` §1 A("실제 그리퍼 범위 mock만 확인")에서 공차 0 검증 위험이 반증되지 않음 |
| A-09 | 변경 | P1 | `plan.md` §1 12행(Y `HoldRby1` + X `cancel_control` + X 독립 watchdog) 및 §5("watchdog 부하도 F8로 저장")와 대조 시, watchdog 선제 정지 뒤 `finally: env.stop()`의 `cancel_control()`이 `False`를 반환하면 `SystemFault`가 모든 watchdog F8 에피소드를 유실시킴(`claude_self_review.md` §2 #2도 SDK 동작 불명확 인정). P2→P1 상향 |
| A-10 | 유지 | P2 | `plan.md` §1 "버리는 구현"에 따라 삭제됐어야 할 `FullTaskPreview`가 버그를 안고 잔존(`M1-04` 연계) |
| A-11 | 유지 | P2 | `plan.md` §1 9행("`safety.yaml` gate 절에서 읽는다") 및 §2("`safety.yaml` 필수")와 불일치 |
| A-12 | 유지 | P2 | `plan.md` §5(Q6)에서 세션은 유지되나 `feedback()`의 `SystemFault` 분류를 가로채 로그 일관성 훼손 |
| B-01 | 유지 | P0 | `plan.md` §2·§5(X B5)가 공식 `normalization.py:71`(`×(1+scale)`)과의 차이를 교차검증으로 미룬 항목이며, Pass 1 B·C1·C2 세 영역이 독립적으로 학습 신호 붕괴(P0: 학습이 조용히 틀린 결과를 냄)를 확인 |
| B-02 | 유지 | P0 | `A-02`와 동일 근거 |
| B-03 | 유지 | P1 | `A-05`와 동일 근거 |
| B-04 | 변경 | P2 | `A-04`와 동일 근거(`replay.py:62, 258-259`, `claude_self_review.md` §1 C에서 `discount=0.0` 고정 확인 → P1→P2 하향) |
| B-05 | 유지 | P1 | `plan.md` §4 N1 mock 서버만 `float32`를 보장하며 실제 openpi 서버 응답 dtype 미확인(`M1-02` 연계) |
| B-06 | 유지 | P2 | 통합 문서·자체 검토에 반증 없음 |
| B-07 | 유지 | P2 | `plan.md` §2에서 공식 `0.05/0.3` 대비 `0.25/1.5` 확대 후 보류됨이 확인됨(`M1-03` 연계) |
| B-08 | 유지 | P2 | `plan.md` §2의 `exploration_noise = 0.25`(공식 5배)가 30 Hz 점프 충돌 위험을 가중(`M1-03` 연계) |
| B-09 | 변경 | P1 | `plan.md` §1(15·16행)과 §5(`safety_digest` 변경 시 단계 사슬 초기화) 대조 결과, 단일 `left_min`/`left_max`로 `train` 안전 박스와 `robot_run full`을 공존시킬 수 없는 구조적 충돌임. P2→P1 상향 |
| B-10 | 유지 | P3 | 회전 보정 기본 off(§2)로 현 심각도 타당 |
| C1-01 | 변경 | P0 | `B-01`(P0)·`C2-02`(P1)와 동일 결함. `plan.md` §2·§5(X B5) 확인 및 §6 P0 기준("학습이 조용히 틀린 결과를 냄")에 맞춰 P0로 통일 |
| C1-02 | 유지 | P2 | `B-07`·`C2-08`과 동일(`plan.md` §2 확인) |
| C1-03 | 유지 | P2 | `plan.md` §0·`claude_self_review.md` §1 C 모두 공통 기반(`a24e451`)의 구조 차이 및 주석 불일치 미검토 |
| C1-04 | 변경 | P3 | Pass 1 C2 요약("체크포인트 재개 RNG 핵심 구조 P0 없음"), `C2-11`(`train.py:132` `device.type == "cuda"`), `plan.md` §7 순서 3("재개 비트 동일")에 비추어 `Trainer` 수준에서 RNG 저장·복원이 구현됐을 가능성이 높음. 단 `train.py` RNG 저장 원문 미첨부로 철회하지 않고 `Learner.state_dict()` 단독 API 관점의 P3로 하향 |
| C1-05 | 유지 | P2 | `claude_self_review.md` §1 C도 실로봇 적합성 미확인을 인정했으며 `target_q` `[0,1]` 클립·`AdamW`·`critic_warmup` 축소 근거 부재 |
| C1-06 | 유지 | P3 | 통합 문서·자체 검토에 반증 없음 |
| C2-01 | 유지 | P1 | `plan.md` §5(X N4/Y B1)의 `timeout` 제거·`q` 종료 결정과 불일치하며 `timeout` 계약도 깨짐(`M1-01` 연계) |
| C2-02 | 변경 | P0 | `B-01`·`C1-01`과 동일 결함, P0로 통일 |
| C2-03 | 유지 | P1 | 통합 문서·자체 검토에 반증 없음 |
| C2-04 | 유지 | P2 | `claude_self_review.md` §1 C가 timeout `discount=0`의 논문 미명시를 직접 확인; `truncated=True, failure_code=""` 검증 누락도 유효 |
| C2-05 | 유지 | P2 | `claude_self_review.md` §1 G가 원자적 발행을 강조했으나 `_copy()` `.tmp` 누수·`binding.json` 비원자성·`fsync` 누락을 놓침 |
| C2-06 | 유지 | P2 | 통합 문서·자체 검토에 반증 없음 |
| C2-07 | 유지 | P2 | `claude_self_review.md` §1 J가 보존 정책을 "문제 없음"으로 평가했으나 1회 평가(`1/1`) 삭제 버그·`keep(latest=0)` 버그 누락 |
| C2-08 | 유지 | P2 | `B-07`·`C1-02`와 동일 |
| C2-09 | 유지 | P2 | §2 보충(스탬프 파일) 및 `claude_self_review.md` §1 J("git 없는 기기용 스탬프")와 직접 불일치 |
| C2-10 | 유지 | P2 | `claude_self_review.md` §3도 리셋-학습 속도 관계를 미확인으로 남김. `robot_run.py` 선행 `sync()` 미첨부로 유지 |
| C2-11 | 유지 | P3 | 통합 문서·자체 검토에 반증 없음 |

---

## 4. 사양 재검토

1. **송신 전 안전 거부 vs 송신 후 물리 정지의 F8 귀속 구분 (§2 "보상·종료")**
   - 현 사양은 "안전 정지는 F8(보상 0)로 기록한다(버리지 않음)"고만 정하고, (i) 송신 전 `check()`가 위험한 `proposal_t`를 사전 차단한 경우와 (ii) 이미 송신된 `a_{t-1}`이 물리 토크·속도 한계를 초과한 경우의 전이 귀속 방식을 구분하지 않는다. 현재 구현처럼 송신 전 차단을 직전 정상 행동 `a_{t-1}`의 F8로 기록하면(`A-05`/`B-03`), 정작 위험한 `proposal_t`의 Q값은 낮아지지 않고 정상 접근 행동이 처벌된다. 송신 전 사전 차단 F8을 위반 `(s_t, proposal_t, dx_t)` 전이로 기록할지(실송신 미수행 플래그 병기) 별도 정책으로 확정할 필요가 있다.
2. **ADR-036(`cancel_control`) + ADR-037(독립 watchdog) 결합 시 정지 멱등성·그리퍼 상태 (§2 보충)**
   - `claude_self_review.md` §2 #2가 지적했듯 `cancel_control`의 자세 유지 동작은 SDK 문서 한 줄과 사용자 관찰에 기대고 있으며, watchdog이 먼저 제어를 취소한 상태에서 실행기가 다시 `cancel_control()`을 호출할 때의 반환값과 그리퍼 파지 상태는 실기 미확인이다. 실로봇 `dry` 직후(또는 무부하 실기 사전 점검)에서 `cancel_control` 중복 호출 반환값과 그리퍼 유지 여부를 명시적 통과 항목에 넣는 것을 권고한다.

---

## 5. 커버리지 표

| 체크리스트 항목 | 확인함/못함 | 방법(정적 읽기, 첨부 범위) |
|---|---|---|
| Pass 1(A, B, C1, C2) vs `docs/merge/plan.md` 통합 결정 대조 | 확인함 | 정적 읽기(`pass1_digest_m1.md`, `docs/merge/plan.md` 전문) |
| Pass 1(A, B, C1, C2) vs `docs/crossval/claude_self_review.md` 누락 대조 | 확인함 | 정적 읽기(`pass1_digest_m1.md`, `docs/crossval/claude_self_review.md` 전문) |
| Pass 1 영역 간 교차 모순 검증(`A-04`/`B-04` vs `C2-04`, `B-01`/`C1-01`/`C2-02`, `C1-04` vs `C2-11`) | 확인함 | 정적 읽기(`pass1_digest_m1.md` 내 영역 간 대조) |
| 버려진 브랜치(X `6632c14`, Y `a6cdec3`) 원시 코드 직접 비교 | 못함 | 원시 브랜치 코드 및 `analysis_X.md`/`analysis_Y.md` 미첨부(`plan.md` 기재 내용만 대조) |
| 통합본 원시 코드(`robot_run.py`, `exchange.py`, `pi05_client.py`, `train.py` 등) 직접 재확인 | 못함 | Pass 2는 코드 사본 미첨부(Pass 1 보고서 근거 및 신규 `[의심]` 테스트로 처리) |

---

## 6. 확인하지 못한 것과 이유

- **원시 브랜치(X `6632c14`, Y `a6cdec3`) 코드 및 분석 보고서(`docs/merge/analysis_X.md`, `analysis_X_6632c14.md`, `analysis_Y.md`)**: 미첨부되어 버려진 구현의 세부 동작은 `docs/merge/plan.md`에 기술된 범위까지만 비교할 수 있었다.
- **통합본 원시 코드(`rby1_resfit/executor/robot_run.py`, `exchange.py`, `pi05_client.py`, `rby1_resfit/rl/train.py`, `tools/mock_pi05_server.py`)**: Pass 2에는 코드 사본이 첨부되지 않아 다음 항목은 `[의심]`으로 남기고 재현 테스트를 제시했다.
  - `robot_run.py`가 `Exchange.receive()`에 어떤 `timeout`을 전달하는지 및 운영자 `q` 중단 콜백이 존재하는지(`M1-01`).
  - `pi05_client.py`가 수신된 `float64` chunk를 `float32`로 캐스팅하는지(`M1-02`).
  - `rl/train.py`가 PyTorch CPU/CUDA RNG 상태를 체크포인트에 정확히 저장·복원하는지(`C1-04`).
- **설계 문서(`docs/07` 등)의 학습 하이퍼파라미터 변경 근거**: 미첨부되어 `actor_lr=5e-6`, `gamma=0.995`, `critic_warmup=5000`, `Adam` 채택 배경(`C1-05`)을 원문 대조하지 못했다.

---

## 7. 재현 테스트 코드

*(Pass 1 `[의심]` 항목 `A-01`, `A-03`, `A-06`, `A-08`, `A-09`, `B-05`, `C1-04`, `C1-05`, `C2-04`, `C2-10`의 재현 테스트는 각 Pass 1 보고서에 이미 제시되어 있으며, 아래에는 Pass 2에서 새로 제기한 `[의심]` 항목 `M1-01`, `M1-02`의 재현 테스트를 제시한다.)*

### `M1-01` — `Exchange.receive()`의 `plan.md` §5(운영자 `q` 대기) 미이행 및 `timeout` 계약 모순

```python
import inspect
import threading
import unittest

from rby1_resfit.executor.exchange import Exchange


class TestM101ExchangeReceiveContract(unittest.TestCase):
    def test_receive_timeout_and_retryable_contract(self):
        sig = inspect.signature(Exchange.receive)
        params = list(sig.parameters.keys())

        # 1) plan.md §5는 timeout 제거 + 운영자 q로 종료 가능한 무기한 대기를 요구함.
        #    만약 timeout 파라미터가 여전히 존재한다면,
        #    (a) RETRYABLE 예외가 반복될 때도 timeout 내에 TimeoutError로 종료해야 함.
        if "timeout" not in params:
            # timeout이 제거됐다면 운영자 중단 수단(abort/stop/cancel 등)이 있어야 함
            abort_like = [
                p for p in params
                if any(k in p.lower() for k in ("abort", "stop", "cancel", "should", "poll", "operator"))
            ]
            self.assertTrue(
                abort_like,
                f"timeout removed per plan.md §5, but no operator-cancel hook in {params}",
            )
            return

        ex = object.__new__(Exchange)
        ex.retry = 0.01
        ex.max_lag = 1

        # RETRYABLE(FileNotFoundError/OSError) 반복 시 timeout=0.05 내에 반환하는지 확인
        ex.latest = lambda: (_ for _ in ()).throw(FileNotFoundError("no latest yet"))
        ex.sync = lambda: None

        result = {"exc": None, "done": False}

        def worker():
            try:
                ex.receive(timeout=0.05)
            except BaseException as exc:
                result["exc"] = exc
            finally:
                result["done"] = True

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        t.join(timeout=0.5)

        self.assertTrue(
            result["done"],
            "Exchange.receive(timeout=0.05) hung past 0.5s on RETRYABLE error "
            "(ignores timeout while still exposing timeout parameter).",
        )
        self.assertIsInstance(result["exc"], TimeoutError)


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `Exchange.receive`에 `timeout` 파라미터가 남아 있는 상태에서 `self.assertTrue(result["done"])`가 실패하면 `M1-01`(및 `C2-01`) 결함이 재현된다(`plan.md` §5의 `timeout` 제거·운영자 `q` 대기 계약과 유한 `timeout` API 계약 모두 불일치). 반대로 `timeout`이 제거됐더라도 운영자 중단 훅이 없으면 `self.assertTrue(abort_like)`가 실패한다.

---

### `M1-02` — 실제 `rby1-openpi` `float64` 응답 시 `compose_action` + `np.array_equal` 불일치

```python
import unittest
import numpy as np

from rby1_resfit.rl.learner import compose_action
from rby1_resfit.executor import pi05_client


class TestM102Float64BaseActionBitEquality(unittest.TestCase):
    def test_compose_action_zero_dx_bit_equal_with_float64_base(self):
        # 0.1은 float64와 float32의 이진 표현이 다름
        base_f64 = np.full(16, 0.1, dtype=np.float64)
        dx_zero = np.zeros(3, dtype=np.float32)
        jpinv = np.zeros((7, 3), dtype=np.float32)

        # compose_action(base, dx, jpinv, clip_q, ...) 시그니처에 맞춰 호출
        proposal = compose_action(base_f64, dx_zero, jpinv, 0.02)

        # episode_runner.py:217, 220-221과 동일한 검사
        self.assertTrue(
            np.array_equal(proposal, base_f64),
            f"zero-dx proposal dtype={proposal.dtype} != base dtype={base_f64.dtype}; "
            "np.array_equal fails on float64 base from real pi05 server.",
        )

    def test_pi05_client_normalizes_float64_chunk_to_float32(self):
        # ChunkPolicy가 내부 client.infer()의 float64 응답을 float32로 정규화하는지 확인
        class FakeFloat64Client:
            def infer(self, obs):
                return {
                    "actions": np.full((40, 16), 0.1, dtype=np.float64),
                    "policy_timing": {"infer_ms": 10.0},
                }

        policy = pi05_client.ChunkPolicy(FakeFloat64Client(), horizon=20)
        dummy_obs = {
            "state": np.zeros(16, dtype=np.float32),
            "images": {
                "front": np.zeros((224, 224, 3), dtype=np.uint8),
                "left": np.zeros((224, 224, 3), dtype=np.uint8),
                "right": np.zeros((224, 224, 3), dtype=np.uint8),
            },
            "prompt": "test",
        }
        action = policy.action(dummy_obs)
        self.assertEqual(
            action.dtype,
            np.float32,
            f"ChunkPolicy.action() leaked {action.dtype} instead of float32; "
            "mock server float32 masks B-05.",
        )


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `test_compose_action_zero_dx_bit_equal_with_float64_base`에서 `np.array_equal(proposal, base_f64)`가 `False`로 실패하고, 동시에 `test_pi05_client_normalizes_float64_chunk_to_float32`에서 `action.dtype == np.float32`가 실패하면 `M1-02`(mock 서버의 `float32` 고정으로 가려진 실기 `float64` 응답 전 스텝 거부 결함)가 재현된다. *(참고: `ChunkPolicy` 생성자 인자명이나 `dummy_obs` 키 구조가 실제 `pi05_client.py`와 다를 경우 Pass 3에서 기존 `tests/`의 `ChunkPolicy` 픽스처에 맞춰 인자만 연결해 실행한다.)*

