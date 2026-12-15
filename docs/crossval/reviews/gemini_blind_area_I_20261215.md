---
reviewer: gemini (gemini-4-neon-high, agy)
type: blind
tag: area_I
date: 20261215
inputs: [docs/crossval/CODEMAP.md docs/crossval/reviews/_inputs/rby1_resfit/tools/ab_assign.py docs/crossval/reviews/_inputs/rby1_resfit/executor/evaluation.py docs/crossval/reviews/_inputs/rby1_resfit/tools/sample_starts.py docs/crossval/reviews/_inputs/rby1_resfit/tools/episode_logger.py docs/crossval/reviews/_inputs/rby1_resfit/executor/robot_run.py]
---

## 1. 요약

- **심각도별 개수**: P0 0건 / P1 9건 / P2 5건 / P3 1건 (총 15건)
- **실로봇 RL 진입 가능 여부**: **평가·A/B 단계 진입 보류(조건부 불가)** — 첨부 범위에서 로봇 손상·안전 우회를 직접 유발하는 P0는 없으나, `stage_eval`의 `train` split 강제(I-02), `stage_ab` 운영자 블라인드 누출(I-03), `export_full` 게이트 미발화 시 모순 크래시(I-01), `StartCheck` 비유한 값 크래시(I-06), `zero` 검증의 16D 미포함(I-07) 등 P1 결함을 수정하고 미첨부 모듈(`session.py`, `episode_runner.py`, `stage_detector.py`)에서 `base_only`/`eval` 및 `full` 게이트 동일성을 확인한 뒤 진행해야 한다.

---

## 2. 지적 표

