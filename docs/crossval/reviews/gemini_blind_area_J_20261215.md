---
reviewer: gemini (gemini-4-neon-high, agy)
type: blind
tag: area_J
date: 20261215
inputs: [docs/crossval/CODEMAP.md docs/crossval/reviews/_inputs/rby1_resfit/executor/robot_run.py docs/crossval/reviews/_inputs/rby1_resfit/rl/retention.py docs/crossval/reviews/_inputs/rby1_resfit/tools/deploy_stamp.py docs/crossval/reviews/_inputs/rby1_resfit/README.md docs/crossval/reviews/_inputs/docs/09_operations_runbook.md docs/crossval/reviews/_inputs/verify.sh docs/crossval/reviews/_inputs/rby1_resfit/verify.sh]
---

# Pass 1 교차검증 보고서 — 영역 J: 운영·재현성

## 1. 요약

- **심각도별 개수**: P0 **1건**, P1 **4건**, P2 **5건**, P3 **0건** (총 10건: `[정적 확인]` 7건, `[의심]` 3건)
- **실로봇 RL 진입 가능 여부**: **불가** — 실로봇 진입의 첫 필수 관문인 `dry --real` 단계 완료 시 `StageLog.record()` 호출에서 `TypeError`가 무조건 발생해 단계 통과 기록을 남길 수 없으며(`J-01`), 런북 CLI 예시의 미확장 `~` 경로(`J-04`)와 `code_version()`/설정 기록 누락(`J-02`, `J-03`)으로 단계 강제·실험 재현성이 훼손된다.

---

## 2. 지적 표

