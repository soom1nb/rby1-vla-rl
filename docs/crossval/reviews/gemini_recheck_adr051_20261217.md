---
reviewer: gemini (gemini-4-neon-high, agy)
type: recheck
tag: adr051
date: 20261217
inputs: [docs/crossval/reviews/_inputs_adr051/code.diff docs/crossval/reviews/_inputs_adr051/tests.diff docs/crossval/reviews/_inputs_adr051/rby1_resfit/data/record_with_stages.py docs/crossval/reviews/_inputs_adr051/rby1_resfit/executor/rby1_env.py docs/crossval/reviews/_inputs_adr051/ref/lerobot_record.txt docs/crossval/reviews/_inputs_adr051/ref/lerobot_dataset_config.txt docs/crossval/reviews/_inputs_adr051/ref/lerobot_push_download.txt docs/crossval/reviews/_inputs_adr051/ref/lerobot_edit_merge.txt docs/crossval/reviews/_inputs_adr051/ref/lerobot_realsense.txt docs/crossval/reviews/_inputs_adr051/ref/rby1_plugin_observation.txt docs/crossval/reviews/_inputs_adr051/ref/rby1_config_fields.txt]
---

## §1 결론

**보류 (수정 및 최소 단위 테스트 실행 후 푸시 권장)** — 심각도 P0 결함은 없으나, (1) `validate_timing` 삭제 및 `timing_warning`의 신규 키 `dt_max_ms` 참조에 대응하는 테스트 수정/실행이 없어 테스트 깨짐 또는 `KeyError`로 인한 에피소드 조용한 제외 위험이 있고(`U-01`), (2) `--dataset.root` 지정 시 공식 `lerobot-record`와 다른 경로 생성(`U-03`), 외부 `meta_dir`/구 레이아웃 이어 녹화 시 `resfit_meta/` 누락 업로드(`U-04`), `SAFETY_FIELD`의 EE 시간·점프 임계값 누락(`U-02`)이 확인되었다.

---

## §2 지적 표

