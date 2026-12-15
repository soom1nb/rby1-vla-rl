---
reviewer: gemini (gemini-4-neon-high, agy)
type: recheck
tag: pass3
date: 20261215
inputs: [docs/crossval/resolution.md docs/crossval/reviews/_prompts/recheck_diff.patch]
---

## §1 결론

**실로봇 RL 진입 불가.** Pass 3 수정(`f7ada09..ce96f8d`)으로 주요 결함 다수가 해소되었으나, 이번 diff 자체에 **안전·세션 안정성 관련 새 P0 결함 2건**(`R-01` 워치독 정상 정지 후 종료 시 F8이 `SystemFault`로 오분류될 위험 `[의심]`, `R-02` `cancel()` 실패 시 `reset()`/`attempt()`의 무보호 `stop()` 재호출 및 `reset()` 외부 `finally: disarm()`으로 인한 세션 크래시·로그 유실 `[정적 확인]`)과 새 P1 결함 3건(`R-03`~`R-05`)이 들어갔다. 여기에 `resolution.md` §3의 미수정 P1(`E-08`, `M3-01`, `F2-13`, `M3-03`/`C2-07`, `M2-02`)과 §4의 실기 안전 미결 항목(`K24`, `K27`, `K30` dry 서보/호밍, `K35`, `ADR-043` 1e-6 허용오차, `noise_clip`)이 그대로 남아 있고, 수정 이후 전체 `./verify.sh` 및 `K14` 테스트도 실행되지 않아 실로봇 진입은 불가하다.

---

## §2 수정 판정 표