| ID | 심각도 | 영역(A~J) | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| J-01 | P0 | J | `rby1_resfit/executor/robot_run.py:174`, `rby1_resfit/executor/robot_run.py:541-542`, `rby1_resfit/executor/robot_run.py:692-695`, `rby1_resfit/executor/robot_run.py:1086-1091` | `dry --real` 완료 시 `TypeError`로 무조건 크래시하여 `base_only` 이후 모든 실로봇 단계 진입이 영구 차단됨 | `run_dry()`가 반환하는 `details`에 `"stage": "dry"` 키가 포함돼 있고(542), `main()`이 `ctx.log.record(stage, ctx.key, passed, run=str(ctx.run), **extra, **details)`로 호출한다(1091). `StageLog.record(self, stage: str, key: dict, passed, **details)`(174)의 위치 인자 `stage`와 `**details`의 `"stage"`가 충돌해 `TypeError: StageLog.record() got multiple values for argument 'stage'`가 발생한다. `--mock`은 `ctx.log is None`이라 1093의 dict 리터럴로 우회되고 `MOCK_PLAN`(954)에도 `dry`가 없어 미검출됐다. 1080에 `status="started", passed=False`만 기록된 채 종료되므로 파이프라인이 중단된다. | `[정적 확인]` | `run_dry()` 반환 dict에서 `"stage"` 키를 제거하고 `ctx.write({"stage": "dry", **details})`로 기록하거나, `StageLog.record(self, stage: str, key: dict, passed, /, **details)`로 위치 전용 인자를 쓰고 `details`에서 `"stage"`를 제외한다. `StageLog`를 포함한 `dry` 완료 경로 단위 테스트를 추가한다. |
| J-02 | P1 | J | `rby1_resfit/executor/robot_run.py:92-94`, `rby1_resfit/executor/robot_run.py:345-357`, `rby1_resfit/executor/robot_run.py:541-550`, `rby1_resfit/executor/robot_run.py:650-652`, `rby1_resfit/executor/robot_run.py:881`, `rby1_resfit/executor/robot_run.py:1075-1091` | `robot.yaml`(`--config`·`task_prompt`·카메라 매핑)과 설정 스냅숏·핵심 실행 메타데이터가 기록/바인딩되지 않아 실험 재현 불가 및 A/B 설정 혼입 가능 | 1) `args.config`(`robot.yaml`) 경로·해시·`task_prompt`가 `stage_key`(92-94), `cycle_log.jsonl`(345-357), `stage_log.jsonl`(1091), A/B `binding`(650-652) 어디에도 기록되지 않는다. 2) `safety.yaml`은 sha256 `digest`만 기록되고 파일 스냅숏이 `<run>/`에 저장되지 않아 추후 `configs/safety.yaml` 수정 시 당시 한계·게이트·리셋 자세를 복원할 수 없다. 3) `cycle_log.jsonl`에 `pi05`/`calibration`/`init`/`catalogue`/`start_tolerance`가 없고 `dry` 기록엔 `code`·`safety`·`seed`가 없으며, `train`/`eval`/`ab`/`full`은 비정상 종료 시 `stage_log.jsonl`에도 남지 않는다(1075, 1086). 4) `stage_ab` `binding`(650-652)에 `code`와 `robot.yaml`이 빠져 코드·프롬프트 변경 후 A/B 재개 시 불일치를 감지하지 못한다. | `[정적 확인]` | 세션 시작 시 `<run>/run_meta.json`(코드 버전, `seed`, CLI 인자, `pi05`, `calibration`, `init`, `catalogue`, `start_tolerance`, `robot.yaml` 해시 및 `task_prompt`)과 `safety.yaml`·`robot.yaml` 스냅숏을 저장한다. `stage_key`와 `stage_ab` `binding`에 `robot.yaml` 해시(최소 `task_prompt`·카메라 설정)를, `stage_ab` `binding`에 `code`를 추가한다. |
| J-03 | P1 | J | `rby1_resfit/executor/robot_run.py:83-89`, `rby1_resfit/tools/deploy_stamp.py:18,29-31,49-52` | `code_version()`과 `deploy_stamp.py`가 `rby1-lerobot`·`third_party/lerobot` 변경 및 git untracked `.py` 내용 수정을 감지하지 못함 | 1) git 경로(85-86)의 `git status --porcelain --untracked-files=all -- rby1_resfit`는 untracked 파일 경로(`?? ...`)만 출력하고 내용은 보지 않으며 `git diff HEAD`도 untracked 파일을 제외하므로, 새 `.py` 파일 내용을 수정해도 `code_version()`이 동일하다. 2) 실행기와 `verify.sh:10`은 `rby1-lerobot/`(로봇·리더암 드라이버, `robot_run.py:870-876`)과 `third_party/lerobot/`을 직접 import하지만, `code_version()`과 `deploy_stamp.py` 모두 `rby1_resfit`만 해시한다. 3) `deploy_stamp.py:49`는 추가된 `*.py`만 스캔해 git 모드(모든 untracked 파일 포함, 예: `rby1_resfit/configs/robot.local.yaml`)와 동작이 불일치한다. | `[정적 확인]` | git 모드에서 untracked 파일 내용의 sha256을 해시 입력에 포함하고, `code_version()`·`deploy_stamp.py` 감시 대상을 `rby1_resfit`, `rby1-lerobot`, `third_party/lerobot/src`로 확장한다. 로컬 YAML 설정(`robot.local.yaml`)은 `rby1_resfit/` 외부 경로에 두도록 런북을 정비한다. |
| J-04 | P1 | J | `docs/09_operations_runbook.md:71-73`, `rby1_resfit/executor/robot_run.py:94,812,1005,1030` | 런북 실로봇 CLI 예시의 큰따옴표 내부 `~` 경로가 bash에서 확장되지 않아 실행 시 `FileNotFoundError` 발생 | `docs/09_operations_runbook.md:71-73`에서 `C="--run $HOME/rb_runs/<run> ... --init ~/rb_runs/<run>/init.pt ..."` 및 `S="--catalogue ~/rb_runs/<run>/train_starts.json ..."`로 큰따옴표 안에 `~`를 썼다. bash는 `"..."` 내부와 `$C`/`$S` 변수 확장 결과에 tilde 확장을 하지 않으며, `robot_run.py`의 `argparse(type=Path)`도 `.expanduser()`를 호출하지 않으므로 `digest(init)`(94)와 `load_catalogue()`(812)가 리터럴 `./~/rb_runs/...`를 열어 실패한다. | `[정적 확인]` | `docs/09_operations_runbook.md:71-73`의 큰따옴표 안 `~`를 모두 `$HOME`으로 수정하고, `robot_run.py`에서 입력 `Path` 인자에 `.expanduser()`를 적용한다. |
| J-05 | P1 | J | `rby1_resfit/README.md:84,90`, `rby1_resfit/executor/robot_run.py:139-142,155-160,1052-1066` | `README.md`의 `mock` 실행 안내가 실제 동작과 모순되어 실로봇 단계 통과를 무효화하거나 재부팅 후 `mock` 증거가 유실됨 | 1) `README.md:84`는 `mock`이 "실장비 단계 기록은 남기지 않는다"고 안내하나, 실제로는 `runs/stage_log.jsonl`에 기록하고(1059-1066) `StageLog.passes()`(155-160)가 같은 코드의 `mock` 재실행 시 `del passed[0:]`로 이미 통과한 `dry`·`base_only`·`zero`를 전부 취소한다. 2) `README.md:90`은 `--run "$(mktemp -d)"`로 `/tmp` 아래에 `stages/mock_*.jsonl`을 저장한다. `StageLog.proven()`(139-142)은 이후 모든 실로봇 단계 진입 시 이 파일의 존재·sha256을 검사하므로 재부팅·`/tmp` 정리 시 `mock` 통과가 깨진다. | `[정적 확인]` | `README.md:84`에 `mock` 재실행 시 이후 단계 통과가 초기화됨을 명시하고, `README.md:90`의 `--run "$(mktemp -d)"`를 `docs/09_operations_runbook.md:70`과 같은 영구 경로(`~/rb_runs/mock`)로 바꾼다. |
| J-06 | P2 | J | `rby1_resfit/rl/retention.py:22-29,39-40` | `keep(latest=0)` 시 전체 체크포인트 보존(정리 무력화), `every<=0` 시 `ZeroDivisionError`, `best_evaluated()`의 비방어적 JSON/키 접근으로 learner 크래시 가능 | 1) `keep()` 40행의 `numbers[-latest:]`는 `latest == 0`일 때 `numbers[0:]`가 되어 모든 체크포인트를 남긴다(`every <= 0`이면 0 나눗셈). 2) `best_evaluated()`는 26행에서 `row.get("valid", 0)`을 쓰면서 27행에서는 `row["success"]`를 직접 참조하고 `json.loads()` 예외 처리가 없다. rsync 도중 깨진 `eval_scores.json`이나 누락 키가 있으면 `KeyError`/`JSONDecodeError`로 크래시한다. (`learner_service.py` 미첨부로 실제 호출 인자·파일명 규약 추가 확인 필요) | `[의심]` | `latest > 0`일 때만 `numbers[-latest:]`를 취하고 `every > 0` 조건을 건다. `best_evaluated()`에서 `JSONDecodeError`/`KeyError`/`TypeError`/`ValueError`를 잡아 손상된 항목·파일에서 크래시하지 않게 한다. |
| J-07 | P2 | J | `rby1_resfit/executor/robot_run.py:600-603,620-622` | `stage_eval`의 `after()`에서 `publish_scores()` 호출 시 `RETRYABLE` 예외 처리가 없어 일시적 rsync 실패로 평가 세션이 중단될 수 있음 | `stage_train`의 `after()`(600-603)는 `ctx.exchange.sync()`의 `RETRYABLE` 오류를 잡아 경고 후 재시도하도록 처리하지만, `stage_eval`의 `after()`(620-622)는 `ctx.exchange.publish_scores(ctx.run, run_id)`를 예외 처리 없이 호출한다. `exchange.py` 미첨부로 내부 예외 억제 여부를 확인하지 못했다. | `[의심]` | `stage_eval`의 `after()`에서도 `RETRYABLE`을 잡아 경고 후 세션을 계속 진행하고 다음 시도 완료 시 재전송되도록 한다. |
| J-08 | P2 | J (및 A) | `rby1_resfit/README.md:3,27,57`, `docs/09_operations_runbook.md:16,22`, `rby1_resfit/executor/robot_run.py:328-329,1005` | 문서의 태스크 순서·키 매핑·CLI 도움말이 §2 확정 사양 및 코드와 불일치 | 1) `README.md:3`이 "오른손으로 커넥터를 집어 왼손에 건넨 뒤"라고 적어 §2 확정 사양(왼손이 먼저 집음 → 오른손이 헤드 파지 → 왼손 재파지·삽입)과 반대다. 2) `docs/09_operations_runbook.md:16`은 운영자 키로 `0`+`2`~`8`(F2~F8)을 안내하나 `robot_run.py:328-329`는 `F8` 수동 입력을 거부한다(`"F8은 안전 정지 전용이다"`). 3) 녹화 종료 키가 `README.md:27`(`e`)과 `docs/09_operations_runbook.md:22`(`→`/`n`)에서 서로 다르다. 4) `robot_run.py:1005` 도움말은 `train.py init`을 적었으나 `README.md:57`은 서브커맨드 없이 `rl.train --demos ...`를 사용한다. | `[정적 확인]` | `README.md:3`을 §2 확정 태스크 순서로 고치고, `docs/09_operations_runbook.md:16`의 수동 실패 코드 범위를 `2`~`7`로 수정하며, `recording_keys.py`·`rl/train.py` 실제 구현에 맞춰 나머지 문서·도움말을 통일한다. |
| J-09 | P2 | J | `verify.sh:4,9-14`, `rby1_resfit/verify.sh:6,15` | `verify.sh`가 심볼릭 링크 경로에서 실패하고 검증 실행이 저장소 추적 파일(`docs/merge/verify_result.md`)을 덮어씀 | 1) `verify.sh:9,12,14`에서 `root = Path.cwd()`를 `.resolve()`하지 않고 `Path(spec.origin).resolve().is_relative_to(root)`를 검사해 심볼릭 링크 워크스페이스에서 무조건 `RuntimeError`가 발생한다. 2) `rby1_resfit/verify.sh:15`가 `--report docs/merge/verify_result.md`로 저장소 내부 파일을 직접 덮어써 작업 트리를 오염시킨다. 3) `verify.sh:4`는 `./env.sh`를 검증하지만 `rby1_resfit/verify.sh:6`이 `PYTHONPATH`를 별도 하드코딩 값으로 덮어써 괴리가 생길 수 있다. | `[정적 확인]` | `verify.sh:9`를 `root = Path.cwd().resolve()`로 수정하고, `rby1_resfit/verify.sh:15`는 기본 출력 경로를 `$work/verify_result.md`로 두되 옵션으로만 저장소 문서를 갱신한다. `PYTHONPATH` 정의는 `env.sh` 단일 출처로 통합한다. |
| J-10 | P2 | J | `rby1_resfit/executor/robot_run.py:414-417,863,869-877,1081-1085` | 세션 종료 시 `StdinKeyListener`·`teleop` 정리 호출 누락 및 영상 인코딩 실패(`video.error`)의 무음 누락 | 1) `build()`에서 `StdinKeyListener.start()`(863, 877)와 `teleop.connect()`(876)를 호출하지만 `listener`는 `Context`에 저장되지 않고 `main()` `finally`(1083-1085)에서도 `stop()`/`disconnect()`를 부르지 않는다(`key_listener.py` 미첨부로 `atexit`/daemon 및 termios 복구 여부 확인 필요). 2) `attempt()`(414-417)에서 녹화 중 `video.error`가 생기고 `video.index`가 비어 있지 않으면 경고나 `video_error` 기록 없이 영상 경로만 빠지고 불완전한 영상 폴더가 남는다. | `[의심]` | `Context`에 `listener`를 저장해 `main()` `finally`에서 `listener.stop()`(및 필요 시 `teleop.disconnect()`)을 호출한다. `video.error is not None`일 때 `record["video_error"]`를 기록하고 운영자에게 경고한다. |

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
| 체크포인트 보존 정책 구현 (`rl/retention.py`) | 부분 확인함 (결함 `J-06`, 호출부 미확인) | `rby1_resfit/rl/retention.py` 전체 정적 읽기 (`latest=3, every=25` 기본값은 §2와 일치, 경계값·JSON 오류 처리 결함 발견). 실제 호출부인 `rl/learner_service.py`와 `eval_scores.json` 생성부 `executor/exchange.py`는 미첨부. |
| 디스크 사용량 관리 | 부분 확인함 (결함 `J-06`, `J-10`, 일부 미확인) | `rl/retention.py`, `executor/robot_run.py` 정적 읽기. 에피소드당 `front.mp4`/`left.mp4` 및 `video.error` 발생 시 깨진 폴더 누적 확인; `run/cache` 정리 여부(`exchange.py`)와 체크포인트·스냅숏 크기/정리 호출(`learner_service.py`)은 미첨부. |
| 실행할 때마다 config·git 해시·시드 기록 여부 | 확인함 (결함 `J-02`, `J-03`) | `rby1_resfit/executor/robot_run.py`, `rby1_resfit/tools/deploy_stamp.py` 전체 정적 읽기. `robot.yaml` 미기록, `safety.yaml` 스냅숏 미저장, `dry`/`stage_log.jsonl`/`ab binding` 누락, `code_version()` untracked 내용 및 `rby1-lerobot` 누락 확인. learner 측 기록(`rl/learner_service.py`, `rl/train.py`)은 미첨부. |
| 문서 CLI 인자와 실제 인자 일치 여부 | 부분 확인함 (결함 `J-04`, `J-05`, `J-08`) | `rby1_resfit/executor/robot_run.py` `parser()`, `tools/deploy_stamp.py`, `rby1_resfit/README.md`, `docs/09_operations_runbook.md` 대조 정적 읽기. `robot_run`·`deploy_stamp` 인자는 전수 대조 완료; `learner_service`, `rl.train`, `executor.run`, `capture_port_pairs`, `calibrate_port`, `precompute_base_actions`는 미첨부. |
| 단계 강제 실행 경로 (`robot_run.py`, `StageLog`) | 확인함 (결함 `J-01`, `J-03`, `J-05`) | `rby1_resfit/executor/robot_run.py` 전체 정적 읽기. `dry --real`의 `TypeError` 크래시(`J-01`) 및 `mock` 재실행·`/tmp` 증거 유실 문제(`J-05`) 확인. |
| 검증 스크립트 (`verify.sh`, `rby1_resfit/verify.sh`) | 확인함 (결함 `J-09`) | 두 스크립트 전체 정적 읽기. `env.sh`, `e2e.py`, 단위 테스트 파일은 미첨부. |