| ID | 심각도 | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|
| U-01 | P1 | `rby1_resfit/data/validate_samples.py:57-66`, `rby1_resfit/data/qa_episodes.py:218,227` | (a) `validate_timing`을 삭제(`timing_warning`으로 변경)했으나 `tests.diff`에 관련 테스트 변경이 없다. 기존 테스트에 `validate_timing` import나 주기 초과 제외 단언이 남아 있으면 실패한다. (b) `timing_warning`이 새로 참조하는 `report['dt_max_ms']` 키가 `timing()` 반환값에 없으면 `qa_episodes.py:227`이 `KeyError`를 잡아 경고 채택 대신 에피소드를 **조용히 제외**한다. | `validate_samples.py:64`에서 `report['dt_max_ms']` 참조, `qa_episodes.py:227`에서 `KeyError` catch. `timing()` 구현과 `test_filter.py` 나머지·기타 테스트 파일은 미첨부이며 테스트 미실행 상태. | `[의심]` | 전체 단위 테스트(`push_to_hub` 네트워크 차단 환경)를 실행해 `validate_timing` 잔존 참조와 `dt_max_ms` 키 존재를 확인하고, `review_episodes`의 `timing_warning` 채택 테스트를 추가한다. |
| U-02 | P1 | `rby1_resfit/data/record_with_stages.py:45,184-187` | `SAFETY_FIELD` 정규식이 `config_rby1.py`의 시간·안전 임계 필드를 누락한다: `ee_dt`(Cartesian `minimum_time` 기준 주기), `ee_hold_time`(유지 시간 한계), `ee_reset_position_threshold`/`ee_reset_rotation_threshold`(급격한 점프 추종 방지 임계), `action_mode`(joint→Cartesian impedance 전환). 또한 `robot.config_path`가 `split_args:84`와 `SAFETY_FIELD`를 모두 통과하므로 `draccus`가 하위 `config_path`를 해석할 경우 YAML로 우회 가능. | `ref/rby1_config_fields.txt:133,216-229`의 필드명이 `(limit\|stiffness\|damping\|impedance\|min_time\|ramp)`에 매칭되지 않음. `split_args:84`는 `robot.config_path` 허용. | `[정적 확인]` (필드 누락) / `[의심]` (`robot.config_path` 우회) | `SAFETY_FIELD`를 유지한다면 `ee_dt`, `ee_hold_time`, `threshold`, `action_mode`, `config_path`를 차단 목록에 포함(또는 명시적 allowlist로 전환)하고, 사용자 요청 없이 추가된 기능인 만큼 필요성을 재검토한다. |
| U-03 | P1 | `rby1_resfit/data/record_with_stages.py:512-516` | 새 녹화(`resume=False`, `no_stamp=False`)에서 `--dataset.root`를 지정하면 로컬 폴더명에도 `_YYYYMMDD_HHMMSS`를 강제로 붙여 공식 `lerobot-record`와 동작이 달라진다. 또한 `--dataset.root=.` 지정 시 현재 디렉터리가 아니라 상위 디렉터리에 형제 폴더(`../<cwd>_<stamp>`)를 생성한다. | 공식 `ref/lerobot_dataset_config.txt:78-89`·`ref/lerobot_record.txt:462-466`는 `stamp_repo_id()`로 `repo_id`만 변경하고 `cfg.dataset.root`는 변경하지 않음. 반면 `record_with_stages.py:515`는 명시적 `dataset.root`에도 `prefix.with_name(prefix.name + stamp)` 적용. | `[정적 확인]` | 공식과 동일하게 맞추려면 `--dataset.root`가 `None`일 때만 스탬프 경로(`HF_LEROBOT_HOME / dataset.repo_id`)를 쓰고 명시된 `--dataset.root`는 그대로 둔다(기존 `e2e.py:224`·`test_record_safety.py:125,436` 의도라면 공식과의 차이로 명시). |
| U-04 | P1 | `rby1_resfit/data/record_with_stages.py:517-525,569-572` | `--stage.meta_dir`를 `root` 외부로 지정하거나, 구 레이아웃(`DIR_resfit_meta`) 세션을 `--resume=true`로 이어 녹화하면 `meta_dir`가 `root` 밖에 위치한다. 기본 `push_to_hub=True`로 `LeRobotDataset.push_to_hub()`가 실행되면 `self.root`만 올라가 `resfit_meta/`가 누락되는데도 572줄은 `(resfit_meta/ 포함)`으로 잘못 안내한다. | `ref/lerobot_push_download.txt:680`은 `folder_path=self.root`만 업로드. `record_with_stages.py:517,525`는 `meta_dir != root / RESFIT_META`를 허용하면서 `572`에서 무조건 포함 문구 출력. | `[정적 확인]` | `dataset.push_to_hub`가 켜져 있고 `meta_dir != root / RESFIT_META`이면 업로드를 거부하거나 명확한 경고를 출력하고, 구 레이아웃 이어 녹화 시 `resfit_meta/` 이동을 안내한다. |
| U-05 | P2 | `rby1_resfit/data/record_with_stages.py:517,541`, `rby1_resfit/data/merge_sessions.py:92-98`, `rby1_resfit/data/edit_stage_meta.py:72-82` | (a) ADR-051 이전 세션(기존 87개 시연 등)을 `--resume=true`로 이어 녹화하거나 `unify_task` 후 올리면 기존 `episode_*.json`의 로컬 절대경로 `dataset_root`가 정화되지 않은 채 공개(개인 계정 기본값) 업로드된다. (b) `edit_stage_meta`의 자유 텍스트 `note`도 경고 없이 그대로 업로드된다. (c) `merge_sessions.py:92,98`에서 `--output .` 또는 `--sources .` 전달 시 `Path(".").name == ""`이 되어 `dataset_root`/`source_dataset_root`가 빈 문자열이 된다. | `record_with_stages.py`는 신규 에피소드만 `root.name` 기록, `unify_task.py:92`는 `meta_copy`를 그대로 복사. `merge_sessions.py:92,98`은 `.resolve()` 없이 `.name` 호출. | `[정적 확인]` | `merge_sessions.py`에서 `Path(...).resolve().name` 사용. 기존 세션 업로드 전 `dataset_root`/`source_dataset_root` basename 정화 유틸 또는 경고 추가, `edit_stage_meta --note`에 Hub 공개 안내 추가. |
| U-06 | P2 | `rby1_resfit/data/record_with_stages.py:217-218,510-514` | `--mock`에서 실전/파일럿 데이터셋 보호 검사가 우회 가능하다: `--mock --dataset.repo_id=<실전repo_id>_20261217_120000 --dataset.root=/tmp/other` (특히 `--dataset.no_stamp=true` 병행) 시 217줄은 스탬프 미제거 원문 비교로 통과하고 513줄은 `prefix.name`만 비교해 통과한다. 기본 `push_to_hub=True`로 실전 세션 이름의 Hub 저장소에 모의 데이터가 올라갈 수 있다. | `validate_options:217`은 `STAMP.sub` 미적용, `main:513`은 `prefix.name`만 검사하고 `repo_id`(510줄)는 재검사하지 않음. | `[정적 확인]` | `validate_options:217`에서 `STAMP.sub("", repo_id)` 기준으로 실전/파일럿 `repo_id`와 비교한다. |
| U-07 | P2 | `rby1_resfit/data/merge_sessions.py:16,111,115-120` | `merge_sessions --push_to_hub OWNER/NAME`은 `lerobot-edit-dataset`의 boolean 플래그(`--push_to_hub true`)와 CLI 형식이 다른데 값 검증이 없다. 사용자가 문서 16줄이나 공식 습관대로 `--push_to_hub true`를 입력하면 병합 완료 후 `LeRobotDataset("true", ...).push_to_hub()`를 호출해 실패한다. 또한 이 옵션의 단위 테스트가 없다. | `merge_sessions.py:16` 주석이 `--push_to_hub true`를 언급하지만 `111`은 `metavar="OWNER/NAME"` 문자열 인자이며 형식 검증 부재. `tests.diff`에 관련 테스트 없음. | `[정적 확인]` | `merge()` 실행 전에 `args.push_to_hub`를 `OWNER/NAME` 정규식으로 검증(또는 `--push_to_hub` boolean + 별도 Hub ID 인자로 분리)하고 mock 테스트를 추가한다. |
| U-08 | P2 | `rby1_resfit/tests/test_record_safety.py:57-62` | 새로 추가된 `mock_argv = ["--mock"] + argv[1:] + [field]`는 `argv`의 `--dataset.repo_id`를 그대로 사용한다. `argv` 정의(1~47줄)가 미첨부이나, 만약 `argv`가 `self.cfg["dataset"]["repo_id"]` 또는 `pilot_repo_id`를 쓰고 있다면 `record_with_stages.py:217`이 `SystemExit`를 발생시켜 테스트가 실패한다. | `test_record_safety.py:61-62`에서 `--dataset.repo_id`를 치환하지 않고 `validate_options` 호출. | `[의심]` | `argv`의 `repo_id`가 프로덕션/파일럿 ID인지 확인하고, 맞다면 `mock_argv`에 별도 모의 `repo_id`를 지정한다. |
| U-09 | P3 | `rby1_resfit/robot/camera_stamps.py:34-44`, `third_party/lerobot/src/lerobot/cameras/realsense/camera_realsense.py:745-750` | `camera_realsense.py` 원본 복원 과정에서 `_stop_read_thread()`의 `self.last_color_read = None`이 제거되어, 카메라 연결 해제 후에도 마지막 프레임 배열 참조가 인스턴스에 남는다. (단, `rby1_env._camera_time`의 `pair[0] is not raw.get(name)` 검사가 오래된 타임스탬프 오용은 막는다.) | `code.diff` `camera_realsense.py:747` 삭제. | `[정적 확인]` | `HoldRby1.disconnect()`에서 카메라별 `last_color_read = None` 정리(선택). |