| ID | 심각도 | 영역 | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| I-01 | P1 | I | `rby1_resfit/executor/evaluation.py:174-176`, `rby1_resfit/tools/ab_assign.py:110-121` | `full` 잔차 정책 시행에서 자동 게이트가 미발화(false negative)하거나 마지막 관측에서만 발화한 채 시각적 정렬(`align`) 또는 체결 성공(`insert`, `result="1"`)에 도달하면 `export_full()`이 무조건 크래시하여 `full.csv` 생성이 불가능함 | `evaluation.py:175`는 `alignment_step is None` 또는 `>= steps`이면 `residual_on_step`을 비워 두는데, `ab_assign.py:113-114`는 `result="1"`이면 `align="1"`을 강제하고 `ab_assign.py:120-121`은 `policy=="residual"`·`align=="1"`·`residual_on_step==""` 조합을 `ValueError("Missing residual start")`로 거부함. 어떤 annotation을 넣어도 모순이 발생함 | `[정적 확인]` | `align=="1"`이어도 `residual_on_step` 공란(또는 `"none"`)을 허용해 게이트 미발화율(false negative)을 별도 지표로 집계 |
| I-02 | P1 | I | `rby1_resfit/executor/robot_run.py:812`, `rby1_resfit/executor/robot_run.py:610-626`, `rby1_resfit/executor/robot_run.py:696-700`, `rby1_resfit/executor/robot_run.py:1029-1034` | `stage_eval`이 `--catalogue`로 `split="train"`만 허용해 held-out 평가 시작 자세로 체크포인트를 평가·선정할 수 없고, `stage_base_only`는 `--catalogue` 자체를 받지 못해 동일 시작 자세 비교가 불가함 | `robot_run.py:812`가 `"evaluation" if stage == "ab" else "train"`으로 고정하고 `sample_starts.py:162`는 `("train", "evaluation")`만 지원하므로 `eval`에 held-out 카탈로그를 주면 거부됨. `eval`은 `publish_scores()`(`robot_run.py:622`)로 최고 체크포인트 보존 기준을 만드는데 학습 시작 자세 편향이 발생함. `robot_run.py:1029`·`698`에서 `base_only`는 카탈로그와 `StartCheck`를 지원하지 않음 | `[정적 확인]` | `sample_starts.py`에 검증용 split(또는 `eval`에서 held-out 카탈로그 선택)을 허용하고 `base_only`·`zero`도 `--catalogue`/`--start-tolerance`를 선택적으로 받을 수 있게 통일 |
| I-03 | P1 | I | `rby1_resfit/executor/robot_run.py:348-349`, `rby1_resfit/executor/robot_run.py:407`, `rby1_resfit/executor/robot_run.py:419`, `rby1_resfit/executor/robot_run.py:666-674` | `stage_ab`에서 판정을 직접 입력해 `scores.csv`에 기록하는 운영자에게 정책 정체가 누출될 경로가 3곳 존재함(오류 원문 출력, 시작 지연 비대칭, 평문 `cycle_log.jsonl`) | (1) `evaluation.py:25-29`는 오류 문구가 residual을 노출해 언블라인드할 수 있다고 주석하고 `scores.csv`를 중립화하지만, `robot_run.py:407,419`는 raw `{exc}`·`{record['reason']}`을 운영자 화면에 그대로 출력함. (2) `robot_run.py:667,348-349`는 residual 시행에서만 `r` 입력 직후 `digest(checkpoint)`와 `load_policy()`를 수행해 시작 지연 차이가 생김. (3) `cycle_log.jsonl`(`robot_run.py:345-349,434`)이 `trial`/`label`과 함께 `mode`·`actor_sha256`·`max_residual_q`를 일반 권한 평문으로 기록하며, `scores.csv`는 운영자 판정이 이미 채워진 상태로 판정자에게 전달됨(`robot_run.py:678`) | `[정적 확인]` | `stage=="ab"`에서는 화면 오류·거부 메시지도 중립 문구로 마스킹하고, 체크포인트를 루프 전 미리 로드하거나 base 시행에도 더미 0-actor를 써 시작 지연을 맞추며, 독립 판정자용 빈 `scores.csv` 분리 또는 `cycle_log.jsonl` 권한(`0o600`) 제한 적용 |
| I-04 | P1 | I | `rby1_resfit/executor/robot_run.py:666-670`, `rby1_resfit/executor/robot_run.py:368-389` | `stage_ab`·`stage_full`에서 `base`는 `mode="base_only", checkpoint=None`, `residual`은 `mode="eval", checkpoint=checkpoint`로 분기되어 `session.py`·`episode_runner.py` 내부 실행 경로(게이트·FK/야코비안·스텝 타이밍·안전검사)가 residual 유무 외에 동일한지 미검증됨 | `robot_run.py:667`과 `634`가 정책 유무에 따라 `mode` 문자열과 `checkpoint` 유무를 다르게 전달함. `session.py`·`episode_runner.py`가 미첨부라 `base_only`가 게이트/기구학 계산이나 스텝 페이싱을 생략하는지 확인할 수 없음(다르면 A/B 비교가 왜곡됨) | `[의심]` | 0-초기화 `init.pt`의 `eval`과 `base_only`가 모든 16D 행동·chunk 호출·`alignment_step`에서 비트 단위 일치함을 단위 테스트로 검증하고, 가능하면 A/B의 `base`도 동일 루프에서 0-residual을 합성하도록 경로 단일화 |
| I-05 | P1 | I | `rby1_resfit/executor/robot_run.py:381`, `rby1_resfit/executor/robot_run.py:629-636` | 전체 작업(`stage_full`)이 정렬 전용(`train`/`eval`/`ab`/`base_only`)과 동일한 `ctx.safety.max_steps`를 그대로 사용함 | `robot_run.py:381`이 `spec.full_task`와 무관하게 `max_steps=ctx.safety.max_steps`를 전달함. 6단계 전체 작업은 정렬 전용보다 훨씬 길어 정렬 기준 `max_steps`로는 조기 F7 타임아웃이 나고, 이를 늘리려 `safety.yaml`을 고치면 `safety.digest`가 바뀌어 `dry→base_only→zero` 통과 기록이 전부 무효화됨(`robot_run.py:93,155`). `safety.yaml` 실제 값과 `episode_runner.py` 처리 확인 필요 | `[의심]` | `safety.yaml`에 `full_max_steps`를 별도 필드로 분리하고 `attempt()`에서 `spec.full_task`일 때 이를 사용 |
| I-06 | P1 | I | `rby1_resfit/tools/sample_starts.py:150-153`, `rby1_resfit/executor/robot_run.py:357`, `rby1_resfit/executor/robot_run.py:240`, `rby1_resfit/executor/robot_run.py:403-441` | `StartCheck`에서 `deviation()`이 `NaN`/`Inf`를 반환하면 비유한 값이 `record["start_errors"]`에 먼저 저장되어 `ctx.write()`(`allow_nan=False`)가 미처리 `ValueError`로 세션을 강제 종료함 | `robot_run.py:357`이 `record["start_errors"]`에 `check.errors` 리스트를 참조로 넣고, `sample_starts.py:151`이 `np.isfinite` 검사(`152`)보다 먼저 `self.errors.append(errors.tolist())`를 실행함. 이후 `Rejected`가 `robot_run.py:403`에서 잡힌 뒤 `441→240`의 `json.dumps(..., allow_nan=False)`가 크래시함(ADR-038: 예외 시 세션 유지 위반) | `[정적 확인]` | `sample_starts.py:151-152` 순서를 바꿔 비유한 검사 후 유한 값만 기록(또는 비유한 값을 `None`으로 치환) |
| I-07 | P1 | I | `rby1_resfit/executor/robot_run.py:434`, `rby1_resfit/executor/robot_run.py:118` | `zero` 단계 합격 판정의 `max_residual_q`가 왼팔 `7:14`만 검사해 오른팔(`0:7`)·그리퍼(`14:16`) 변조를 놓침 | `robot_run.py:434`가 `ep.action[:, 7:14] - ep.base[:-1, 7:14]`만 계산해 `118`의 `max_residual_q == 0.0` 판정에 사용함. §2 확정 사양은 보정 0일 때 base와 모든 차원에서 비트 단위 동일을 요구함(`episode_runner.py` 내부 `zero_required` 검사는 미첨부) | `[정적 확인]` | `zero` 검증에서 전체 16차원 `np.array_equal(ep.action, ep.base[:-1])`을 검사하고, 비왼팔 차원 최대 오차(`max_non_left_diff`)도 별도 기록·검증 |
| I-08 | P1 | I | `rby1_resfit/executor/evaluation.py:143-153`, `rby1_resfit/tools/ab_assign.py:223` | `export_full()`이 `cycle_log.jsonl`의 모든 `stage=="full"` 기록을 체크포인트·`safety`·코드 버전 구분 없이 단일 `residual_sync` 그룹으로 합산함 | `evaluation.py:143-152`는 `mock` 여부만 필터링하고 `mode!="base_only"`인 모든 레코드를 `policy="residual"`로 묶음. `BlindSchedule`의 `evaluation_setup.json` 같은 설정 고정이 없어 같은 `--run`에 여러 체크포인트나 설정 변경 전후 기록이 섞여도 경고 없이 하나의 성공률로 집계됨 | `[정적 확인]` | `export_full()`에 체크포인트(`actor_sha256`) 필터를 추가하고, `safety`·`code`·`actor_sha256`이 혼재하면 오류를 내거나 체크포인트별로 분리 집계 |
| I-09 | P1 | I | `rby1_resfit/executor/robot_run.py:650-653`, `rby1_resfit/executor/evaluation.py:115-124` | `stage_ab`의 `evaluation_setup.json` 바인딩에 `code`(`code_version`)와 `prompt`(`task_prompt`)가 누락되어 재개 시 코드·지시문 변경을 감지하지 못함 | `robot_run.py:650-652`의 `binding` 딕셔너리에 `safety`, `calibration`, `pi05`, `init`, `checkpoint`, `max_steps`, `catalogue`, `tolerance`만 들어가고 `ctx.key["code"]`와 `ctx.prompt`가 빠짐(`task_prompt`는 `StageLog`의 `stage_key`에도 없음, `robot_run.py:92-94`) | `[정적 확인]` | `binding`(및 `stage_key`)에 `"code": ctx.key["code"]`와 `"prompt": ctx.prompt` 추가 |
| I-10 | P2 | I | `rby1_resfit/tools/ab_assign.py:55-59`, `rby1_resfit/tools/ab_assign.py:73` | `ab_assign.plan()`이 pair별 실행 순서(`base` 먼저 vs `residual` 먼저)를 균형 배정하지 않아 소표본 실기 A/B에서 순서 효과(커넥터 마모·열 드리프트·운영자 피로)가 편향될 수 있음 | `ab_assign.py:58-59`가 매 pair마다 `blind.sample`로 독립 동전 던지기를 수행함(예: 10~30쌍에서 한쪽 정책이 2번째 순서에 편중될 확률이 높음). 또한 `ab_key.json`은 장면 선택용 `--seed`만 저장하며 `SystemRandom` 배정은 `--seed`로 재현되지 않음(블라인드 보안 의도는 타당하나 문서·스키마 명시 필요) | `[정적 확인]` | `pairs // 2`개 `(base, residual)`과 `pairs - pairs // 2`개 `(residual, base)` 순서 목록을 `blind.shuffle()`로 균형 무작위화하고 라벨(`A`/`B`)만 pair별 무작위화 |
| I-11 | P2 | I | `rby1_resfit/executor/robot_run.py:974-978`, `rby1_resfit/executor/robot_run.py:986-987` | `stage_mock`이 `full`을 `base_only` 모드로만 실행해 잔차 게이트 전환을 전혀 검증하지 않고, `ab`는 `init.pt`(잔차 0)만 쓰며 `attempts==0`이면 공허하게 통과함 | `robot_run.py:974-975`가 `full`에 `--checkpoint`를 주지 않고, `977`이 `ab`에 학습된 스냅숏 대신 `init.pt`를 씀. `986-987`에서 `ab`의 `options`가 `{}`라 `want = details["attempts"]`가 되어 시행 0건이어도 `0 >= 0`이 `True`가 됨 | `[정적 확인]` | `stage_mock`에서 `train` 후 생성된 스냅숏으로 `full --checkpoint`와 `ab --checkpoint`를 실행하고, `ab`의 최소 유효 시행 수(`want = 2`)를 명시 |
| I-12 | P2 | I | `rby1_resfit/executor/robot_run.py:667-668`, `rby1_resfit/executor/robot_run.py:426`, `rby1_resfit/executor/robot_run.py:615,632,649,653,702`, `rby1_resfit/executor/robot_run.py:865,1074-1082` | `stage_ab`가 `--run/ab/trialNNN.npz`를 plan별로 분리하지 않아 복수 A/B 계획 시 덮어쓰기/충돌이 발생하고, `check_actor`/`BlindSchedule` 검증이 실로봇 연결·그리퍼 호밍 이후에 실행됨 | `robot_run.py:667-668`의 저장 경로가 plan 해시 없이 고정(`ctx.run / "ab"` / `trial001.npz`)임. 또한 `main()`(`1074`)의 `build()`가 `robot.connect()`(`865`, 전원·서보·그리퍼 호밍)를 먼저 수행한 뒤 `run_stage()`(`1082`)에서 `check_actor()`·`BlindSchedule()`을 호출해 잘못된 체크포인트·계획서로 로봇을 불필요하게 구동함(`build()` docstring `786` 위반) | `[정적 확인]` | `stage_ab` 에피소드 경로를 `ctx.run / "ab" / schedule.plan[:12]`로 분리하고, `check_actor` 및 읽기 전용 `BlindSchedule` 검증을 `robot.connect()` 이전으로 이동 |
| I-13 | P2 | I | `rby1_resfit/executor/robot_run.py:322-331`, `rby1_resfit/executor/robot_run.py:674-676` | `confirm()` 루프 진입 시 `auto=="success"`여도 `1` 입력이 거부되고, `confirm()` 중 `q`를 누르면 이미 끝난 시행이 경고 없이 `"x"`로 영구 기록됨 | `robot_run.py:326`이 `verdict == "success" and auto != "F7"`로 되어 있어 `auto == "success"`인 채 루프에 들어가면 `1`을 눌러도 `"자동 실패는 성공으로 바꿀 수 없다"`며 거부함. `324-325`는 `quit` 시 `None`을 반환해 `423`→`674`에서 완료된 A/B 시행을 `scores.csv`에 `"x"`로 덮어써 해당 pair를 영구 제외함 | `[정적 확인]` | `326`을 `auto not in ("success", "F7")`로 수정하고, `confirm()` 중에는 명시적 판정(`1`/`0+코드`/`x`)을 먼저 입력받은 뒤 `q` 종료를 반영 |
| I-14 | P2 | I | `rby1_resfit/executor/robot_run.py:620-622` | `stage_eval`의 `after()`가 `publish_scores()`의 일시적 전송 예외(`RETRYABLE`)를 잡지 않아 평가 세션이 중단되며, 매 시행 직후(1회 성공 포함) 점수를 발행해 부분 평가가 최고 스냅숏을 덮어쓸 우려가 있음 | `stage_train`(`600-603`)은 `except RETRYABLE`로 방어하지만 `stage_eval`(`622`)은 무방비 호출함. 또한 10회 평가 중 1회차 직후 `publish_scores()`를 호출하는데, `exchange.py`·`retention.py`가 최소 평가 횟수를 강제하는지 미첨부라 확인 필요 | `[의심]` | `publish_scores()`에 `except RETRYABLE`을 추가하고, 지정 `attempts` 완료 시점에만 발행하거나 `retention` 측에서 최소 시행 수 기준을 강제 |
| I-15 | P3 | I | `rby1_resfit/tools/ab_assign.py:75,220-221`, `rby1_resfit/executor/evaluation.py:45,173,184` | `ab_assign`/`evaluation`의 부차적 호환·견고성 결함 4건: `full.csv` 경로 충돌, `residual_async` 허용, `_publish` 인코딩 누락, `note: null` 크래시 | (1) `ab_assign.py:75`가 `folder/full.csv`를 미리 생성하는데 `evaluation.py:184`가 `"x"` 모드로 쓰므로 같은 경로 지정 시 `FileExistsError` 발생. (2) `ab_assign.py:220-221`이 §2 사양 위반 조합인 `policy="residual", executor="async"`를 허용함. (3) `evaluation.py:45` `NamedTemporaryFile("w")`에 `encoding="utf-8"` 누락 및 예외 시 임시파일 미삭제. (4) `evaluation.py:173`은 JSON에 `"note": null`이 있으면 `TypeError` 발생 | `[정적 확인]` | `ab_assign.full()`에서 `residual`+`async` 거부, `evaluation.py:45`에 `encoding="utf-8"` 및 예외 시 `unlink` 추가, `173`을 `(review.get("note") or "")`로 변경, `plan()`의 빈 `full.csv` 자동 생성 재검토 |