---

## 6. 확인하지 못한 것과 이유

- `rby1_resfit/rl/learner_service.py` (미첨부): `retention.prune()`·`best_evaluated()`가 체크포인트와 actor 스냅숏 양쪽에 실제로 호출되는지, 파일명이 `epNNNNNN.pt`와 일치하는지, learner 측 실행 로그에 `rl.yaml`·git 해시·시드가 남는지, `docs/09_operations_runbook.md:67`의 CLI 인자(`--run`, `--demos`, `--device`)가 실제와 일치하는지 확인하지 못했다.
- `rby1_resfit/executor/exchange.py` (미첨부): `eval_scores.json` 쓰기의 원자성 여부, `publish_scores()`가 `RETRYABLE`을 내부 처리하는지 여부(`J-07`), UPC의 `run/cache` 스냅숏 캐시 정리(디스크 사용량) 여부를 확인하지 못했다.
- `rby1_resfit/data/key_listener.py` (미첨부): `StdinKeyListener`가 `stop()`을 요구하는지, `atexit`나 daemon 스레드로 터미널(termios)을 복구하는지 확인하지 못했다(`J-10`).
- `rby1_resfit/tools/episode_logger.py`, `rby1_resfit/executor/evaluation.py` (미첨부): `video.error` 발생 시 `EpisodeVideo` 상태 및 `BlindSchedule.record()`가 영상 누락·무효 시도(`x`)를 어떻게 처리하는지 확인하지 못했다.
- `rby1_resfit/rl/train.py`, `rby1_resfit/executor/run.py`, `rby1_resfit/tools/capture_port_pairs.py`, `rby1_resfit/tools/calibrate_port.py`, `rby1_resfit/data/precompute_base_actions.py`, `rby1_resfit/data/recording_keys.py` (미첨부): `rby1_resfit/README.md`에 적힌 CLI 인자(특히 `rl.train` vs `train.py init`, `J-08`) 및 녹화 키(`e` vs `→`/`n`)의 실제 구현을 확인하지 못했다.
- `env.sh`, `.gitignore`, `rby1_resfit/configs/*.yaml`, `rby1_resfit/safety/config.py`, `rby1_resfit/executor/session.py`, `rby1_resfit/executor/episode_runner.py` (미첨부): `verify.sh`와 `env.sh` 간 `PYTHONPATH` 일치 여부, `.gitignore`의 `__pycache__`/`robot.local.yaml` 제외 여부, `seed`가 실제 RNG에 적용되는 방식, 및 영역 J 외의 재현 테스트 항목(residual 0 비트 일치, 회전 off, F8/무효 처리, n-step timeout, 체크포인트 재개 loss 일치, `safety.yaml` placeholder 거부, 동기/사전계산 `a_base` 일치)은 해당 파일이 첨부되지 않아 확인하지 못했다.