| 묶음 | 지적 ID | 판정 | 근거(file:line) | 비고 |
|---|---|---|---|---|
| K1 불변식 위반이 F8로 삼켜짐 | A-02 B-02 D-04 E-12 F1-06 G-05 | 해소 | `rby1_resfit/executor/episode_runner.py:225-238`, `rby1_resfit/executor/robot_run.py:413-418` | 첫 명령 뒤 `zero_required` 위반과 비유한·범위초과 residual이 `SystemFault`로 전환되고 `zero_check` 표시도 유지됨. (`rby1_env.py:160-169`의 `_send` 인바리언트 `Rejected`는 첫 명령 전에 걸리므로 영향은 낮으나 `SystemFault`가 더 일관적) |
| K3 행동 정규화 clamp | B-01 C1-01 C2-02 | 해소 | `rby1_resfit/rl/learner.py:292-295`, `rby1_resfit/tests/test_rl.py:258`, `docs/12_decisions.md:318` | `_normalize_action`의 `.clamp(-1, 1)` 제거 확인 |
| K6 연속 추론 정지 시간 | A-07 E-02 G-01 F1-10 | 부분 해소 | `rby1_resfit/executor/episode_runner.py:174, 195-198, 248` | 게이트 전환 재추론의 `policy.latency` 합산과 `check(..., pause=pause)` 전달은 반영됨. 단, 두 추론 사이의 `observe()` 재시도(K7)와 `learner.act()` 소요 시간은 `pause`에서 빠짐. `ChunkPolicy.action`이 캐시 스텝에서 `self.latency=0`으로 초기화하는지는 diff 밖(`[미확인]`) |
| K7 관측 신선도 | E-01 E-04 G-02 G-06 | 부분 해소 | `rby1_resfit/executor/rby1_env.py:83-99` | 최대 10회(`period/10`) 재시도로 연속 `observe()` 크래시는 해소. 다만 재시도 루프 안에서 `self.beat()`를 호출하지 않아(`rby1_env.py:99`) 실카메라 지연 시 워치독 하트비트가 굶을 수 있음(`R-06`). 타임스탬프 합성은 §4 K35에 미결 |
| K8 π0.5 그리퍼 범위 | A-03 | 해소 | `rby1_resfit/executor/pi05_client.py:140-142` | `ChunkPolicy`에서 `chunk[:, 14:]`를 `[0, 1]`로 clip 확인. (`precompute_base_actions.build`가 `ChunkPolicy`를 경유해 오프라인 `a_base`도 동일하게 잘리는지는 diff 밖 `[미확인]`) |
| K10 녹화 중 DB 쓰기 | A-01 | 해소 | `rby1_resfit/robot/recording_rby1.py:56, 67-75`, `rby1_resfit/robot/hold_rby1.py:31` | 읽기 전용 `configure()`를 상위 클래스 `RecordingRby1`로 이동해 녹화·실행 모두 DB 쓰기 차단 확인 |
| K14 precompute 게이트 기준 | A-11 D-03 E-07 | 해소 | `rby1_resfit/data/precompute_base_actions.py:148, 155` | CLI `--safety` 기본값을 `configs/safety.yaml`로 두고 `load_safety(args.safety).rule`을 무조건 로드함. 단, `resolution.md`에 따르면 미실행 상태이며 `build()` 직접 호출 기본값은 diff 밖(`[미확인]`) |
| K15 성공 판정 우선순위 | D-06 E-06 I-01 M2-01(일부) | 부분 해소 | `rby1_resfit/executor/episode_runner.py:308-309, 330-332`, `rby1_resfit/tools/ab_assign.py:118-120`, `docs/10_evaluation_protocol.md:101` | 동시 스텝 `success` 우선, `full_task`의 `alignment_step=None` 성공 허용, `full.csv` 빈 `residual_on_step` 허용은 반영됨. 단, `full_task`에서 운영자 `1` 입력 *전*에 `gate.failure`가 먼저 발생하면 여전히 루프가 즉시 `break`되고, `episode_runner.py:308`은 ADR-046과 달리 `full_task` 외 모드에도 적용됨(`R-07`) |
| K19 dx 폭 | A-10 D-07 E-09 | 해소 | `rby1_resfit/executor/session.py:139-140` | `actor`가 있으면 `len(self.actor.config.scale)` 폭으로 0 벡터 반환 확인 |
| K20 실로봇 송신 허가 | F1-01 | 해소 | `rby1_resfit/executor/rby1_env.py:163-164` | `_send()`에서 `not self.is_mock and not self.allow_real` 차단 확인 |
| K21 송신 직후 정지 | F1-02 | 해소 | `rby1_resfit/executor/episode_runner.py:31-32, 128, 316-322`, `rby1_resfit/executor/robot_run.py:419-422` | `SafetyStop`으로 첫 명령 송신 후 무전이 정지를 `F8`, `steps=1`, `transitions=0`으로 기록하고 버퍼에는 넣지 않음. (`session.run_attempt`가 `SafetyStop`을 `Rejected`로 감싸지 않는지 및 `_send`의 `self.sent` 증가 시점은 diff 밖 `[미확인]`) |
| K22 리셋 예외 | F1-03 F2-02 | 부분 해소 | `rby1_resfit/executor/robot_run.py:279-289` | 리셋 본문의 일반 예외는 포착하나, 외부 `finally: ctx.env.disarm()`(`robot_run.py:288`)과 `except` 내 무보호 `ctx.env.stop()`(`280, 284`)이 예외 시 세션을 크래시시킴(`R-02`) |
| K23 정지 순서 | F1-04 | 새 결함 | `rby1_resfit/executor/rby1_env.py:122-125, 227-229, 255-259`, `rby1_resfit/executor/robot_run.py:280, 284, 414, 420, 424, 433` | `cancel()` 성공 뒤 `_moving = False`로 바꾼 것은 타당하나, 실패 시 `_moving=True` 유지로 인해 `robot_run.py`의 `except` 블록 내 무보호 `ctx.env.stop()`이 연쇄 크래시(`R-02`). 또한 `move_joints`/`teleop_until_start`가 `BaseException`(`KeyboardInterrupt`)을 놓침(`R-05`) |
| K25/K26 watchdog | F1-07 G-08 G-09 | 부분 해소 | `rby1_resfit/safety/watchdog.py:94-97, 113-118`, `rby1_resfit/executor/rby1_env.py:134-143` | `arm()` 실패 정리와 `close()`의 `terminate()`는 반영됨. 단, `require()`의 죽은 자식 검사가 `status in (-1, 2)`보다 먼저 와 정상 안전 정지를 `SystemFault`로 오분류할 위험(`R-01` `[의심]`), `close()`에 `kill()` 폴백 부재(`R-06`) |
| K28 dry 기록 TypeError | F2-01 J-01 M3-06(1) | 부분 해소 | `rby1_resfit/executor/robot_run.py:565` | `run_dry`의 중복 `"stage"` 키 제거로 `TypeError` 자체는 해소. 단, `resolution.md` 자체도 인정하듯 `M3-06(1)`에 해당하는 dry 기록 회귀 테스트가 여전히 없음 |
| K29 승인 문자열 | F2-03(일부) F1-09 | 해소 | `rby1_resfit/safety/config.py:21, 80-86, 101-106`, `rby1_resfit/tests/crossval_gemini/test_safety_file.py:17-30` | 대소문자 무관 자리표시자·`<`·`결정 필요` 및 비ISO 날짜 거부 확인. (`approved` 프로퍼티 자체는 `TBD`를 True로 두므로 실경로가 반드시 `require_approval()`을 쓰는지 유의 필요) |
| K31 safety 값 검증 | F2-05 F1-09 | 해소 | `rby1_resfit/safety/config.py:166-170, 184-187`, `rby1_resfit/tests/crossval_gemini/test_safety_file.py:32-57` | YAML 1.1 `off`(`False`) 허용과 `rotation_axes` 정수·범위·중복 검사 추가 확인. (`Residual`/`Reset` 양수 검증은 diff 밖 `[미확인]`) |
| K34 설정 바인딩 | F2-08 J-02 I-09 | 해소 | `rby1_resfit/executor/robot_run.py:101-104, 675-678, 829` | `stage_key`에 `config` digest 추가, `stage_ab` `binding`에 `code`, `config`, `prompt` 추가 확인 |
| K37 교환 대기 | C2-01 G-10 M1-01 MB-05 | 해소 | `rby1_resfit/executor/exchange.py:29, 50, 78, 101, 187-188, 229-230`, `rby1_resfit/tests/crossval_gemini/test_learner_io.py:18-28` | `receive`의 `latest()`/`sync()` 재시도 중 `deadline` 준수 및 3개 `rsync` 호출 모두 `BatchMode=yes`, `ConnectTimeout=10` 적용 확인 |
| K38 중간 체크포인트 충돌 | C2-03 | 해소 | `rby1_resfit/rl/train.py:212-213`, `rby1_resfit/tests/crossval_gemini/test_learner_io.py:30-33` | 학습 시작 전 `{output.stem}.ep*.pt` 잔존 검사 및 테스트 확인 |
| K42 녹화 q 덮어쓰기 | H-05 | 부분 해소 | `rby1_resfit/data/stage_recorder.py:144, 224-240`, `docs/05_data_collection.md:76`, `rby1_resfit/tests/crossval_gemini/test_recording_outcome.py:26-35` | 리셋 중 `q`에서 `"q"` 키 기록을 생략하고 `begin_save`에서 `_kept(ep)`로 보호했으나, 리셋 루프 종료 시 `end_loop()`가 `_resetting`을 `False`로 바꾸면 여전히 `"aborted"`로 덮어써질 위험(`R-03` `[의심]`). 테스트가 `end_loop()`를 누락함 |
| K44 블라인드 콘솔 | I-03 M3-06(3) | 부분 해소 | `rby1_resfit/executor/robot_run.py:239, 431, 443-444, 674` | `stage_ab`에서 `ctx.blind=True` 설정 및 `not_started`/`system_fault` 콘솔 사유 마스킹 반영. 단, `M3-06(3)` 전용 회귀 테스트가 추가되지 않았고 `robot_run.py:450` 이후 출력 경로는 diff 밖(`[미확인]`) |
| K47 시작 오차 NaN | I-06 | 해소 | `rby1_resfit/tools/sample_starts.py:151`, `rby1_resfit/tests/crossval_gemini/test_evaluation_records.py:46-51` | 비유한 오차를 `None`(`null`)로 변환해 엄격 JSON 유지 확인 |
| K48 full 혼합 | I-08 | 해소 | `rby1_resfit/executor/evaluation.py:143-147`, `docs/10_evaluation_protocol.md:101`, `rby1_resfit/tests/crossval_gemini/test_evaluation_records.py:35-44` | `export_full`에서 `code`, `safety`, `actor_sha256` 혼합 거부 확인. (참고: `config`/`calibration`/`pi05` 혼합은 검사하지 않음) |
| K49 코드 버전 범위 | J-03 F2-09 M2-04(일부) | 새 결함 | `rby1_resfit/executor/robot_run.py:75, 88-97`, `rby1_resfit/tools/deploy_stamp.py:19-20, 31-33, 51-55` | 범위 확대 및 `.git` 존재 검사는 반영되었으나, `git ls-files`에 `-z`가 없어 비ASCII 추적 외 파일명에서 `OSError` → `stamped_version`으로 조용히 폴백하며, 서브모듈 시 `CalledProcessError` 폴백 위험(`R-04`) |
| K12 task_index | D-05 H-01(QA 부분) | 해소 | `rby1_resfit/data/qa_episodes.py:122-135, 150`, `rby1_resfit/tests/crossval_gemini/test_qa_task_index.py` | `meta/tasks.parquet`에서 에피소드 자기 task의 `task_index` 조회 및 검증 확인. (변환기 부분은 §4 이관) |
| K50 런북 `~` | J-04 | 해소 | `docs/09_operations_runbook.md:71-73` | 큰따옴표 `C`, `S` 내부의 `~`를 `$HOME`으로 교체 확인 |
| K51 README mock | J-05 | 해소 | `rby1_resfit/README.md:84, 90`, `docs/09_operations_runbook.md:70` | `runs/stage_log.jsonl`, 재실행 시 뒤 단계 취소, `~/rb_runs/mock` 경로 명시 확인 |

