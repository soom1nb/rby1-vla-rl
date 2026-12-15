# 통합 기준선 (Step 1)

작성 2026-12-15. 브랜치 이름: X = `origin/feature/resfit-live-evaluation`(051fbb1), Y = `origin/review-fixes`(a6cdec3).

## 1. origin/main과의 관계

| 항목 | 값 |
|---|---|
| origin/main | `fd89cef` (루트 커밋 1개, 작성자 soom1nb) |
| X merge-base(origin/main) | **없음** (공통 이력 없음) |
| Y merge-base(origin/main) | **없음** |
| X·Y 공통 조상 | `a24e451` (`b6a3b07` 위 1커밋) |
| origin/main 트리 vs `b6a3b07` 트리 | **동일** (`eb7ed1a808`). force-push로 루트 커밋 작성자만 바뀜 |
| 로컬 main | `b6a3b07` (origin/main과 갈라짐, 사용 안 함) |

결론 [확인됨]: 두 브랜치는 현재 origin/main 위에 있지 않다. 다만 origin/main의 내용은 두 브랜치의 루트 `b6a3b07`과 같아서 **빠지는 내용은 없다**. 겹치는 커밋은 `a24e451`(학습기 입력 스케일·실패 처리 수정) 하나이며 두 브랜치 모두 포함한다. integration/final은 origin/main에서 만들고 `a24e451`의 변경을 먼저 옮긴 뒤 컴포넌트를 이식한다.

| 브랜치 | origin/main에만 있음 | 브랜치에만 있음 |
|---|---|---|
| X | fd89cef | b6a3b07, a24e451, 051fbb1 |
| Y | fd89cef | b6a3b07, a24e451, ce6a14c, a6cdec3 |

## 2. 변경 범위 (`git diff --stat a24e451 <branch>`)

두 브랜치가 모두 바꾼 파일(충돌 표면): docs/04, 05, 08, 09, 12, 13, `rby1_resfit/README.md`, `configs/robot.yaml`, `configs/safety.yaml`(양쪽 신규), `data/precompute_base_actions.py`, `executor/episode_runner.py`, `executor/run.py`(동일 변경), `executor/session.py`, `rl/replay.py`, `rl/train.py`, `safety/checks.py`(동일 변경), `safety/config.py`(양쪽 신규), `tests/test_integration.py`.

### X
```
 .gitignore                                  |  18 ++++++
 docs/00_project_brief.md                    |  19 +++---
 docs/04_task_spec.md                        |  21 ++++---
 docs/05_data_collection.md                  |  22 +++----
 docs/08_safety.md                           |   8 +--
 docs/09_operations_runbook.md               |  34 +++++------
 docs/10_evaluation_protocol.md              |   6 +-
 docs/12_decisions.md                        |   6 +-
 docs/13_integration.md                      |   6 +-
 docs/14_live_rl.md                          |  54 +++++++++++++++++
 docs/15_evaluation.md                       |  67 +++++++++++++++++++++
 docs/quickstart.md                          |   4 +-
 rby1_resfit/README.md                       |  14 +++--
 rby1_resfit/configs/robot.yaml              |   4 +-
 rby1_resfit/configs/safety.yaml             |  38 ++++++++++++
 rby1_resfit/data/precompute_base_actions.py |  62 ++++++++++++++++----
 rby1_resfit/data/qa_episodes.py             |   9 +++
 rby1_resfit/data/record_with_stages.py      |   2 +
 rby1_resfit/executor/episode_runner.py      | 157 ++++++++++++++++++++++++++++++++++++++++++-------
 rby1_resfit/executor/evaluation.py          | 225 ++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
 rby1_resfit/executor/loop.py                | 478 ++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
 rby1_resfit/executor/operator_keys.py       |  68 +++++++++++++++++++++
 rby1_resfit/executor/run.py                 |   1 -
 rby1_resfit/executor/session.py             |  52 ++++++++++------
 rby1_resfit/executor/stage_detector.py      |  18 +++++-
 rby1_resfit/rl/replay.py                    |   7 ++-
 rby1_resfit/rl/train.py                     |   3 +
 rby1_resfit/robot/live.py                   | 281 +++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
 rby1_resfit/safety/checks.py                |   2 -
 rby1_resfit/safety/config.py                | 136 ++++++++++++++++++++++++++++++++++++++++++
 rby1_resfit/safety/watchdog.py              | 107 +++++++++++++++++++++++++++++++++
 rby1_resfit/tests/test_ab.py                |   2 +-
 rby1_resfit/tests/test_evaluation_flow.py   | 129 ++++++++++++++++++++++++++++++++++++++++
 rby1_resfit/tests/test_filter.py            |   3 +-
 rby1_resfit/tests/test_integration.py       |  11 ++--
 rby1_resfit/tools/ab_assign.py              |   2 +-
 rby1_resfit/tools/episode_logger.py         |  98 +++++++++++++++++++++++++++++++
 rby1_resfit/tools/record_pairs.py           |  86 +++++++++++++++++++++++++++
 rby1_resfit/tools/sample_starts.py          | 176 +++++++++++++++++++++++++++++++++++++++++++++++++++++++
 rby1_resfit/tools/setup_cameras.py          |  44 ++++++++++++++
 40 files changed, 2347 insertions(+), 133 deletions(-)
```