---

## 7. 재현 테스트 코드

### `J-06` (`rby1_resfit/rl/retention.py`: `keep(latest=0)` 경계값 및 `best_evaluated()` 결함 JSON 처리)

```python
import json
import tempfile
import unittest
from pathlib import Path

from rby1_resfit.rl.retention import best_evaluated, keep


class TestRetentionEdgeCases(unittest.TestCase):
    def test_keep_latest_zero_does_not_keep_everything(self):
        # latest=0이면 최신 보존 0개여야 하므로 every=25에 해당하지 않는 1, 2, 3은 제거되어야 함
        kept = keep([1, 2, 3, 25], latest=0, every=25)
        self.assertEqual(kept, {25})

    def test_best_evaluated_handles_missing_success_key_and_corrupt_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            scores = Path(tmp) / "eval_scores.json"
            # 한 항목에 "success" 키가 빠졌어도 유효한 다른 항목을 정상 선택해야 함
            scores.write_text(json.dumps({
                "ep000001.pt": {"valid": 5},
                "ep000002.pt": {"valid": 4, "success": 3},
            }))
            self.assertEqual(best_evaluated(scores), 2)

            # rsync 중 잘린/손상된 JSON이어도 learner가 크래시하지 않고 None을 반환해야 함
            scores.write_text('{"ep000001.pt": {"valid": 4')
            self.assertIsNone(best_evaluated(scores))


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**:
  - `test_keep_latest_zero_does_not_keep_everything`: 현재 코드는 `numbers[-0:]`가 전체 리스트를 반환해 `kept == {1, 2, 3, 25}`가 되며 `assertEqual`이 실패하면 결함 확인.
  - `test_best_evaluated_handles_missing_success_key_and_corrupt_json`: 현재 코드는 `"success"` 키 누락에서 `KeyError`, 손상된 JSON에서 `json.JSONDecodeError`를 발생시켜 실패하면 결함 확인.

---

### `J-07` (`rby1_resfit/executor/robot_run.py`: `stage_eval`의 `publish_scores()` `RETRYABLE` 미처리)

```python
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from rby1_resfit.executor import robot_run
from rby1_resfit.executor.exchange import RETRYABLE