---

## §3 1~7 항목별 판정

| 항목 | 판정 | 근거 |
|---|---|---|
| 1. 공식 동작과의 차이 (`stamp_repo_id`, `no_stamp=True`) | **문제 있음** | • **새 녹화 (`--dataset.root` 미지정, `no_stamp=false`)**: (a) 로컬 폴더 `HF_LEROBOT_HOME/<owner>/<name>_<stamp>`, (b) `LeRobotDataset.create`, (c) `push_to_hub` 목적지 모두 공식과 동일(`record_with_stages.py:505-516`, `ref/lerobot_record.txt:462-478`).<br>• **이어 녹화 (`resume=true`)**: `stamp=""` 유지, (a)(b)(c) 모두 공식과 동일(단, 구 `DIR_resfit_meta` 레이아웃은 `push_to_hub` 시 메타 누락 — `U-04`).<br>• **`--dataset.no_stamp=true`**: `stamp=""` 유지, (a)(b)(c) 모두 공식과 동일.<br>• **`--dataset.root` 지정 + 새 녹화 (`no_stamp=false`)**: **(a)(b) 다름, (c) 동일.** 공식은 `repo_id`만 스탬프하고 `root`는 지정값 그대로 쓰지만, 래퍼는 `root` 폴더명에도 `_<stamp>`를 붙인다(`U-03`). |
| 2. 업로드 안전 (테스트·e2e 미차단 업로드, `resfit_meta/` 개인정보/절대경로) | **문제 있음** (일부 확인 못함) | • **첨부된 테스트·e2e**: `e2e.py:218`(item1)과 `test_record_safety.py:277`에 `--dataset.push_to_hub=false` 추가, `test_record_safety.py:238`은 `LeRobotDataset.push_to_hub` 패치, `113`·`416`은 `lr.record` 패치로 첨부 범위 내 실업로드 경로 없음. 단, 미첨부 테스트 파일·`e2e.py` 다른 구간은 확인 못함.<br>• **모의 업로드 우회**: `U-06` 경로로 실전 스탬프 ID에 모의 데이터 푸시 가능.<br>• **`resfit_meta/` 경로/개인정보**: 신규 녹화(`record_with_stages.py:541`)와 `merge_sessions.py:92-98`은 폴더명만 기록하나, 구 세션 이어 녹화/`unify_task` 및 자유 텍스트 `note`를 통해 로컬 절대경로·개인정보가 공개 업로드될 수 있음(`U-05`). |
| 3. `camera_stamps.py` | **문제 없음** (세부 초기화 1건 미확인) | • `ref/lerobot_realsense.txt:818`의 `async_read`가 `self._async_read(timeout_ms=timeout_ms)`를 호출하므로 인스턴스 속성 `MethodType(_async_read, camera)`가 정상 호출됨.<br>• `camera_stamps.py:19-31`은 `frame_lock` 안에서 `frame`과 `latest_timestamp`를 함께 `last_color_read`에 저장하며 원본 `771-789`와 의미가 동일함(유일한 차이는 `TimeoutError` 메시지 문구 축약).<br>• `ref/rby1_plugin_observation.txt:585`가 `cam.async_read()` 반환 객체를 복사 없이 `obs[cam_key]`에 넣으므로 `rby1_env.py:120`의 `pair[0] is raw[name]` 동일성 검사가 성립함.<br>• `HoldRby1.__init__`(`hold_rby1.py:88`)에서만 호출되고 `camera_realsense.py`는 원본 복원되어 녹화 프로세스에 영향 없음. (단, `RealSenseCamera.__init__` 1~151줄·`RecordingRby1` 미첨부로 `HoldRby1.__init__` 시점에 `thread`/`frame_lock` 존재 여부는 미확인.) |
| 4. `SAFETY_FIELD` | **문제 있음** | • `config_rby1.py` 89~252줄 중 무관한 필드를 잘못 막는 경우는 없음.<br>• 그러나 `ee_dt`, `ee_hold_time`, `ee_reset_position_threshold`, `ee_reset_rotation_threshold`, `action_mode`를 빠뜨림(`U-02`).<br>• `split_args:75-85`가 공백 구분 인자(`--robot.x 1`)를 `--robot.x=1`로 정규화하고 `ALIASES`는 `dataset.vcodec`뿐이므로 공백 인자·별칭 우회는 불가. 단, `--robot.config_path=...`는 필터를 통과해 `draccus` 동작에 따라 우회 가능성 있음(`U-02`). (253줄 이후 필드는 미첨부.) |
| 5. QA 완화의 부작용 | **문제 있음** (기능 로직은 문제 없음, `dt_max_ms`·테스트 정합 의심) | • `q` 허용: `qa_episodes.py:64`가 `outcome == "success"`와 `success is True`를 먼저 강제하고 `edit_stage_meta.py:55-56`이 `timeout` 재판정을 차단하므로, 미판정·실패·시간 초과가 성공으로 통과하는 경로는 없음.<br>• `validate_samples`: `qa_episodes.py:217-222`와 `pilot_report.py:66`에서 `validate_samples(meta, z)`와 팔 위치-sidecar `allclose` 정합 검사가 그대로 유지됨.<br>• 단, `timing_warning`의 `report['dt_max_ms']` 키 존재 여부와 `validate_timing` 삭제에 따른 기존 테스트 영향이 미검증(`U-01`). |
| 6. 테스트 diff의 정합 | **문제 있음** (`U-08` 및 미수정 테스트 의심) | • `test_filter.py:200`, `test_record_safety.py:113-145,231-269,275-295,414-439,615-635`의 바뀐 단언(기본 `push_to_hub=True`/`private=None`, 스탬프 ID, `push.call_args.kwargs == {"tags": None, "private": None}`, `dataset_root` 폴더명, `q` 수동판정·`timeout` 차단)은 첨부 코드 및 LeRobot 원본(`ref/lerobot_record.txt:578`, `ref/lerobot_dataset_config.txt:43-47`)과 일치함.<br>• 잠재 실패 위험: (1) `test_record_safety.py:61` `mock_argv`의 `repo_id` 충돌 가능성(`U-08`), (2) `tests.diff`에 없는 기존 테스트의 `validate_timing` import/주기 제외 단언(`U-01`). |
| 7. `merge_sessions --push_to_hub` vs `handle_merge` | **문제 있음** (업로드 호출은 동일, CLI 검증·테스트 미비) | • 업로드 호출 자체(`LeRobotDataset(hub_id, root=output).push_to_hub()`)는 `ref/lerobot_edit_merge.txt:529`와 동일하며 `resfit_meta/`도 함께 올라감.<br>• 그러나 `handle_merge`의 boolean `--push_to_hub`와 달리 문자열 `OWNER/NAME`을 받으면서 형식 검증이 없어 `--push_to_hub true` 오입력 시 병합 후 오동작하며 테스트도 누락됨(`U-07`). |

