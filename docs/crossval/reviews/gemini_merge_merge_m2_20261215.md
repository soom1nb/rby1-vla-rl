---
reviewer: gemini (gemini-4-neon-high, agy)
type: merge
tag: merge_m2
date: 20261215
inputs: [docs/crossval/reviews/_prompts/pass1_digest_m2.md docs/merge/plan.md docs/crossval/claude_self_review.md]
---

# Pass 2 대조 검토 보고서 — 영역 D, E, F1, F2 (시연 버퍼, 게이트, 안전)

## 1. 요약

- **Pass 2 신규 지적 개수 (`M2-01`~`M2-05`)**: **P0 0건, P1 2건, P2 3건, P3 0건** (총 5건; `[정적 확인]` 3건, `[의심]` 2건)
- **Pass 1 지적 재평가 결과 (48건)**: 유지 **41건**, 심각도 변경 **7건**(상향 5건: `E-12` P1→P0, `F1-06` P1→P0, `F1-10` P2→P0, `F1-09` P2→P1, `F2-09` P2→P1, `F2-13` P2→P1 중 총 6건 상향? — 정정: 상향 5건 `E-12`/`F1-06`/`F1-10`/`F1-09`/`F2-09`/`F2-13`은 **6건 상향**, 하향 2건 `D-05` P0→P2·`E-09` P1→P2 → **유지 40건, 변경 8건, 철회 0건**). 재평가 후 Pass 1 분포는 **P0 13건**(중복 통합 시 핵심 8건), **P1 21건**, **P2 14건**, **P3 0건**이다.
- **실로봇 RL 진입 가능 여부**: **불가 (No-Go)** — `plan.md` §5에서 수정했다고 기재한 핵심 안전·실행 결함(`F8` 손실 `F1-02`, `zero`/잔차 불변식 `F8` 은닉 `D-04`/`E-12`/`F1-06`, 단계 강제 우회 `F2-03`, 예외 시 정지 지연 `F2-02`)이 통합본에 그대로 남아 있거나 재발했고, 첫 실로봇 관문인 `dry --real` 자체가 무조건 크래시(`F2-01`)하며, 시작·리셋 무대기 연속 `observe()`(`E-01`, `E-04`)·`allow_real` 우회(`F1-01`)·`full_task` 이중 추론 `hold_time` 초과(`E-02`/`F1-10`)가 해소되지 않았다.

---

## 2. 지적 표 (Pass 2 신규 지적)