---

## §3 새 지적 표

| ID | 심각도 | 위치 | 문제 | 근거 | 확인 수준 | 제안 |
|---|---|---|---|---|---|---|
| R-01 | P0 | `rby1_resfit/safety/watchdog.py:94-97` | `require()`가 `status.value in (-1, 2)` 검사보다 먼저 `child.pid is not None and not child.is_alive()`를 검사해 `SystemFault`를 올린다. 워치독 자식이 부하 한계(`2`)나 정지 키(`-1`)로 `cancel_control`을 마치고 정상 종료(`exitcode == 0`)하는 구조라면, 모든 워치독 안전 정지가 F8(보상 0)이 아니라 `SystemFault`(무효 `x`)로 버려져 사양 §2를 위반한다 | `rby1_resfit/safety/watchdog.py:94-97` (자식 프로세스 루프가 diff에 없어 종료 여부 확인 필요) | `[의심]` | 자식이 종료된 경우 `exitcode != 0`이거나 `status.value not in (-1, 2)`일 때만 `SystemFault`를 올리고, `status.value in (-1, 2)`이면서 정상 종료(`exitcode == 0`)이면 `Rejected`(F8)로 처리한다 |
| R-02 | P0 | `rby1_resfit/executor/robot_run.py:279-289, 405-435`, `rby1_resfit/executor/rby1_env.py:122-125` | K23에서 `cancel()` 실패 시 `self._moving = True`를 유지하게 되어, `cancel()`이 예외를 내면 `reset()`(`280, 284`)과 `attempt()`(`414, 420, 424, 433`)의 `except` 블록 안 무보호 `ctx.env.stop()`이 다시 예외를 던져 전체 세션이 크래시하고 `attempt()`의 `cycle_log.jsonl` 기록·영상 정리가 유실된다. 또한 `reset()`의 `finally: ctx.env.disarm()`(`288`)이 `except` 바깥에 있어 워치독 정리 실패(`SystemFault`)도 세션을 크래시시킨다(ADR-040/K22 위반) | `rby1_resfit/executor/rby1_env.py:122-125`, `rby1_resfit/executor/robot_run.py:279-289, 405-435` | `[정적 확인]` | `robot_run.py`에서 `except` 및 `finally`의 `stop()`/`disarm()` 호출을 예외 안전 헬퍼로 감싸 실패를 기록·출력하되 세션과 로그 기록이 끊기지 않게 한다 |
| R-03 | P1 | `rby1_resfit/data/stage_recorder.py:144, 224-225`, `rby1_resfit/tests/crossval_gemini/test_recording_outcome.py:26-35` | `begin_save()`가 `self._kept(ep)`(`self._resetting and ep.outcome in ...`)로 `aborted` 덮어쓰기를 막는다. 실제 녹화에서 리셋 루프가 끝난 뒤 `end_loop()`가 호출되고 그다음 `begin_save()`가 호출될 때, `end_loop()`가 `self._resetting = False`로 바꾸면 `begin_save()`에서 `_kept(ep)`가 `False`가 되어 판정이 여전히 `"aborted"`로 덮어써진다. 새 테스트도 `on_key("q")` 뒤 `end_loop()`를 호출하지 않았다 | `rby1_resfit/data/stage_recorder.py:144, 224-225`, `rby1_resfit/tests/crossval_gemini/test_recording_outcome.py:22-35` (`end_loop` 본문은 diff 밖) | `[의심]` | 리셋 중 `q`를 눌렀을 때 판정 보존 여부를 `EpisodeState` 플래그(예: `ep.keep_outcome = True`)에 저장해 `end_loop()` 이후 `begin_save()`에서도 유지되게 하고, 테스트에 `self.rec.end_loop()`를 추가한다 |
| R-04 | P1 | `rby1_resfit/executor/robot_run.py:75, 92-97` | (1) `git ls-files --others --exclude-standard -- *CODE_PATHS`에 `-z`가 없어 비ASCII(한글 등) 추적 외 파일이 있으면 git의 기본 따옴표/8진수 이스케이프 때문에 `(REPO / name).read_bytes()`가 `FileNotFoundError`(`OSError`)를 내고, `except (OSError, CalledProcessError)`가 이를 삼켜 `stamped_version(REPO)`로 폴백한다(오래된 스탬프가 있으면 더티 코드 우회, 없으면 `"unknown"`). 깨진 심볼릭 링크·중첩 git 디렉터리도 동일. (2) `third_party/lerobot`이나 `rby1-lerobot`이 서브모듈이면 `third_party/lerobot/src` pathspec이 `CalledProcessError`로 동일 폴백을 유발한다 | `rby1_resfit/executor/robot_run.py:75, 92-97` | `[정적 확인]` (서브모듈 여부는 `[의심]`) | `git ls-files -z`로 NUL 분리 파싱하고, `.git`이 있을 때는 git/해시 오류를 `stamped_version`으로 조용히 폴백하지 않는다. 비정규 파일(심볼릭 링크/디렉터리)을 분기 처리하고 서브모듈 여부를 확인한다 |
| R-05 | P1 | `rby1_resfit/executor/rby1_env.py:227-229, 255-259` | `move_joints()`와 `teleop_until_start()`가 `except Exception:`만 잡아 `self.stop()`을 호출한다. 같은 파일의 `arm()`(`137`)과 달리 `BaseException`(`KeyboardInterrupt`)을 놓쳐 리셋/텔레옵 중 Ctrl-C 시 `cancel_control` 없이 빠져나갈 수 있다 | `rby1_resfit/executor/rby1_env.py:137` vs `227-229, 255-259` | `[정적 확인]` | `except BaseException:` 또는 `try ... finally: self.stop()`으로 변경한다 |
| R-06 | P2 | `rby1_resfit/safety/watchdog.py:113-116`, `rby1_resfit/executor/rby1_env.py:87-99` | (1) `Watchdog.close()`가 `terminate()` + `join(2)` 뒤에도 자식이 살아 있을 때 `kill()`(`SIGKILL`) 폴백이 없어 고아 모니터가 다음 시도 제어를 취소할 수 있다. (2) `Rby1Env.observe()`의 최대 10회 재시도 루프 안에서 `self.beat()`를 호출하지 않아 실카메라 3대 읽기 지연 시 워치독 하트비트가 끊길 수 있다 | `rby1_resfit/safety/watchdog.py:113-116`, `rby1_resfit/executor/rby1_env.py:87-99` | `[정적 확인]` | `Watchdog.close()`에 `if self.child.is_alive(): self.child.kill(); self.child.join(1)`을 추가하고, `observe()` 재시도 루프 안에서도 `self.beat()`를 호출한다 |
| R-07 | P2 | `rby1_resfit/executor/episode_runner.py:308-313`, `docs/12_decisions.md:321` | ADR-046은 "전체 작업 모드는 운영자 성공 판정이 게이트 실패보다 우선"이라 명시했으나 `episode_runner.py:308`은 `full_task` 조건 없이 전 모드에 적용된다. 또한 `full_task`에서 운영자 `1` 입력 *전* 스텝에 `gate.failure`가 먼저 발생하면 루프가 즉시 `break`되어 전체 작업 시도가 조기 종료된다 | `rby1_resfit/executor/episode_runner.py:308-313`, `docs/12_decisions.md:321` | `[정적 확인]` | `full_task`에서 `gate.failure`가 전체 작업 루프를 조기 중단하지 않도록 정책을 정리하고, ADR-046과 코드 조건(`full_task`)을 일치시킨다 |