---

## §4 확인하지 못한 것

1. **미첨부 테스트 파일 및 `tests.diff` 외부 구간**:
   - `rby1_resfit/tests/test_filter.py` 나머지 구간 및 기타 `rby1_resfit/tests/` 전체: `validate_timing` import 잔존, `review_episodes` 주기 초과 제외 단언, `push_to_hub=True` 기본값 변경으로 인해 실제 HF 업로드를 시도할 수 있는 다른 테스트 존재 여부.
   - `rby1_resfit/tests/test_record_safety.py:1-47` (`argv`의 `--dataset.repo_id` 값), `132-138` (`--dataset.no_stamp=true` 포함 여부), `280-288` (resume 호출 인자), `OutcomeTests.episode()` 구현(`duration=0` 시 `outcome == "timeout"` 생성 여부).
   - `rby1_resfit/e2e.py`의 `item1` 이외 구간(다른 항목에서 `record_with_stages` 호출 시 `--dataset.push_to_hub=false` 누락 여부).
2. **미첨부 구현 코드**:
   - `rby1_resfit/data/validate_samples.py:1-53`: `timing(meta, z)` 반환 dict에 `"dt_max_ms"` 키가 실제 존재하는지.
   - `rby1_resfit/data/record_with_stages.py:93-169,301-462` 및 `rby1_resfit/data/stage_recorder.py`: `install_hooks`와 `StageRecorder`가 `episode_*.json`에 로컬 경로·로봇 IP 등 민감 정보를 추가로 기록하는지, 모든 `resfit_meta/` 파일이 `dataset.finalize()`/`push_to_hub()` 이전에 기록 완료되는지.
   - `rby1_resfit/data/unify_task.py` 전체: 기존 세션 `episode_*.json`의 `dataset_root`를 정리하는지.
   - `rby1-lerobot/.../config_rby1.py:253` 이후: `right_arm_*`, `left_arm_*`, 그리퍼/모바일 베이스 등 추가 안전 한계 필드가 `SAFETY_FIELD`에 걸리는지.
   - `third_party/lerobot/.../camera_realsense.py:1-151`, `rby1_resfit/robot/recording_rby1.py`, `rby1_resfit/executor/rby1_env.py:1-104`: `HoldRby1.__init__` 시점에 `RealSenseCamera` 인스턴스가 `thread`·`frame_lock` 속성을 이미 보유하는지, `RecordingRby1.get_observation()`이 이미지 배열을 복사하지 않고 그대로 반환하는지.
   - 설치된 `draccus` 버전의 `--robot.config_path=...` 해석 여부.