| ID | 심각도 | 영역(A~J) | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| M2-01 | P1 | E | `docs/crossval/claude_self_review.md` §1 E행, `rby1_resfit/executor/stage_detector.py:70-74`, `rby1_resfit/executor/episode_runner.py:297-298`, `rby1_resfit/configs/safety.yaml:33` | 커넥터 낙하(F2) 감지 주체에 대한 설계 전제와 실제 코드가 정면 충돌함 | 자체 검토 §1 E행은 "커넥터 낙하 감지는 운영자 판정에 기댄다"고 전제하고 Y `safety.yaml:33`도 `gate.empty: "off"`를 허용한다(`E-03`). 그러나 통합된 X `StageDetector`·`episode_runner.py:297-298`은 `n_off=5`(0.17 s) 만에 `F2`/`F4`를 자동 래치해 시도를 강제 종료하고 운영자의 `"success"` 판정까지 덮어쓴다(`D-06`, `E-06`). 닫힌 조 낙하는 미감지되면서 정상 체결 후 릴리스만 자동 실패로 덮어쓰는 모순 상태다. | `[정적 확인]` | 낙하/이탈 판정 주체를 하나로 확정한다: (1) 운영자 판정 우선이면 `episode_runner.py:297-298`의 `gate.failure` 강제 덮어쓰기를 제거(경고 로그만 기록), (2) 자동 종료를 유지할 것이면 `gate.empty` 실측 필수화 + 체결 완료 릴리스 구분 로직 추가 및 문서 정정. |
| M2-02 | P1 | D/E/F | `docs/crossval/claude_self_review.md` §1 E행, `rby1_resfit/executor/session.py:49,74-83,96`, `rby1_resfit/executor/robot_run.py:615,632,649,702` | 자체 검토는 `robot_run.py` `build()`가 `alignment_rule` 불일치 `init.pt`를 거부한다고 주장하나, 실제 `check_actor()`는 `robot.connect()` 이후 실행되며 `session.run_attempt()`·`train` 동적 스냅숏 경로의 `alignment_rule` 검증이 누락될 위험 | 자체 검토 §1 E행은 "규칙은 `safety.yaml` gate 하나에서 오고 `init.pt`와 시작 자세 목록에 묶인다. 다르면 거부(`executor/robot_run.py` `build`)"라고 적었다. 그러나 `F2-10`에 따르면 `check_actor()`는 `build()`(`robot.connect()`) 이후(`615,632,649,702`)에 호출되고, `D-03`에 따르면 `session.py:run_attempt`는 `setup`·`synthetic`·`task`만 검사하고 `data.get("alignment_rule")`을 검증하지 않는다. 특히 `train` 단계에서 learner가 갱신한 스냅숏이 `session.run_attempt()`로 로드될 때 `alignment_rule` 불일치가 통과할 수 있다. | `[의심]` | `session.run_attempt()`와 `check_actor()` 모두에서 체크포인트의 `alignment_rule`과 실행 `Rule` 일치를 필수 검증하고, `robot_run.py`에서는 `build()`의 `robot.connect()` 및 `StageLog` 기록 이전에 초기 체크포인트 검증을 끝낸다. |
| M2-03 | P2 | D/E | `docs/merge/plan.md` §1 "버리는 구현과 그 이유", `rby1_resfit/executor/session.py:138-142` | 통합 계획에서 폐기 확정된 `session.FullTaskPreview`가 코드에 잔존하며 회전 보정 시 shape 불일치 결함까지 포함함 | `docs/merge/plan.md` §1 "버리는 구현과 그 이유"는 `session.FullTaskPreview`를 "실행 경로가 아니다. `full` 단계가 대신한다"는 이유로 폐기 대상으로 명시했다. 그러나 Pass 1(`D-07`, `E-09`)에서 `rby1_resfit/executor/session.py:138-142`에 `FullTaskPreview.propose`가 남아 있고 `not active` 시 `np.zeros(3)` 고정 반환 버그까지 존재함을 확인했다. | `[정적 확인]` | `plan.md` §1 결정대로 `FullTaskPreview`를 삭제하고 `test_full_task_reset_and_terminal` 등 관련 테스트를 `collect(..., full_task=True)` 경로로 이전한다(유지할 경우 `plan.md`를 정정하고 출력 차원을 동적 계산). |
| M2-04 | P2 | D/F/J | `docs/merge/plan.md` §4 N6, `rby1_resfit/rl/train.py:115-117`, `rby1_resfit/executor/robot_run.py:74-89`, `rby1_resfit/tools/deploy_stamp.py:31-58` | 코드 버전·커밋 스탬프 계산 로직이 세 파일에 이원화되어 동작이 불일치함 | `docs/merge/plan.md` §4 N6(실행마다 git 해시 기록)과 ADR-045(git 없는 UPC용 커밋 스탬프)에도 불구하고, Pass 1(`D-08`, `F2-09`)을 대조하면 `rl/train.py:115-117`은 `git`을 직접 호출해 미설치 환경에서 `FileNotFoundError`가 나고 스탬프를 무시하며, `robot_run.py:74-89`는 `deploy_stamp.py:31-58`과 별도로 git 해시를 계산해 untracked 파일 내용 해시 여부와 상위 `.git` 탐색 동작이 서로 다르다. | `[정적 확인]` | `rby1_resfit/tools/deploy_stamp.py`에 단일 공용 `code_version()`을 정의(상위 `.git` 차단, untracked 내용 해시, 스탬프 폴백, 운영 YAML 제외)하고 `robot_run.py`와 `rl/train.py` 모두 이를 호출하도록 통일한다. |
| M2-05 | P2 | E/F | `docs/merge/plan.md` §2(그리퍼 정규화), `docs/crossval/claude_self_review.md` §1 A행, `rby1_resfit/executor/episode_runner.py:57-58`, `rby1_resfit/executor/rby1_env.py:91` | Y 플러그인 호밍 기반 그리퍼 정규화 채택과 `episode_runner._validate()`의 공차 0 `[0, 1]` 강제 간 계약 불일치 | `docs/merge/plan.md` §2는 X의 고정 엔코더 범위 대신 Y의 플러그인 호밍 범위를 채택했고, 자체 검토 §1 A행은 실제 그리퍼 방향·범위가 mock으로만 검증됐다고 인정했다. 그런데 `rby1_env.py:91`은 관측값을 클리핑하지 않고 `episode_runner.py:57-58`은 `[0, 1]` 범위를 1e-4만 벗어나도 `ValueError`로 시도를 무효(`x`) 중단한다(`E-10`). 호밍 종단 오차나 기구 탄성 오버슈트가 그대로 시도 중단으로 이어진다. | `[의심]` | `HoldRby1`/`Rby1Env`의 그리퍼 정규화 클리핑 여부를 확인하고, `_validate()`에 소폭 센서 공차(예: `[-0.02, 1.02]` 허용 후 `[0, 1]` 클리핑)를 두며, 재부팅 간 호밍 편차가 `gate.close`/`empty`/`opened`에 미치는 영향을 실기 `dry`에서 계측한다. |

---

## 3. Pass 2 결과

### (a) 동의하지 않는 통합 결정

1. **컴포넌트 #12 실장비 어댑터 (`Y Rby1Env + HoldRby1` 단일 채택, `X robot/live.py` 전면 폐기 — `docs/merge/plan.md` §0, §1 #12, §2)**
   - 활성 제어의 명령 동역학 일치(ADR-008)를 위해 `HoldRby1`을 택한 근거는 타당하지만, **모든 연결 경로와 그리퍼 정규화까지 Y에 일괄 귀속한 근거는 약하다**:
     - `dry` 단계(`robot_run.py:859-866`)까지 `HoldRby1.connect()`를 공유해 서보 전원 투입 및 그리퍼 물리 호밍이 발생함으로써 ADR-039("실로봇 읽기 전용")를 정면 위반했다(`F2-04`).
     - X `Live`를 버린 핵심 이유 중 하나였던 `X S6`("쓰기 직후·사후 관측 중 F8이 `x`가 된다")가 Y `Rby1Env.step()`의 `_send() → pace() → observe() → beat()` 구조에서 그대로 재발했다(`F1-02`).
     - `Rby1Env`에 `allow_real` 차단(`F1-01`), 리셋·텔레옵 `finally: stop()`(`F1-03`), `HoldRby1`의 부모 `reset()`/`move_to_ready_pose()` 차단(`F1-12`), 리셋 연속 `observe()` 페이싱(`E-04`)이 빠진 채 통합되었다.
     - 그리퍼 정규화를 X의 고정 `safety.yaml` 엔코더 값 대신 Y의 부팅별 호밍 범위로 고르면서(`plan.md` §2) `grip_target()` 하드코딩(`E-08`)과 `[0, 1]` 무공차 검증(`E-10`, `M2-05`)을 정리하지 않았다.