---

## §4 진입 전 필수 항목

- **새 지적 (Pass 3 diff 회귀·결함)**: `R-01`, `R-02`, `R-03`, `R-04`, `R-05`
- **미수정 항목 (`resolution.md` §3)**: `E-08`, `M3-01`, `F2-13`, `M3-03`/`C2-07`, `M2-02` (회귀 방지 테스트 포함 시 `F2-06`, `M3-06(1)`, `M3-06(3)`)
- **미결/미확인 항목 (`resolution.md` §4 — 실로봇 안전·구동 차단)**:
  - 실기 접속/정지/리셋 전 필수: `K24`(`F1-05`, `G-04`), `K27`(`B-09`, `F1-08`), `K29 일부`(`F2-03`), `K30`(`F2-04`, `MB-01`), `K35`(`G-03`, `MB-03`), `ADR-043`(리셋 `1e-6` 허용오차 및 텔레옵 스텝)
  - RL 학습 진입 전 추가 필수: `noise_clip`(`C1-02`, `B-07`, `M1-03`), `K12 변환기`(`H-01`, `MB-07`, 다중 지시문 변환 시), `C1-05`
  - `full` 평가 진입 전 추가 필수: `K46`(`I-05`)
- **검증 절차**: 위 수정 반영 후 전체 `./verify.sh`(단위 테스트 + `crossval_gemini` + e2e 1~10) 및 `K14`(`precompute_base_actions`) 실행 확인