---

## 3. Pass 2 결과

해당 없음.

---

## 4. 사양 재검토

해당 없음.

---

## 5. 커버리지 표

| 체크리스트 항목 | 확인함/못함 | 방법(정적 읽기, 첨부 범위) |
|---|---|---|
| A/B 블라인드 배정과 시드 재현성 | 확인함 (결함 I-03, I-09, I-10, I-12, I-13) | 정적 읽기: `tools/ab_assign.py`, `executor/evaluation.py`, `executor/robot_run.py`, `tools/sample_starts.py`, `tools/episode_logger.py` |
| `base_only`와 `eval`이 residual 유무만 다르고 나머지 실행 경로가 같은가 | 부분 확인 (결함 I-02, I-03, I-04, I-07; 내부 실행 루프 미확인) | 정적 읽기: `executor/robot_run.py`의 `build`, `attempt`, `stage_base_only`, `stage_zero`, `stage_eval`, `stage_ab`, `stage_full` (`session.py`, `episode_runner.py` 미첨부) |
| 실시간 전체 작업(`full`)에서 게이트 전후 전환이 학습 때 조건과 같은가 | 부분 확인 (결함 I-01, I-05, I-08, I-11; 게이트·수집기 내부 미확인) | 정적 읽기: `executor/robot_run.py`, `executor/evaluation.py`, `tools/ab_assign.py`, `tools/sample_starts.py` (`stage_detector.py`, `episode_runner.py`, `precompute_base_actions.py`, `configs/safety.yaml` 미첨부) |
| 영상 증거 기록 및 시작 자세 검증 | 확인함 (결함 I-06; `EpisodeVideo` 기본 동작은 문제 없음) | 정적 읽기: `tools/episode_logger.py`, `tools/sample_starts.py`, `executor/robot_run.py:354-361,414-417` |