2. **컴포넌트 #14 실행 CLI (`Y robot_run` 채택 + X 기능 재구현 — `docs/merge/plan.md` §0, §1 #14, `claude_self_review.md` §2 #1)**
   - `claude_self_review.md` §2 #1 스스로 인정하듯 X의 `executor.loop`를 버리고 `robot_run.py`에 기능을 재구현하면서 X 쪽 테스트를 같은 형태로 옮기지 못했다.
   - 그 결과 `plan.md` §5가 수정 완료로 적은 핵심 동작들이 통합본에서 깨졌다: `dry --real` 무조건 `TypeError`(`F2-01`), 예외 시 `video.__exit__()`·`disarm()`이 `stop()`보다 먼저 실행(`F2-02`), `check_actor()`·`BlindSchedule`가 `robot.connect()` 및 `StageLog` 무효화 이후 실행(`F2-10`), `zero` 통과 증거 `max_residual_q`가 왼팔 `7:14`만 검사(`F2-07`), `dry`에서 `Watchdog` 미기동(`F2-13`).

3. **컴포넌트 #15 안전 (`Y safety.yaml`/로더 채택 + CLI 기준 제거 — `docs/merge/plan.md` §1 #15, §3 Q8, §5)**
   - `plan.md` §5 `단계 강제 우회` 수정은 `--attempts`/`--seconds`/`--max-steps` CLI 인자를 없애고 `safety.yaml` `stages`로 옮기는 것이었으나, Y `safety/config.py`가 `approved_by` 소문자 `"mock"`만 막고 `approved_date` 형식·`stages` 실기 최소 하한·`limits`/`gate` 부호 순서를 검증하지 않으며 `--real`에서 임의 `--safety` 경로를 허용해(`F2-03`, `F2-05`, `F1-09`) 우회 경로만 CLI에서 파일로 이동했다.
   - 또한 `configs/safety.yaml`·`configs/robot.yaml`이 `rby1_resfit/` 안에 추적되는 구조에서 `code_version()`이 저장소 diff를 해시하므로, `allow_real: true` 전환이나 `approved_by` 기입만으로 `mock` 통과가 무효화되어(`F2-09`) `plan.md` §5 `Y B8` 및 `safety/config.py:125` 의도와 자기모순을 일으킨다.
   - Y `safety.yaml`의 단일 좁은 왼팔 작업공간과 전역 `over_insertion`은 X에서 이식한 `full` 단계와 양립할 수 없다(`F1-08`).

4. **컴포넌트 #6·#7·#9 동기 실행기·게이트·사전계산 병합 (`docs/merge/plan.md` §1 #6, #7, #9)**
   - X의 `zero_required`/`invalid residual`(`Rejected` 발생)을 `plan.md` §5의 포괄적 `except Rejected → F8` 경로에 그대로 합쳐 소프트웨어·계약 위반이 `t >= 1`에서 F8 에피소드로 삼켜지고 `NaN`이 통과하는 결함을 만들었다(`D-04`, `E-12`, `F1-06`).
   - X의 `full_task` 게이트 발동 `policy.reset()`을 `max_age` 재관측과 병합하면서 누적 정지 시간 검사를 빠져 `hold_time=1.0 s`를 초과할 수 있게 되었고(`E-02`, `F1-10`), `gate.update()` 중복 호출(`E-05`)·무대기 `n_on` 시작(`E-01`)·`start` 기준 시연 슬라이싱(`D-01`)·`gate.failure`의 `success` 덮어쓰기(`E-06`, `M2-01`)가 남았다.

---

### (b) Claude 자체 검토가 "문제 없음"이라 했지만 Pass 1에서 문제를 찾은 항목