### Y
```
 docs/02_repo_survey.md                      |   4 +-
 docs/03_architecture.md                     |   7 +-
 docs/04_task_spec.md                        |   2 +-
 docs/05_data_collection.md                  |  17 ++-
 docs/07_resfit_rl_design.md                 |  45 +++++---
 docs/08_safety.md                           |  47 +++++---
 docs/09_operations_runbook.md               |  66 +++++++++---
 docs/12_decisions.md                        |  55 +++++++++-
 docs/13_integration.md                      |   6 +-
 docs/worklog.md                             |  24 +++++
 patches/rby1-openpi.patch                   | 374 ++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
 rby1_resfit/README.md                       |  25 ++++-
 rby1_resfit/configs/rl.yaml                 |   5 +
 rby1_resfit/configs/robot.yaml              |   4 +
 rby1_resfit/configs/safety.yaml             |  54 ++++++++++
 rby1_resfit/data/precompute_base_actions.py |  36 +++++--
 rby1_resfit/executor/episode_runner.py      |  11 +-
 rby1_resfit/executor/exchange.py            |  68 ++++++++++++
 rby1_resfit/executor/kinematics.py          |  22 +++-
 rby1_resfit/executor/operator.py            |  98 +++++++++++++++++
 rby1_resfit/executor/rby1_env.py            | 229 +++++++++++++++++++++++++++++++++++++++
 rby1_resfit/executor/robot_run.py           | 869 ++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
 rby1_resfit/executor/run.py                 |   1 -
 rby1_resfit/executor/session.py             |  68 ++++++++----
 rby1_resfit/rl/learner.py                   |  92 +++++++++++++---
 rby1_resfit/rl/learner_service.py           | 138 ++++++++++++++++++++++++
 rby1_resfit/rl/replay.py                    |  39 +++++--
 rby1_resfit/rl/retention.py                 |  50 +++++++++
 rby1_resfit/rl/train.py                     |  41 ++++---
 rby1_resfit/robot/hold_rby1.py              | 108 +++++++++++++++++++
 rby1_resfit/robot/mock_rby1.py              |  67 +++++++++++-
 rby1_resfit/safety/checks.py                |   2 -
 rby1_resfit/safety/config.py                | 192 +++++++++++++++++++++++++++++++++
 rby1_resfit/tests/test_executor.py          | 554 ++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++
 rby1_resfit/tests/test_integration.py       |   3 +-
 rby1_resfit/tests/test_tools.py             | 237 +++++++++++++++++++++++++++++++++++++++++
 rby1_resfit/tools/capture_port_pairs.py     | 237 +++++++++++++++++++++++++++++++++++++++++
 rby1_resfit/tools/pilot_report.py           | 244 ++++++++++++++++++++++++++++++++++++++++++
 38 files changed, 4005 insertions(+), 136 deletions(-)
```

## 3. 테스트 기준선

환경: worktree마다 독립 venv(`.worktrees/{X,Y}/.venv`), Python 3.12.3, torch 2.11.0+cpu, numpy 2.2.6, rby1-sdk 0.10.0, datasets 4.8.5, av 15.1.0, draccus 0.11.6, scipy 1.18.1, pyzmq 27.3.0, grpcio 1.86.1(두 venv 동일, 전체 목록은 `.venv/freeze.txt`).
명령: [개발PC] `cd .worktrees/<X|Y> && ./verify.sh` (unittest discover + `executor.run smoke`).

| 브랜치 | 실행 | 통과 | 실패 | 에러 | 스킵 | smoke | 시간 |
|---|---|---|---|---|---|---|---|
| X | 65 | 65 | 0 | 0 | 0 | 통과, `other_channels_changed: false` | 7.0 s |
| Y | 96 | 96 | 0 | 0 | 0 | 통과, `other_channels_changed: false` | 8.0 s |

테스트 파일별 수

| 파일 | X | Y |
|---|---|---|
| test_ab | 6 | 6 |
| test_async | 5 | 5 |
| test_evaluation_flow | 4 | – |
| test_executor | – | 26 |
| test_filter | 5 | 5 |
| test_integration | 17 | 17 |
| test_pi05_protocol | 1 | 1 |
| test_record_safety | 11 | 11 |
| test_rl | 16 | 16 |
| test_tools | – | 9 |

주의: 두 브랜치 모두 실장비·실제 π0.5 서버·GPU 없이 도는 테스트다. 통과는 mock/오프라인 경로의 정합성만 뜻한다.

## 4. 작업 환경 메모

- 판정 기준 사양: `docs/crossval/GEMINI_CROSSVAL.md`(md5 `752a246b5f961d95cbcc5f69ad4663f6`). 작업 시작 시 이 파일이 잠시 휴지통에 있어 분석 루브릭을 휴지통 사본으로 만들었으나, 사용자가 복원한 파일과 §2·§4가 바이트 단위로 같음을 확인했다.
- 프로젝트 규칙: `~/rb`의 `CLAUDE.md`, `.claude/rules/`, `.claude/settings.json`을 이 클론에 복사하고 경로만 맞췄다(`rby1_sim` 제거, `third_party/lerobot` 추가, `docs/13_integration.md`·`quickstart.md`, 개발 PC 경로 `~/rby1-vla-rl`, `.worktrees/*/` 아래 공식 레포 편집 ask). `.git/info/exclude`로 untracked 유지.