---

## §5 `resolution.md` §2("결함이 아님") 반박 및 미확인 항목

첨부 파일(`resolution.md`, `recheck_diff.patch`)만으로 반박할 수 있는 항목은 아래 3건이다.

1. **`M3-06` (`resolution.md` §2 마지막 행)**: "(1)과 (3)은 위에서 수정했다"고 했으나, `resolution.md` §1 K28 스스로 **"dry 전용 회귀 테스트는 없음"**이라 적었고, diff에도 K44(`M3-06(3)` blind A/B 콘솔 마스킹) 전용 테스트가 추가되지 않았다. 코드 수정과 별개로 검증 공백(`M3-06(1)`, `M3-06(3)`)은 아직 닫히지 않았다. 또한 `test_robot_run.py:189-196`은 0 초기화 `init.pt`로 `alignment_step == 13`만 검사해 비영(nonzero) residual 적용 경로까지는 검증하지 않는다.
2. **`K17` (`E-05`)**: "히스테리시스는 관측 단위로 센다"고 했으나, `rby1_env.py:85-95`와 `episode_runner.py:158-161`을 보면 `observe()`는 30 Hz 제어 주기가 아니라 새 로봇 상태 샘플(`count != self._count`)이 도착할 때마다 즉시 반환한다. 따라서 `n_on` 루프의 실제 물리 대기 시간은 제어 주기(30 Hz)가 아니라 SDK 상태 콜백 주기에 종속된다.
3. **`K45` (`I-04`)**: `episode_runner.py:221-225`를 보면 `mode == "base_only"`는 `learner.act(...)` 호출 자체를 건너뛰고, `zero_required`는 `np.array_equal(proposal, base)`(값 동등성, dtype·`-0.0/+0.0` 비트 동일성 미검사)만 확인한다. 즉 `zero` 단계가 0 초기화 출력의 수치 동등성은 검증하지만, `eval`과 `base_only`의 타이밍·실행 경로 완전 동일성까지는 보장하지 않는다.