---

## 6. 확인하지 못한 것과 이유

다음 파일들이 이번 호출에 첨부되지 않아 정적으로 검증하지 못했다.

1. `rby1_resfit/executor/session.py`, `rby1_resfit/executor/episode_runner.py`:
   - `run_attempt()` / `collect()` 내부에서 `mode="base_only"`와 `mode="eval"`이 chunk 요청 스케줄, 관측 재읽기, 게이트 판정, 기구학(FK/야코비안), 스텝 페이싱, `zero_required` 비트 단위 검증(전체 16D 포함)을 동일하게 수행하는지 확인하지 못함(I-04, I-07 관련).
   - `full_task=True`일 때 `max_steps` 처리 방식 및 `notes["alignment_step"]` 기록 조건(`0-based` 여부, `steps`와의 경계)을 확인하지 못함(I-01, I-05 관련).
   - `collect()`가 `operator.verdict`를 소비하는지 엿보기만 하는지(I-13 `confirm()` 경로), 그리고 예외·`not_started` 시 `video(obs, steps)` 호출 시점을 확인하지 못함.
2. `rby1_resfit/executor/stage_detector.py`, `rby1_resfit/data/precompute_base_actions.py`, `rby1_resfit/rl/replay.py`:
   - 실시간 전체 작업(`full_task=True`, `require_regrasp=True`)의 게이트 히스테리시스·재파지 상태 머신 조건이 시연 사전계산(`precompute_base_actions.py`), 시작 자세 추출(`sample_starts.py`), 온라인 학습(`train`)의 게이트 조건과 정확히 일치하는지 확인하지 못함.