| 자체 검토 영역 | 자체 검토의 "문제 없음" 주장 (`claude_self_review.md` §1) | Pass 1·2에서 확인된 반증 |
|---|---|---|
| **B residual 합성** | "보정 0이면 송신값이 base와 비트 단위로 같다(e2e 6)." / "안전 모듈이 거부하면 그 스텝은 F8로 끝나므로 학습 신호를 조용히 바꾸지는 않는다." | `zero_required` 위반과 `invalid residual`이 `t >= 1`에서 중단 대신 `F8`로 삼켜지고 `NaN`이 우회됨(`D-04`/`E-12`/`F1-06`). `zero` 통과 증거 `max_residual_q`가 왼팔 `7:14`만 검사함(`F2-07`). `Rby1Env.step()` 사후 `Rejected` 시 `t=0` F8 유실·`t>0` 유발 행동 누락으로 학습 데이터가 왜곡됨(`F1-02`). |
| **D 시연 버퍼** | "사전계산이 온라인과 같은 chunk 위상(k=20, 정렬 시작 기준)과 같은 재파지 게이트를 쓴다(e2e 5)." | `full` 시연은 자동 `boundary`가 아니라 수동 키 `start` 기준으로 슬라이싱·`ChunkPolicy` 시작(`|boundary-start| <= 15` 또는 `note` 존재 시 무제한 허용)해 온라인 `full_task`의 `boundary` 기준과 chunk 위상이 어긋나며, `boundary` 이후에는 게이트를 아예 호출하지 않음(`D-01`, `E-07`). `--safety` 미지정 시 기본 `Rule()`을 무음 사용함(`D-03`, `E-07`). |
| **E 게이트** | "규칙은 `safety.yaml` gate 하나에서 오고 `init.pt`와 시작 자세 목록에 묶인다. 다르면 거부(`robot_run.py` `build`)." (+ 약점: "커넥터 낙하 감지는 운영자 판정에 기댄다") | (1) `precompute_base_actions.py` `--safety` 선택 인자 및 `session.run_attempt()`의 `alignment_rule` 미검증(`D-03`, `M2-02`), `check_actor()`가 `build()`가 아닌 `robot.connect()` 이후 실행(`F2-10`). (2) `Rby1Env.grip_target()`이 `0.5`를 하드코딩해 `safety.yaml` 규칙과 불일치(`E-08`). (3) 무대기 `n_on` 관측(`E-01`), `max_age` 재관측 시 `gate.update()` 2~3회 누적(`E-05`), `gate.failure`가 운영자 `success` 덮어씀(`E-06`, `M2-01`). |
| **F 안전 (송신·검사)** | "송신은 `rby1_env.py`의 `_send` 하나로 모이고 그 앞에서 `checks.py` `check`·`check_reset`을 지난다." | `Rby1Env`가 `allow_real=False`를 무시해 실로봇 명령 차단 우회(`F1-01`), `HoldRby1`이 부모 `reset()`/`move_to_ready_pose()`를 차단하지 않아 `_send` 우회 가능(`F1-12`), `dry`가 `HoldRby1.connect()`로 서보 여자·그리퍼 호밍 수행(`F2-04`), `checks.py` 단일 좁은 박스·전역 `over_insertion`이 `full_task`와 충돌(`F1-08`), `load_safety()`가 `limits`/`gate` 부호·순서 미검증(`F2-05`). |
| **F 안전 (정지·watchdog)** | "정지는 stream cancel + `cancel_control`, `disconnect`는 정지 경로에 없다." | `attempt()` 예외 시 `video.__exit__()`와 `disarm()`이 `stop()`보다 먼저 실행(`F2-02`), `move_joints()`·`teleop_until_start()` `finally: stop()` 누락 및 `Watchdog` `daemon=True` `SIGTERM` 미처리(`F1-03`), `HoldRby1.cancel()` `stream.cancel()` 예외 미처리·조기 `_moving=False`·`status=-3` 순서 오류(`F1-04`), 이중 `cancel_control()` `False` 위험(`F1-05`), `Watchdog.close()` 고아 프로세스 누수(`F1-07`), `dry`에서 watchdog 미기동(`F2-13`). |
| **F 안전 (hold 1 s)** | "hold 1 s는 `build_limb_command(hold_time=...)`로 전달한다." | `full_task` 2회 연속 chunk 추론이 누적 pause를 검사하지 않아 `max_pause`·`hold_time(1.0 s)`을 초과할 수 있고(`E-02`/`F1-10`), `timeout_ms <= 0`도 미차단(`F1-13`). |
| **F 안전 (단계 사슬)** | "단계 사슬은 증거 sha256과 기준 재확인으로만 열린다." | `dry --real` 자체가 `StageLog.record()` 인자 충돌로 무조건 크래시(`F2-01`). 승인 placeholder(`"Mock"`, `"   "`) + `stages` 하한 부재 + 임의 `--safety`로 기준 우회 가능(`F2-03`), `--config`(`robot.yaml`)가 `stage_key`에서 누락(`F2-08`), `proven()` 증거 행 교차 검증 및 `stage_mock` `ab` 0회 검증 누락(`F2-12`). |
| **G 실시간성** | "영상 인코딩은 제어 루프에서 기다리지 않는다." | 정상 스텝이 아니라 예외 발생 시 `with video:` 종료 대기가 `ctx.env.stop()` 이전에 실행되어 정지를 지연시킴(`F2-02`). |
| **J 운영** | "단계 키(코드, safety digest, 보정 ID, π0.5 ID, init sha256), git 없는 기기용 스탬프." | `--config`(`robot.yaml`) 누락(`F2-08`), `configs/` 편집 시 `code_version()` 무효화·상위 `.git` 오인식·untracked 내용 미해시(`F2-09`), `rl/train.py`의 `git` 직접 호출 및 스탬프 미사용(`D-08`, `M2-04`). |

---

### (c) 버려진 브랜치의 구현이 더 나았던 부분

1. **X의 읽기 전용 SDK 접속 패턴 (`watchdog.py`·`capture_port_pairs.py` 계열 vs Y `HoldRby1.connect()` 일괄 사용)**
   - 활성 제어는 Y `HoldRby1`을 쓰더라도, `dry` 단계는 서보 전원 투입과 그리퍼 물리 호밍 없이 상태만 읽어야 하므로(ADR-039) X 계열의 직접 SDK 읽기 전용 연결을 유지하는 편이 안전하고 사양에 부합했다(`F2-04`).
2. **X의 고정 보정 기반 그리퍼 정규화 (`safety.yaml` 엔코더 open/closed rad vs Y 플러그인 호밍 범위 — `plan.md` §2)**
   - X 방식은 연결 시 물리 호밍을 강제하지 않고 부팅 간 기준 드리프트가 적어 `gate.close`/`empty`/`opened` 임계와 안정적으로 맞물린다. Y의 호밍 기반 정규화를 택한 결과 `dry` 읽기 전용 위반(`F2-04`), 재부팅 편차, `[0, 1]` 무공차 검증 충돌 위험(`E-10`, `M2-05`)이 생겼다.