- **첨부 파일 부재로 `[미확인]`인 §2 항목**: `K4`, `K9`, `K11`, `K13`, `K36`, `MB-02`, `MB-04`, `MB-07`, `MB-08`, `M3-02`, `M3-04` (원본 소스 파일 미첨부).

---

## §6 `[의심]` 항목 재현 테스트 코드

### `R-01`: 워치독 자식이 안전 정지(`status=2` 또는 `-1`) 후 정상 종료할 때 `SystemFault` 오분류 여부

```python
import multiprocessing
import unittest
from unittest.mock import MagicMock

from rby1_resfit.safety.checks import Rejected, SystemFault
from rby1_resfit.safety.watchdog import Watchdog


class WatchdogCleanStopTest(unittest.TestCase):
    def test_clean_exit_after_load_limit_stop_raises_rejected_not_system_fault(self):
        dog = object.__new__(Watchdog)
        dog.status = multiprocessing.Value("i", 2)  # joint load limit stop confirmed
        dog.interrupt = multiprocessing.Event()
        dog.child = MagicMock()
        dog.child.pid = 12345
        dog.child.is_alive.return_value = False
        dog.child.exitcode = 0  # clean exit after cancel_control succeeded

        # 기대: 안전 한계 정지(F8)이므로 SystemFault가 아닌 Rejected여야 한다.
        # 현재 watchdog.py:94는 SystemFault를 발생시켜 이 assert가 실패한다.
        with self.assertRaises(Rejected) as ctx:
            dog.require()
        self.assertNotIsInstance(ctx.exception, SystemFault)


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `dog.require()`가 `SystemFault`를 올리면(`assertNotIsInstance` 실패) 결함 확정. (단, 실제 워치독 자식 루프가 정지 후 `disarm`까지 살아 있는지도 `watchdog.py` 본문으로 함께 확인해야 한다.)

### `R-03`: 리셋 루프 `end_loop()` 이후 `begin_save()`에서 판정 유지 여부

```python
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from rby1_resfit.data.stage_recorder import StageRecorder