3. `rby1_resfit/executor/exchange.py`, `rby1_resfit/rl/retention.py`:
   - `stage_eval`의 `publish_scores()`가 1회차 부분 평가만으로 최고 스냅숏을 교체할 수 있는지, `exchange.latest()`가 원격 learner에서 최신 스냅숏을 먼저 동기화하는지 확인하지 못함(I-14 관련).
4. `rby1_resfit/configs/safety.yaml`, `rby1_resfit/safety/config.py`:
   - 실제 `max_steps` 값과 `full_task`용 별도 상한 존재 여부(I-05 관련), `stages` 통과 기준 구조를 확인하지 못함.
5. `rby1_resfit/executor/operator.py`, `rby1_resfit/data/key_listener.py`, `rby1_resfit/executor/rby1_env.py`:
   - `Operator(full_task=False)`가 `F0`/`F1` 입력을 실제로 차단하는지(차단하지 않으면 `stage_ab`에서 `ab._validate`가 `cycle_log.jsonl` 기록 후 크래시함), 그리고 종료 시 `StdinKeyListener` 터미널 복원 및 `teleop` 정리 여부를 확인하지 못함.
6. `rby1_resfit/rl/learner.py`:
   - `agent.actor[-1]`이 출력층인지(I-07 / `check_actor(..., zero=True)` 관련), 그리고 `compose_action()`에서 회전 플래그 off 시 회전 성분이 정확히 0이며 왼팔 외 차원이 불변인지 확인하지 못함.