class _FakeOperator:
    quit = False

    def take(self, name):
        return name == "start"


class _FailingExchange:
    def __init__(self, exc):
        self._exc = exc

    def publish_scores(self, _run, _run_id):
        raise self._exc


class TestStageEvalRetryablePublish(unittest.TestCase):
    def test_transient_publish_scores_error_does_not_crash_eval_session(self):
        exc_cls = RETRYABLE[0] if isinstance(RETRYABLE, tuple) else RETRYABLE
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            ckpt = run / "ep000010.pt"
            ckpt.write_bytes(b"placeholder")
            ctx = SimpleNamespace(
                run=run,
                operator=_FakeOperator(),
                exchange=_FailingExchange(exc_cls("simulated rsync failure")),
                starts=None,
                clock=lambda: 0.0,
                ready_at=None,
                say=lambda _msg: None,
                phase=lambda *_a, **_kw: None,
            )
            fake_record = {"result": "1", "failure_code": "", "max_residual_q": 0.0}
            with (
                mock.patch.object(robot_run, "check_actor", return_value=(None, {})),
                mock.patch("torch.load", return_value={"run_id": "run_1"}),
                mock.patch.object(robot_run, "attempt", return_value=(fake_record, object())),
            ):
                summary = robot_run.stage_eval(ctx, ckpt, attempts=1)
            self.assertEqual(summary["valid"], 1)


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `stage_eval`이 `RETRYABLE` 예외를 잡지 못하고 그대로 전파해 테스트가 예외로 실패하면 결함 확인 (추가로 `Exchange.publish_scores` 자체가 `RETRYABLE`을 전파하는지도 함께 확인 필요).