class StageRecorderResetEndLoopTest(unittest.TestCase):
    def test_escape_in_reset_keeps_outcome_even_after_reset_end_loop(self):
        with TemporaryDirectory() as tmp:
            rec = StageRecorder(Path(tmp), "full", 30, "task", "left")
            rec.say = lambda msg: None
            rec.start_loop(recording=True, duration=60)
            for key in ("a", "1"):
                rec.on_add_frame()
                rec.on_add_frame()
                rec.on_key(key)
            rec.end_loop()

            rec.start_loop(recording=False, duration=20)
            rec.on_key("q")
            rec.end_loop()  # 실제 LeRobot 리셋 루프 종료 시점

            ep = rec.begin_save(0)
            # 기대: ep.outcome == "success". end_loop()가 _resetting=False로 바꾸면 "aborted"가 되어 실패.
            self.assertEqual(ep.outcome, "success")


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `self.assertEqual(ep.outcome, "success")`가 `"aborted" != "success"`로 실패하면 결함 확정.

### `R-04`: `code_version()`의 비ASCII 추적 외 파일 및 서브모듈 pathspec 오류 여부

```python
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rby1_resfit.executor import robot_run


class CodeVersionEdgeCasesTest(unittest.TestCase):
    def test_non_ascii_untracked_file_does_not_fallback_to_unknown(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
            pkg = repo / "rby1_resfit"
            pkg.mkdir()
            (pkg / "a.py").write_text("x = 1\n")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

            # 비ASCII 추적 외 파일 생성
            (pkg / "메모.py").write_text("y = 2\n")

            with patch.object(robot_run, "REPO", repo):
                ver = robot_run.code_version()
            # 기대: "<head>+<hash>" 반환. core.quotePath 기본값에서는 FileNotFoundError -> "unknown"으로 실패.
            self.assertIn("+", ver)
            self.assertNotEqual(ver, "unknown")

    def test_real_repo_code_version_does_not_fallback_on_pathspecs(self):
        # 실제 저장소에서 third_party/lerobot 등이 서브모듈이면 CalledProcessError -> "unknown" 반환
        ver = robot_run.code_version()
        self.assertNotEqual(ver, "unknown")


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: 첫 번째 테스트에서 `ver == "unknown"`으로 `assertIn("+", ver)`가 실패하면 `R-04`(1) 확정. 두 번째 테스트에서 실제 저장소의 `code_version()`이 `"unknown"`이거나 `deploy_stamp.json` 값으로 폴백하면 `R-04`(2) 확정.