---

## 7. 재현 테스트 코드

### I-04: `base_only`와 0-residual `eval`의 실행 경로 및 16D 출력 동일성 검증

```python
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from rby1_resfit.executor.kinematics import ModelM, Port
from rby1_resfit.executor.operator import Operator
from rby1_resfit.executor.rby1_env import Rby1Env
from rby1_resfit.executor.robot_run import (
    MOCK_PROMPT,
    MockDriver,
    MockFullPi05,
    MockPi05,
    mock_setup,
)
from rby1_resfit.executor.session import run_attempt
from rby1_resfit.robot.mock_rby1 import mock_robot
from rby1_resfit.safety.config import load_safety


class TestI04BaseVsEvalPathEquivalence(unittest.TestCase):
    def _run_once(self, files, *, mode, checkpoint, full_task, steps):
        safety = load_safety(Path(files["safety.yaml"]))
        port = Port.load(Path(files["port.npz"]))
        model = ModelM()
        robot = mock_robot(safety.hold.hold_time)
        operator = Operator(full_task=full_task, say=lambda _: None)
        infer = MockFullPi05() if full_task else MockPi05()
        driver = MockDriver(
            operator,
            verdicts=("1",),
            steps=steps,
            on_attempt=getattr(infer, "begin", None),
        )
        env = Rby1Env(
            robot,
            operator,
            mock=True,
            allow_real=False,
            commands=True,
            sleep=driver.tick,
            say=lambda _: None,
        )
        fk_calls = 0
        orig_fk = model.fk

        def counting_fk(q):
            nonlocal fk_calls
            fk_calls += 1
            return orig_fk(q)

        operator.begin()
        driver.notify("attempt")
        notes = {}
        with patch.object(model, "fk", side_effect=counting_fk):
            ep = run_attempt(
                env,
                model,
                port,
                safety.limits,
                infer,
                MOCK_PROMPT,
                checkpoint=checkpoint,
                output=None,
                seed=[0, 1],
                mode=mode,
                real=False,
                device="cpu",
                max_steps=safety.max_steps,
                rule=safety.rule,
                episode_id=f"{mode}_{full_task}",
                full_task=full_task,
                zero_required=False,
                notes=notes,
            )
        return ep, notes, fk_calls

    def test_align_and_full_base_only_matches_zero_eval(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = mock_setup(Path(tmp) / "setup")
            init_pt = Path(files["init.pt"])

            for full_task, steps in ((False, 10), (True, 25)):
                ep_base, notes_base, fk_base = self._run_once(
                    files, mode="base_only", checkpoint=None, full_task=full_task, steps=steps
                )
                ep_eval, notes_eval, fk_eval = self._run_once(
                    files, mode="eval", checkpoint=init_pt, full_task=full_task, steps=steps
                )
                self.assertIsNotNone(ep_base)
                self.assertIsNotNone(ep_eval)
                # 모든 16차원(오른팔 0:7, 왼팔 7:14, 그리퍼 14:16)에서 비트 단위 일치해야 함
                self.assertTrue(
                    np.array_equal(ep_base.action, ep_eval.action),
                    f"full_task={full_task}: max diff={np.max(np.abs(ep_base.action - ep_eval.action))}",
                )
                self.assertTrue(np.array_equal(ep_base.base, ep_eval.base))
                # 게이트 전환 시점과 기구학 호출 경로가 같아야 함
                self.assertEqual(
                    notes_base.get("alignment_step"),
                    notes_eval.get("alignment_step"),
                    f"full_task={full_task}: alignment_step mismatch",
                )
                self.assertEqual(
                    fk_base,
                    fk_eval,
                    f"full_task={full_task}: fk calls differ ({fk_base} vs {fk_eval})",
                )


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `assertTrue(np.array_equal(ep_base.action, ep_eval.action))`이 실패하면 0-residual `eval`이 `base_only`와 다른 16D 명령을 내는 결함이다. `assertEqual(notes_base.get("alignment_step"), notes_eval.get("alignment_step"))` 또는 `assertEqual(fk_base, fk_eval)`이 실패하면 `base_only`와 `eval`의 게이트/기구학 실행 경로가 달라 A/B 비교 공정성이 깨진 결함이다.

---

### I-05: `stage_full`의 `max_steps` 공유로 인한 전체 작업 조기 F7 타임아웃 검증

```python
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import yaml