---

### `J-10` (`rby1_resfit/executor/robot_run.py`: `video.error` 무음 누락 및 `StdinKeyListener` 정리 누락)

```python
import inspect
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from rby1_resfit.data.key_listener import StdinKeyListener
from rby1_resfit.executor import robot_run


class _BrokenVideo:
    def __init__(self, folder):
        self.folder = folder
        self.index = [{"frame": 0}]
        self.error = RuntimeError("ffmpeg write failed")
        self.worker = SimpleNamespace(is_alive=lambda: False)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def evidence(self, _root):
        return {"video_front": "front.mp4"}


class TestVideoErrorAndListenerCleanup(unittest.TestCase):
    def test_video_error_is_recorded_in_cycle_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            written = []
            ctx = SimpleNamespace(
                stage="eval",
                mock=True,
                seed=0,
                count=0,
                key={"code": "abc"},
                safety=SimpleNamespace(digest="deadbeef", limits=None, max_steps=10, rule=None),
                last_end=None,
                ready_at=None,
                tolerance=None,
                model=None,
                port=None,
                infer=None,
                prompt="p",
                device="cpu",
                run=run,
                clock=lambda: 1.0,
                operator=SimpleNamespace(begin=lambda: None),
                env=SimpleNamespace(arm=lambda: None, disarm=lambda: None, stop=lambda: None),
                phase=lambda *_a, **_kw: None,
                say=lambda _msg: None,
                write=written.append,
            )
            spec = robot_run.Spec("base_only", None, run / "eval/base", "000001")
            with (
                mock.patch.object(robot_run, "EpisodeVideo", _BrokenVideo),
                mock.patch.object(robot_run, "run_attempt", return_value=None),
            ):
                record, _ = robot_run.attempt(ctx, spec)
            # 영상 인코딩 오류가 발생하면 cycle_log에 video_error 등 실패 근거가 남아야 함
            self.assertIn("video_error", record)

    def test_robot_run_stops_key_listener_if_stop_exists(self):
        # StdinKeyListener에 명시적 stop/close 메서드가 있는데 robot_run.py가 호출하지 않으면 결함
        cleanup_methods = [m for m in ("stop", "close") if hasattr(StdinKeyListener, m)]
        if cleanup_methods:
            src = inspect.getsource(robot_run)
            called = any(f"listener.{m}(" in src for m in cleanup_methods)
            self.assertTrue(called, f"robot_run.py never calls listener.{cleanup_methods}")


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**:
  - `test_video_error_is_recorded_in_cycle_log`: `record`에 `"video_error"`가 없어 `assertIn`이 실패하면 영상 오류 무음 누락 결함 확인.
  - `test_robot_run_stops_key_listener_if_stop_exists`: `StdinKeyListener`에 `stop()` 또는 `close()`가 정의되어 있는데 `robot_run.py`에서 호출하지 않아 `assertTrue`가 실패하면 정리 누락 결함 확인.