---

## §5 재현 테스트 코드 (`[의심]` 항목용)

### U-01: `timing_warning`의 `dt_max_ms` 키 및 `qa_episodes` 경고 채택 확인

```python
import unittest
import numpy as np

from rby1_resfit.data.validate_samples import timing, timing_warning


class TestTimingWarningContract(unittest.TestCase):
    def test_timing_warning_returns_string_without_key_error(self):
        # 20 Hz (< 29.5 Hz) cadence to trigger warning branch
        n = 30
        ts = np.arange(n, dtype=np.float64) * 0.05
        meta = {"fps": 30, "num_frames": n}
        z = {"mono_s": ts, "dataset_timestamp": np.arange(n, dtype=np.float64) / 30.0}
        # 기대 결과: KeyError('dt_max_ms') 없이 경고 문자열을 반환해야 함.
        # KeyError가 발생하면 timing()에 dt_max_ms 키가 없어 review_episodes가 에피소드를 조용히 제외하는 결함.
        report = timing(meta, z)
        self.assertIn("dt_max_ms", report)
        msg = timing_warning(meta, z)
        self.assertIsInstance(msg, str)
        self.assertIn("recording cadence", msg)


if __name__ == "__main__":
    unittest.main()
```

### U-02: `SAFETY_FIELD`의 `--robot.config_path` 우회 가능 여부 확인