from rby1_resfit.executor.kinematics import ModelM, Port
from rby1_resfit.executor.operator import Operator
from rby1_resfit.executor.rby1_env import Rby1Env
from rby1_resfit.executor.robot_run import (
    MOCK_PROMPT,
    Context,
    MockDriver,
    MockFullPi05,
    Spec,
    attempt,
    mock_setup,
)
from rby1_resfit.robot.mock_rby1 import mock_robot
from rby1_resfit.safety.config import DEFAULT as SAFETY_YAML
from rby1_resfit.safety.config import load_safety


class TestI05FullTaskMaxSteps(unittest.TestCase):
    def test_safety_yaml_has_separate_full_max_steps_or_attempt_scales_it(self):
        raw = yaml.safe_load(Path(SAFETY_YAML).read_text())
        self.assertIn(
            "full_max_steps",
            raw,
            "safety.yaml defines only a single max_steps shared by alignment-only and full_task",
        )

    def test_full_task_does_not_truncate_at_alignment_max_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            files = mock_setup(root / "setup")
            safety = load_safety(Path(files["safety.yaml"]))
            # 정렬 전용 기준의 짧은 max_steps=12 설정; 전체 작업(handover hold=6 -> 12스텝 이후 정렬)은 이를 초과
            short_safety = replace(safety, max_steps=12)
            port = Port.load(Path(files["port.npz"]))
            model = ModelM()
            robot = mock_robot(short_safety.hold.hold_time)
            operator = Operator(full_task=True, say=lambda _: None)
            infer = MockFullPi05(hold=6)
            driver = MockDriver(
                operator,
                verdicts=("1",),
                steps=25,
                confirm_keys="07",
                on_attempt=infer.begin,
            )
            env = Rby1Env(
                robot,
                operator,
                mock=True,
                allow_real=False,
                commands=True,
                sleep=driver.tick,
                phase=driver.notify,
                say=lambda _: None,
            )
            run = root / "run"
            run.mkdir()
            ctx = Context(
                env,
                operator,
                model,
                port,
                short_safety,
                infer,
                MOCK_PROMPT,
                run,
                {"code": "test"},
                None,
                True,
                stage="full",
                tick=driver.tick,
                notify=driver.notify,
                say=lambda _: None,
            )
            spec = Spec("base_only", None, run / "full/base", "000001", full_task=True)
            record, ep = attempt(ctx, spec)
            self.assertIsNotNone(ep)
            # full_task가 정렬 전용 max_steps(12)에 잘려 F7로 끝나면 결함
            self.assertNotEqual(
                record.get("failure_code"),
                "F7",
                f"full_task prematurely timed out at alignment max_steps={short_safety.max_steps}",
            )


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `test_safety_yaml_has_separate_full_max_steps_or_attempt_scales_it`에서 `assertIn("full_max_steps", raw)`가 실패하고, `test_full_task_does_not_truncate_at_alignment_max_steps`에서 `record["failure_code"] == "F7"`로 `assertNotEqual`이 실패하면 전체 작업이 정렬 전용 `max_steps`에 강제 절단되는 결함이 재현된다.