3. **X의 원본 회귀 테스트 묶음 (`test_review_regressions.py`, `test_evaluation_flow.py` — `plan.md` §6, `claude_self_review.md` §2 #1)**
   - X의 `executor/loop.py`를 버리고 `robot_run.py`로 재작성하면서 X의 원형 회귀 테스트를 그대로 유지하지 못해, X에서 이미 검증하던 `zero` 전송 전 거부(`D-04`/`F1-06`), 과부하 F8 유지(`F1-02`), `dry` 기록(`F2-01`)이 통합본에서 다시 회귀했다.
4. **X의 `alignment_rule` 일관 바인딩 (`plan.md` §1 "버리는 구현" `safety/config.py Site`, `executor/loop.py`)**
   - `plan.md` §1은 X의 `alignment_rule` 바인딩을 가져온다고 명시했으나, Y 기반 `session.py:run_attempt`와 `robot_run.py`에 부분적으로만 옮겨져 `session.run_attempt` 검증 누락(`D-03`, `M2-02`)과 `robot.connect()` 이후 지연 검증(`F2-10`)이 발생했다.

---

### Pass 1 지적 재평가

| Pass 1 ID | 판정(유지/변경/철회) | 새 심각도 | 이유와 근거 |
|---|---|---|---|
| D-01 | 유지 | P1 | `claude_self_review.md` §1 D행 주장("온라인과 같은 chunk 위상·게이트")을 정면 반박하는 핵심 불일치. |
| D-02 | 유지 | P1 | `claude_self_review.md` §1 C행이 `discount=0.0`을 의도적 선택이라 밝혔으나 논문 미확인이며, 말단 `base[T-1]` 재사용과 `truncated` 미사용 결합 문제 미해결. |
| D-03 | 유지 | P1 | `plan.md` §1 #9·#11과 `claude_self_review.md` §1 E행의 `alignment_rule` 바인딩 주장과 배치(`M2-02`와 연계). |
| D-04 | 유지 | P0 | `plan.md` §5 `F8 분류`·`Y B17` 위반; `zero` 검증 실패 은닉 및 `NaN` 우회로 로봇 송신 가능(`E-12`, `F1-06`과 중복). |
| D-05 | **변경** | **P2** | `plan.md` §3 "남은 [결정 필요]"(`convert_v3_to_v2.py:155`)가 단일 v3 데이터셋 내 다중 지시문 혼재는 공식 변환기부터 미지원이며 녹화 래퍼도 다른 지시문으로 이어 녹화하지 않음을 명시. 단일 지시문(옛 지시문 포함) 데이터셋은 `task_index == 0`이므로 즉시 중단 P0는 아니나, 오해 소지 오류·`meta/tasks.parquet` 미대조 유지보수 결함으로 P2 하향. |
| D-06 | 유지 | P1 | `claude_self_review.md` §1 E행("낙하 감지는 운영자 판정")과 정면 충돌(`E-06`, `M2-01` 연계). |
| D-07 | 유지 | P2 | `plan.md` §1 "버리는 구현"의 `FullTaskPreview` 폐기 미이행(`M2-03`)으로 코드에 잔존(`E-09`와 중복). |
| D-08 | 유지 | P2 | ADR-045·`plan.md` §4 N6 위반(`train.py` git 직접 호출, `M2-04` 연계) 및 `cuda` 장치 타입 오류·`fsync` 누락 유효. |
| D-09 | 유지 | P2 | `plan.md`·`claude_self_review.md`에 반박 근거 없음. |
| E-01 | 유지 | P0 | `claude_self_review.md` §3이 실로봇 비동기 텔레메트리 미확인을 인정; 시작 무대기 연속 `observe()`는 즉시 `SystemFault` 유발. |
| E-02 | 유지 | P0 | `plan.md` §3 Q7(`hold_time=1.0 s`) 및 `claude_self_review.md` §1 G행의 정지 시간 보장을 깨는 `full_task` 2회 연속 추론 결함(`F1-10`과 중복). |
| E-03 | 유지 | P1 | `claude_self_review.md` §1 E행은 운영자 판정을 전제하나 실제 코드는 자동 `F2` 종료와 혼재해 반쪽 감지 상태(`M2-01`과 함께 해소 필요). |
| E-04 | 유지 | P0 | `plan.md` §3 Q4·§5 `Y B7`로 유지한 리셋 경로가 실로봇 비동기 텔레메트리에서 연속 `observe()`로 즉시 중단됨. |
| E-05 | 유지 | P1 | `plan.md`·`claude_self_review.md`에 `max_age` 재관측 시 `gate.update()` 중복 호출 근거 없음. |
| E-06 | 유지 | P1 | `D-06`·`M2-01`과 동일 맥락 + `full_task` 말단/`base_only` 성공 시 `ValueError` 폐기(평가 편향) 유효. |
| E-07 | 유지 | P1 | `D-03`·`D-01`과 연계되며 `claude_self_review.md` §1 D·E행 주장을 반박. |
| E-08 | 유지 | P1 | `claude_self_review.md` §1 E행("`safety.yaml` gate 하나에서 옴")에 반하는 `0.5` 하드코딩으로 커넥터 낙하 위험. |
| E-09 | **변경** | **P2** | `D-07`과 중복. `plan.md` §1 "버리는 구현"에 따라 `FullTaskPreview`는 실실행 경로가 아닌 폐기 대상 잔존 코드(`M2-03`)이므로 `D-07`과 동일하게 P2로 하향. |
| E-10 | 유지 | P2 | `plan.md` §2 Y 호밍 채택 및 `claude_self_review.md` §1 A행(그리퍼 범위 mock만 확인)에 비추어 유효(`M2-05` 연계). |
| E-11 | 유지 | P2 | `plan.md`·`claude_self_review.md`에 반박 근거 없음. |
| E-12 | **변경** | **P0** | `D-04`(P0)와 동일 결함. `zero` 안전 검증 무력화 및 `NaN` 우회로 로봇 송신 가능성(`D-04`)이므로 P0로 통일 상향. |
| E-13 | 유지 | P2 | `plan.md`·`claude_self_review.md`에 반박 근거 없음. |
| F1-01 | 유지 | P0 | `plan.md` §5 `Y B8`(`allow_real` 잠금) 정면 위반; `claude_self_review.md` §1 F행 누락. |
| F1-02 | 유지 | P0 | `plan.md` §5 `F8 분류`가 해결했다고 명시한 `X S6` 결함이 Y `Rby1Env.step()`에서 그대로 재발. |
| F1-03 | 유지 | P0 | `plan.md` §3 Q2/Q3/Q4·§5 `Y B7` 안전 정지·watchdog 요구 위반; 예외 시 `hold_time` 동안 마지막 목표 추종 위험. |
| F1-04 | 유지 | P1 | `claude_self_review.md` §1 F행 정지 경로 자체 검토 누락. |
| F1-05 | 유지 | P1 | `claude_self_review.md` §2 #2·§3이 `cancel_control` SDK 명세 부족·실기 미확인을 직접 인정(`[의심]` 유지). |
| F1-06 | **변경** | **P0** | `D-04`(P0)·`E-12`와 동일 결함. `zero` 검증 은닉 및 `NaN` 우회로 로봇 송신 가능하므로 P0로 통일 상향. |
| F1-07 | 유지 | P1 | `plan.md` §3 Q3(ADR-037)로 도입한 독립 watchdog의 고아 프로세스 누수·오정지 위험. |
| F1-08 | 유지 | P1 | `plan.md` §1 #16(`full` 단계 이식)과 Y `safety.yaml`/`checks.py` 단일 좁은 박스·전역 `over_insertion` 간 구조 충돌. |
| F1-09 | **변경** | **P1** | `plan.md` §2·§5 `단계 강제`·§2 사양(placeholder 거부)과 대조 시 `approved_by` 대문자/placeholder 및 `approved_date` 공백·형식 미검증은 사양 직접 위반이며 `F2-03`(P0) 우회의 핵심 축이므로 P1로 상향(`F2-11`과 일부 중복). |
| F1-10 | **변경** | **P0** | `E-02`(P0)와 동일 결함. `plan.md` §3 Q7(`hold_time=1.0 s`) 안전 가정을 깨뜨리므로 `E-02`와 통일해 P0로 상향. |
| F1-11 | 유지 | P2 | `claude_self_review.md` §3이 카메라 지연 실기 미확인을 인정; 동결 프레임 미감지 위험 유지. |
| F1-12 | 유지 | P2 | `plan.md` §1 "버리는 구현"에서 폐기한 `move_to_ready_pose`가 `HoldRby1`에 미차단 잔존(`claude_self_review.md` §1 F행 반박) + `teleop_until_start` 대기 행·램프 누수 유효. |
| F1-13 | 유지 | P2 | `claude_self_review.md` §1 G행이 timeout에 기대어 `hold 1 s`를 보장한다고 서술하므로 `timeout_ms <= 0` 미차단 `[의심]` 유지. |
| F2-01 | 유지 | P0 | `plan.md` §3 Q5(ADR-039)의 첫 실로봇 관문 `dry --real`이 무조건 `TypeError`로 중단됨. |
| F2-02 | 유지 | P0 | `plan.md` §3 Q6(ADR-040) 및 `claude_self_review.md` §1 F·G행("영상 인코딩 비대기", "`cancel_control` 정지") 정면 위반. |
| F2-03 | 유지 | P0 | `plan.md` §5 `단계 강제 우회`·§3 Q8 수정에도 placeholder 승인·`stages` 하한 부재·임의 `--safety` 경로로 단계 강제 무력화. |
| F2-04 | 유지 | P1 | `plan.md` §3 Q5(ADR-039: `dry` 실로봇 읽기 전용) 정면 위반(서보 전원 투입 + 그리퍼 물리 호밍). |
| F2-05 | 유지 | P1 | `plan.md` §7 Step 2가 Y 로더를 채택했으나 `limits`·`gate` 부호·순서 미검증(`[의심]` 유지). |
| F2-06 | 유지 | P1 | 예외 문자열 정확 일치 의존에 대한 안전 근거 없음(`[의심]` 유지). |
| F2-07 | 유지 | P1 | `plan.md` §5 `Y B17`·`claude_self_review.md` §1 B행과 달리 `zero` 증거 `max_residual_q`가 왼팔 `7:14`만 검사. |
| F2-08 | 유지 | P1 | `claude_self_review.md` §1 J행의 `stage_key` 열거 자체에 `--config`(`robot.yaml`)가 빠져 있음을 확인. |
| F2-09 | **변경** | **P1** | `plan.md` §5 `Y B8`(`allow_real: false→true` 전환) 및 `단계 강제`(`mock→dry --real`)와 대조 시, 추적 파일 `configs/safety.yaml`·`configs/robot.yaml` 편집만으로 `code_version()`이 바뀌어 `mock` 통과가 즉시 무효화되는 운영 충돌 발생(상위 `.git` 오인식·untracked 내용 미해시 포함) → P1 상향. |
| F2-10 | 유지 | P2 | `claude_self_review.md` §1 E행("`build()`에서 거부")과 실제 코드(`robot.connect()`·`StageLog` 무효화 이후 검사) 불일치 + 리스너·텔레옵 미정리 유효. |
| F2-11 | 유지 | P2 | `rotation_axes` 범위·중복 미검증 및 `gate.empty: off` PyYAML `False` 파싱 함정 유효(`F1-09`와 일부 중복). |
| F2-12 | 유지 | P2 | `claude_self_review.md` §1 F행·§2 #3("증거 sha256·기준 재확인으로만 열림")에 반하는 `proven()` 교차 검증 미비·`ab` 0회 허점·주석 불일치 유효. |
| F2-13 | **변경** | **P1** | `claude_self_review.md` §1 F행·§3이 "watchdog 자체 연결의 제어 영향은 실기 미확인"이라 명시함에도 팔 이동 전 유일한 실로봇 검증 단계인 `dry`가 `Watchdog`을 전혀 기동하지 않아 `base_only`에서 첫 검증이 이뤄지는 안전 리스크 → P1 상향. |

---

## 4. 사양 재검토

1. **§2 보충 ADR-036(`cancel_control` 정지)의 SDK 동작 검증 요건 부재**: `docs/crossval/claude_self_review.md` §2 #2가 인정하듯 `cancel_control` 이후 팔이 힘을 잃지 않는다는 사실은 사용자 확인에 기대고 있으며, SDK 헤더(`rby1-sdk/include/rby1-sdk/robot.h:324-329`)는 동작 명세가 한 줄뿐이다. 특히 (a) `Watchdog`과 실행기가 이중으로 `cancel_control()`을 호출할 때 이미 취소된 상태에서의 반환값(`F1-05`)과 (b) 취소 직후 그리퍼 파지력·제어 관리자 상태가 확정되지 않았다. 실로봇 `base_only` 진입 전 무부하·저속 조건에서 `cancel_control()` 단일/이중 호출 및 그리퍼 유지 동작을 확인하는 명시적 사전 점검 항목을 사양에 추가할 필요가 있다.
2. **§2 보충 ADR-039(`dry` 실로봇 읽기 전용)와 플러그인 연결(ADR-008)의 충돌**: ADR-039는 `dry`를 실로봇 읽기 전용으로 규정하나, 통합 구현은 플러그인 `HoldRby1.connect()`를 호출해 서보 전원 투입과 그리퍼 물리 호밍을 수행한다(`F2-04`). `dry`를 서보 미여자·그리퍼 미호밍의 순수 SDK 읽기 전용으로 엄격히 분리할지(권장), 그리퍼 호밍을 허용 예외로 둘지 사양 차원에서 명확히 확정해야 한다.

---

## 5. 커버리지 표

| 체크리스트 항목 | 확인함/못함 | 방법(정적 읽기, 첨부 범위) |
|---|---|---|
| Pass 1 지적 묶음(D·E·F1·F2, 48건) 전수 대조·재평가 | 확인함 | 정적 읽기 (`pass1_digest_m2.md` ↔ `docs/merge/plan.md`, `docs/crossval/claude_self_review.md`) |
| (a) 통합 결정 이의 검토 (`plan.md` §0~§5, #6~#19) | 확인함 | 정적 읽기 (`docs/merge/plan.md` ↔ Pass 1 지적) |
| (b) Claude 자체 검토 누락 항목 대조 (영역 B·C·D·E·F·G·J) | 확인함 | 정적 읽기 (`docs/crossval/claude_self_review.md` §1~§3 ↔ Pass 1 지적) |
| (c) 버려진 브랜치(X/Y) 구현 비교 | 부분 확인 | 정적 읽기 (`docs/merge/plan.md` §1·§2 요약 기반; 원 브랜치 코드·분석서 미첨부) |
| 통합본 소스코드 직접 재확인 | 못함 | Pass 2 규칙에 따라 코드 사본 미첨부(Pass 1 `파일:줄` 근거만 사용) |
| 단위 테스트·실로봇 실행 검증 | 못함 | 실행 불가(`[의심]` 항목은 7절에 `unittest` 재현 코드 제시) |

---

## 6. 확인하지 못한 것과 이유

- **통합본 원문 소스코드 전체**: Pass 2 프롬프트에 코드 사본이 첨부되지 않아 Pass 1 보고서의 `파일:줄` 근거를 기준으로 판단했다. 특히 `rby1_resfit/executor/robot_run.py`의 `check_actor()`·`stage_train()` 내부가 `alignment_rule`을 실제로 검사하는지(`M2-02`)와 `rby1_resfit/robot/hold_rby1.py`·`rby1-lerobot`(`gripper.py`)가 정규화 그리퍼 관측값을 `[0, 1]`로 클리핑하는지(`M2-05`)는 직접 확인하지 못해 `[의심]`으로 두고 7절에 재현 테스트를 제시했다.
- **X·Y 브랜치 분석 원문 및 원본 코드**: `docs/merge/analysis_X.md`, `analysis_X_6632c14.md`, `analysis_Y.md`와 두 브랜치 소스가 첨부되지 않아 `docs/merge/plan.md`의 기술 범위 안에서만 비교했다.
- **`docs/merge/verify_result.md`, `docs/12_decisions.md`, `rby1-sdk` 원문**: 미첨부되어 ADR 전문 및 종단 검증 세부 로그와 대조하지 못했다.

---

## 7. 재현 테스트 코드

### `M2-02`: `session.run_attempt()`의 `alignment_rule` 불일치 미거부 재현

> **참고**: Pass 2에는 `session.py` 원문이 첨부되지 않았으므로, `inspect.signature`로 `run_attempt`의 키워드 인자 구성을 확인해 호출한다. 아래 테스트는 `checkpoint`에 저장된 `alignment_rule`과 실행 `rule`이 다를 때 `ValueError`가 발생해야 함을 검증한다. **기대 결과**: `with self.assertRaises(ValueError):`가 예외 없이 통과(또는 다른 예외로 진행)해 `AssertionError: ValueError not raised`로 실패하면 `session.run_attempt()`의 `alignment_rule` 검증 누락 결함이 재현된다.

```python
import inspect
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path
from unittest import mock

import torch

from rby1_resfit.executor import session
from rby1_resfit.executor.stage_detector import Rule


class TestM202AlignmentRuleBinding(unittest.TestCase):
    def test_run_attempt_rejects_mismatched_alignment_rule(self) -> None:
        ckpt_rule = Rule(close=0.3, opened=0.7, empty=0.1, near=0.05, far=0.08, n_on=3, n_off=5)
        run_rule = Rule(close=0.4, opened=0.8, empty=0.15, near=0.04, far=0.09, n_on=3, n_off=5)
        self.assertNotEqual(asdict(ckpt_rule), asdict(run_rule))

        with tempfile.TemporaryDirectory() as td:
            ckpt_path = Path(td) / "snapshot.pt"
            torch.save(
                {
                    "setup": {"port_id": "test"},
                    "synthetic": False,
                    "task": "Pick up the connector with your left hand, grasp its head with your right hand, align it as you pass it back to your left hand, then support the board with your right hand while inserting the connector into the port with your left hand.",
                    "alignment_rule": asdict(ckpt_rule),
                    "actor": {},
                },
                ckpt_path,
            )

            sig = inspect.signature(session.run_attempt)
            self.assertIn("checkpoint", sig.parameters)
            self.assertIn("rule", sig.parameters)

            dummy_env = mock.MagicMock()
            dummy_policy = mock.MagicMock()
            dummy_limits = mock.MagicMock()
            dummy_operator = mock.MagicMock()
            dummy_kin = mock.MagicMock()

            kwargs = {}
            for name, param in sig.parameters.items():
                if name == "checkpoint":
                    kwargs[name] = ckpt_path
                elif name == "rule":
                    kwargs[name] = run_rule
                elif name == "env":
                    kwargs[name] = dummy_env
                elif name == "policy":
                    kwargs[name] = dummy_policy
                elif name == "limits":
                    kwargs[name] = dummy_limits
                elif name == "operator":
                    kwargs[name] = dummy_operator
                elif name in ("kinematics", "kin"):
                    kwargs[name] = dummy_kin
                elif name == "setup":
                    kwargs[name] = {"port_id": "test"}
                elif name == "task":
                    kwargs[name] = (
                        "Pick up the connector with your left hand, grasp its head with your right hand, "
                        "align it as you pass it back to your left hand, then support the board with your "
                        "right hand while inserting the connector into the port with your left hand."
                    )
                elif param.default is inspect.Parameter.empty:
                    kwargs[name] = mock.MagicMock()

            with mock.patch.object(session, "collect", side_effect=AssertionError("collect should not be reached on rule mismatch")):
                with self.assertRaises(ValueError):
                    session.run_attempt(**kwargs)


if __name__ == "__main__":
    unittest.main()
```

---

### `M2-05`: `episode_runner._validate()`의 그리퍼 미세 오버슈트(`-1e-4`, `1.0001`) 거부 재현

> **기대 결과**: `episode_runner._validate(obs)`가 `-1e-4` 또는 `1.0001`의 미세 엔코더 오버슈트에서 `ValueError`를 발생시켜 테스트가 실패하면, 호밍 기반 정규화 출력에 대한 공차/클리핑 부재로 실기 시도가 무효 중단될 위험이 재현된다.

```python
import time
import unittest

import numpy as np

from rby1_resfit.executor import episode_runner


class TestM205GripperOvershootTolerance(unittest.TestCase):
    def _make_obs(self, g_right: float, g_left: float) -> episode_runner.Observation:
        state = np.zeros(16, dtype=np.float32)
        state[14] = g_right
        state[15] = g_left
        img = np.zeros((8, 8, 3), dtype=np.uint8)
        return episode_runner.Observation(
            state=state,
            images={"front": img, "left": img, "right": img},
            timestamp=time.monotonic(),
        )

    def test_validate_handles_tiny_encoder_overshoot_without_aborting(self) -> None:
        for g_right, g_left in [(-1e-4, 0.5), (0.5, 1.0001)]:
            obs = self._make_obs(g_right, g_left)
            # 결함이 있으면 여기서 ValueError가 발생해 테스트가 실패한다.
            episode_runner._validate(obs)


if __name__ == "__main__":
    unittest.main()
```