```python
import tempfile
import unittest
from pathlib import Path

from rby1_resfit.data import record_with_stages as stages


class TestSafetyFieldConfigPathBypass(unittest.TestCase):
    def test_robot_config_path_cannot_override_safety_limits(self):
        import draccus
        import lerobot.scripts.lerobot_record as lr
        import lerobot_robot_rby1  # noqa: F401

        cfg = stages.load_config({}, [])
        with tempfile.TemporaryDirectory() as tmp:
            override = Path(tmp) / "override.yaml"
            override.write_text("acceleration_limit_scale: 99.0\nnormal_min_time: 0.001\n")
            argv = [
                "--real",
                "--dataset.repo_id=team/trial",
                "--dataset.push_to_hub=false",
                f"--robot.config_path={override}",
            ]
            stage, args = stages.split_args(argv)
            stages.validate_options(stage, args, cfg)
            # 기대 결과: draccus.parse가 --robot.config_path를 거부(DecodingError/ValueError)하거나
            # safety 필드가 기본값(30.0, 0.07)을 유지해야 함.
            # acceleration_limit_scale == 99.0 또는 normal_min_time == 0.001이면 안전 한계 우회 결함.
            try:
                parsed = draccus.parse(config_class=lr.RecordConfig, args=args)
            except Exception:
                return
            self.assertNotEqual(parsed.robot.acceleration_limit_scale, 99.0)
            self.assertNotEqual(parsed.robot.normal_min_time, 0.001)


if __name__ == "__main__":
    unittest.main()
```

### U-08: `test_record_safety.StartupTests` 기존 실행 확인

별도 작성 불필요 — `python -m unittest rby1_resfit.tests.test_record_safety rby1_resfit.tests.test_filter` 실행 시 `test_record_safety.py:62`에서 `SystemExit("모의 녹화는 별도 데이터셋을 사용해야 한다")`가 발생하면 `U-08` 재현, `ImportError: cannot import name 'validate_timing'` 또는 주기 제외 단언 실패가 발생하면 `U-01` 재현이다.