---

### I-14: `stage_eval`의 `publish_scores()` 일시 오류 크래시 및 1회차 부분 점수 발행 검증

```python
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from rby1_resfit.executor.exchange import RETRYABLE, Exchange
from rby1_resfit.executor.robot_run import build, mock_setup, parser, stage_eval


class TestI14StageEvalPublishScores(unittest.TestCase):
    def _make_ctx(self, tmp_path, *, verdicts="1,05,05,05", attempts=4):
        files = mock_setup(tmp_path / "setup")
        argv = [
            "eval",
            "--mock",
            "--run",
            str(tmp_path / "eval_run"),
            "--calibration",
            files["port.npz"],
            "--safety",
            files["safety.yaml"],
            "--init",
            files["init.pt"],
            "--checkpoint",
            files["init.pt"],
            "--learner",
            files["learner"],
            "--attempts",
            str(attempts),
            "--mock-verdicts",
            verdicts,
        ]
        args = parser().parse_args(argv)
        args.say = lambda _: None
        ctx = build(args, "eval")
        return ctx, Path(files["init.pt"]), Path(files["learner"])

    def test_stage_eval_survives_retryable_publish_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, ckpt, _ = self._make_ctx(Path(tmp), attempts=2)
            # publish_scores가 일시적 rsync/네트워크 오류(RETRYABLE)를 던져도 평가 세션이 죽지 않아야 함
            exc_type = RETRYABLE[0] if isinstance(RETRYABLE, tuple) else RETRYABLE
            ctx.exchange.publish_scores = MagicMock(side_effect=exc_type("transient network error"))
            try:
                summary = stage_eval(ctx, ckpt, attempts=2)
            finally:
                ctx.env.stop()
            self.assertEqual(summary["valid"], 2)

    def test_stage_eval_does_not_publish_partial_first_attempt_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx, ckpt, _ = self._make_ctx(Path(tmp), verdicts="1,05,05,05", attempts=4)
            seen_counts = []
            orig_publish = Exchange.publish_scores

            def spy_publish(run_dir, run_id):
                lines = [
                    l
                    for l in (Path(run_dir) / "cycle_log.jsonl").read_text().splitlines()
                    if l.strip()
                ]
                seen_counts.append(len(lines))
                return orig_publish(ctx.exchange, run_dir, run_id)

            ctx.exchange.publish_scores = spy_publish
            try:
                stage_eval(ctx, ckpt, attempts=4)
            finally:
                ctx.env.stop()
            # 4회 평가 중 1회차 직후 부분 점수(1/1=100%)가 발행되면 안 됨
            self.assertFalse(
                any(c < 4 for c in seen_counts),
                f"publish_scores called mid-eval with partial attempt counts: {seen_counts}",
            )


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**:
  1. `test_stage_eval_survives_retryable_publish_error`가 `RETRYABLE` 예외로 크래시하면 `stage_eval`이 전송 오류를 방어하지 못하는 결함이 재현된다.
  2. `test_stage_eval_does_not_publish_partial_first_attempt_score`에서 `seen_counts`가 `[1, 2, 3, 4]`처럼 `4` 미만 시점에 발행되어 `assertFalse`가 실패하면(그리고 `learner` 폴더의 점수/retention 로직이 1회차 `1/1` 점수를 유효한 최고 점수로 채택한다면) 부분 평가 오염 결함이 확인된다.

