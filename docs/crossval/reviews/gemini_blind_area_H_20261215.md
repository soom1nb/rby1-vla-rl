---
reviewer: gemini (gemini-4-neon-high, agy)
type: blind
tag: area_H
date: 20261215
inputs: [docs/crossval/CODEMAP.md docs/crossval/reviews/_inputs/rby1_resfit/data/record_with_stages.py docs/crossval/reviews/_inputs/rby1_resfit/data/stage_recorder.py docs/crossval/reviews/_inputs/rby1_resfit/data/key_listener.py docs/crossval/reviews/_inputs/rby1_resfit/data/recording_keys.py docs/crossval/reviews/_inputs/rby1_resfit/data/qa_episodes.py docs/crossval/reviews/_inputs/rby1_resfit/data/validate_samples.py docs/crossval/reviews/_inputs/rby1_resfit/data/edit_stage_meta.py docs/crossval/reviews/_inputs/rby1_resfit/configs/robot.yaml docs/crossval/reviews/_inputs/third_party/lerobot_conversion/convert_v3_to_v2.py docs/crossval/reviews/_prompts/ref/openpi_connector_dataset.txt docs/crossval/reviews/_prompts/ref/openpi_rby1_config.txt]
---

# Pass 1 교차검증 보고서 — 영역 H: 데이터 파이프라인

## 1. 요약

- **심각도별 지적 개수**: P0 0건, P1 5건 (`[정적 확인]` 3건, `[의심]` 2건), P2 5건 (`[정적 확인]` 5건), P3 1건 (`[정적 확인]` 1건) — 총 11건.
- **실로봇 RL 진입 가능 여부**: **보류(조건부 불가)** — 데이터 파이프라인 자체에 로봇 손상형 P0는 없으나, 12/15 옛 지시문 시연과 신규 시연을 하나의 학습 데이터셋으로 합칠 수 없는 구조적 단절(H-01), 영상·프롬프트 변조 미검증(H-03), 녹화 중단·종료 시 에피소드/세션 손상 위험(H-04·H-05) 등 P1 결함이 있고 `rby1-openpi`의 `train.py`/`compute_norm_stats.py` 및 `recording_rby1.py`가 미첨부되어 전체 파이프라인 연결을 확정할 수 없다.

---

## 2. 지적 표

| ID | 심각도 | 영역(A~J) | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| H-01 | P1 | H | `rby1_resfit/data/record_with_stages.py:187,345,368`<br>`rby1_resfit/data/qa_episodes.py:135`<br>`third_party/lerobot_conversion/convert_v3_to_v2.py:155,254-261,295` | **옛 지시문(12/15) 시연과 신규 최종 지시문 시연을 하나의 v2.1 학습 데이터셋으로 합칠 경로가 없음.** `record_with_stages.py`는 `--resume=true` 시 모든 기존 에피소드가 최종 `task_prompt`와 일치해야 하므로 옛 지시문 v3 데이터셋에 이어 녹화할 수 없다. 설령 두 지시문이 한 v3에 섞여도 `qa_episodes.py:135`가 `task_index == 0`만 허용하고 `convert_v3_to_v2.py:155`가 `total_tasks != 1`을 거부한다. 별도 v3로 녹화해도 `convert_v3_to_v2.py`는 단일 `--source`만 받고 기존 `--destination`에 병합할 수 없으며, `rby1-openpi/src/openpi/training/config.py:615,662`도 단일 `repo_id`만 허용한다. | §2 보충(ADR-042/044) 및 `rby1_resfit/configs/robot.yaml:8`은 옛 지시문 수집분을 QA에서 최종 문장으로 통일해 학습에 쓰도록 규정하지만, 현재 구현은 100% 옛 지시문 단독 데이터셋일 때만 동작한다. | `[정적 확인]` | `convert_v3_to_v2.py`가 복수 `--source`(및 대응 `--meta-dir`)를 받아 각 소스에 `review_episodes`를 수행한 뒤 단일 v2.1 데이터셋과 통합 `resfit_selection.json`으로 병합하도록 확장한다. |
| H-02 | P1 | H | `third_party/lerobot_conversion/convert_v3_to_v2.py:106-117` | **GOP 중간 절단 재인코딩 시 `frame.pict_type` 미초기화.** `source.decode(video)`에서 나온 `av.VideoFrame`의 `pts`·`time_base`만 바꾸고(`116`) `frame.pict_type`을 `NONE`으로 초기화하지 않은 채 `libx264`에 넘긴다(`117`). FFmpeg `libx264` 래퍼는 비-`NONE` `pict_type`(I/P/B)을 인코더에 강제하므로, `g=30` 키프레임 주기가 원본 GOP 경계로 틀어지거나, 원본에 B-frame이 있을 때 `preset="ultrafast"`(`bframes=0`)와 충돌해 타이밍 검사(`126-131`) 실패 또는 비정상 스트림을 만들 위험이 있다. | `convert_v3_to_v2.py:108`은 `g=30`, `preset=ultrafast`를 지정하지만 `116`에서 `frame.pict_type`을 리셋하지 않는다. | `[의심]` | `convert_v3_to_v2.py:116` 직후 `frame.pict_type = av.video.frame.PictureType.NONE` (또는 `0`)을 추가한다. |
| H-03 | P1 | H | `rby1-openpi/src/openpi/training/connector_dataset.py:18-20,42-43,62,67-70`<br>`third_party/lerobot_conversion/convert_v3_to_v2.py:196-213` | **변환 후 선택 목록 해시 대조에 영상 무결성·프롬프트 일치 검증 누락.** `resfit_selection.json`의 `mapping`에는 `parquet_sha256`만 있고 3대 카메라 MP4의 해시가 없다. `verify_dataset`은 영상에 대해 `video.is_file()`만 확인해 0바이트·손상·교체된 영상이나 잔여 MP4를 통과시킨다. 또한 `tasks[0]["task"]`가 `manifest["task"]`와 같은지 검증하지 않고, `selection_id`는 `resfit_selection.json` 한 파일의 해시만 쓰므로 `tasks.jsonl`·`episodes.jsonl`의 프롬프트가 변조되어도 `verify_dataset`이 통과하고 `selection_id`가 변하지 않는다. | `connector_dataset.py:18-20`은 `resfit_selection.json`만 해시하며, `42-43,62`는 `tasks[0]["task"] == manifest["task"]`를 대조하지 않는다. `67-70`은 파일 존재 여부만 본다. | `[정적 확인]` | `convert_v3_to_v2.py:196-213`의 `mapping`에 카메라별 `video_sha256`을 추가하고, `connector_dataset.py`에서 `tasks[0]["task"] == manifest["task"]`, 각 MP4의 `sha256`, 전체 `.mp4` 개수(`n * 3`)를 대조한다. |
| H-04 | P1 | H | `rby1_resfit/data/record_with_stages.py:299-300,321-322`<br>`rby1_resfit/data/stage_recorder.py:120-122,262-265` | **`align_only` 실장비 모드에서 `a` 입력 전 종료/타임아웃 시 `record_loop` 내부 `SystemExit`로 `dataset.finalize()` 누락 위험.** `align_only` 실장비 모드(`require_align_key=True`)는 루프 시작부터 `episode_time_s` 타이머가 흐르며 `a` 전 프레임을 버린다. 준비 이동 중 `episode_time_s`가 만료되거나 `a` 전에 `q`로 세션을 중단하면 `_buffer_size == 0`으로 `record_with_stages.py:300`이 `SystemExit`를 발생시킨다. `lerobot_record`에서 `dataset.finalize()`가 `finally` 밖에 있으면 같은 세션에서 먼저 저장한 에피소드들의 v3 메타데이터·영상 마감이 건너뛰어질 수 있다. | `record_with_stages.py:299-300`은 `stop_recording=True` 여부와 무관하게 `_buffer_size == 0`이면 `SystemExit`를 던진다. | `[의심]` | `a` 이전 `q` 중단 시 `SystemExit` 대신 루프를 정상 종료해 `finalize()`를 거치도록 처리하고, `a` 이전 타임아웃은 세션 강제 종료 대신 재녹화(`rerecord_episode=True`)로 유도한다. |
| H-05 | P1 | H | `rby1_resfit/data/stage_recorder.py:144-145,234,254-259` | **성공 완료 직후 `q` 입력 시 에피소드 영구 `aborted` 덮어쓰기 및 리셋 구간 키의 다음 에피소드 오염.** (1) 보조자가 `1`로 에피소드를 성공 종료한 직후 `begin_save()` 전에 세션 종료를 위해 `q`를 누르면 `258`·`144-145`가 `outcome`을 `"aborted"`로 덮어쓰고 `keys`에 `"q"`를 추가한다(`edit_stage_meta.py:49`가 복구도 차단). (2) `begin_save()`가 즉시 새 `EpisodeState()`를 `self._cur`에 배정하므로 리셋 구간(`_resetting=True`)에 누른 키(`n`/`→`, `r`/`←`, `a`, `1`, `0`)가 `234`에서 다음 에피소드 `keys`에 `frame: -1`로 기록되며, 리셋 중 `r`/`←` 입력은 `_resetting` 검사 없이 `rerecord_episode=True`를 켠다. | `stage_recorder.py:234`는 유효성·리셋 여부 검사 전에 `self._cur.keys.append(...)`를 실행하고, `144-145,257-259`는 이미 `success`인 에피소드나 `_resetting` 상태를 구분하지 않는다. | `[정적 확인]` | (1) `outcome == "success"` 또는 `_resetting` 중 `q`는 `stop_recording`만 켜고 완료된 `ep.outcome`을 덮어쓰지 않도록 `begin_save`와 `on_key`를 수정한다. (2) `_resetting` 중 `r`/`←`를 무시하고, 무시된 키·리셋 단축 키는 다음 에피소드 `keys`에 넣지 않는다. |
| H-06 | P2 | H | `rby1_resfit/data/qa_episodes.py:171-174` | **최종 지시문으로 녹화되었으나 `task_order == "legacy"`로 표시된 에피소드를 QA가 통과시킴.** `171`의 검사가 `meta["task"] != final`일 때만 `task_order`를 확인하므로, 최종 지시문으로 녹화했지만 실제 동작이 옛 순서여서 검수자가 `edit_stage_meta --task-order legacy`를 기록한 에피소드가 `"accepted"`로 통과한다. | `qa_episodes.py:171`: `if meta["task"] != final and meta.get("task_order") != "final":` | `[정적 확인]` | `if meta.get("task_order") == "legacy": raise ValueError(...)`를 `meta["task"] != final` 분기 이전에 무조건 검사한다. |
| H-07 | P2 | H | `rby1_resfit/data/stage_recorder.py:29-33,227-235`<br>`docs/crossval/CODEMAP.md:10` | **녹화 키 문서-코드 불일치(`e` 키 미존재) 및 대문자 `A`(CapsLock)만 조용히 무시.** (1) `CODEMAP.md:10`은 `a/1/0/e/q`를 안내하지만 실제 코드에는 `e` 키가 없고 `n`/`→`, `r`/`←`, `q`, `a`, `1`, `0`을 쓴다. (2) `227`은 제어 키에 `ch.lower()`를 적용하면서 `228`·`235`는 소문자 `"a"`만 허용한다. CapsLock이 켜지면 `N`/`R`/`Q`/`1`/`0`은 모두 동작하는 반면 `A`만 무음 무시되어 정렬 시작 표시가 누락된다. | `stage_recorder.py:227`(`ch.lower()`) vs `228,235`(`ch not in ("a", "0", "1")`, `ch == "a"`); `CODEMAP.md:10`. | `[정적 확인]` | `on_key`에서 `ch`를 소문자로 정규화해 `A`를 `a`와 동일하게 처리하고, `CODEMAP.md:10`의 키 목록을 실제 구현에 맞춘다. |
| H-08 | P2 | H | `rby1_resfit/data/record_with_stages.py:207-220,381` | **git 없는 UPC에서 배포 커밋 스탬프 폴백 누락.** §2 보충(ADR-035~045)은 UPC에 git이 없을 때 배포 커밋 스탬프로 코드 버전을 정하도록 확정했으나, UPC에서 실행되는 `record_with_stages.py`는 `_git_rev()`만 호출하고 `deploy_stamp.stamped_version()` 폴백이 없어 `rb_git_rev`가 `null`로 저장된다. | `record_with_stages.py:207-220,381`은 `git rev-parse` 실패 시 `None`을 반환한다. | `[정적 확인]` | `_git_rev()`가 `None`이면 `rby1_resfit.tools.deploy_stamp.stamped_version()`을 사용하도록 폴백을 추가한다. |
| H-09 | P2 | H | `rby1_resfit/data/validate_samples.py:32-34,49,60`<br>`rby1_resfit/data/stage_recorder.py:102,221,225` | **`fps_median` 상한 검사 누락 및 벽시계(`time.time()`) 의존.** (1) `validate_timing`은 `fps_median < 29.5` 하한만 검사해 60 Hz 등 과속 녹화본이 `frame_index / 30` 타임스탬프로 QA를 통과한다. (2) `StageRecorder`가 `add_frame_wall_time`과 `_recording()`의 0.5 s 활성 창에 `time.time()`을 써서, 녹화 중 NTP 역행 시 정상 에피소드가 `validate_samples.py:32-34`에서 탈락하고, 0.5 s 이상 인코딩 정체/시계 점프 시 `a`/`1`/`0` 키가 리셋 구간으로 오판되어 거부된다. | `validate_samples.py:60`에 상한 조건 없음; `stage_recorder.py:102,221,225`가 `time.monotonic()` 대신 `time.time()` 사용. | `[정적 확인]` | `validate_timing`에 `fps_median > 30.5` 상한을 추가하고, 활성 창 판정과 프레임 간격 검증에는 `time.monotonic()` 기반 기록을 사용한다. |
| H-10 | P2 | H | `rby1_resfit/data/qa_episodes.py:94-99`<br>`rby1_resfit/data/record_with_stages.py:148-152`<br>`third_party/lerobot_conversion/convert_v3_to_v2.py:41,278` | **QA의 카메라 해상도·회전 형상 미검증 및 실장비 녹화 시 `repo_id` 사전 검증 누락.** (1) `qa_episodes.py:94-99`는 카메라 키와 `dtype=="video"`만 보고 `shape`(front `[480, 640, 3]`, left/right `[640, 480, 3]`)를 검증하지 않으며 `convert_v3_to_v2.py:100`도 자체 일치만 확인해 회전 누락·오해상도 데이터가 통과한다. (2) `record_with_stages.py:151`은 `mock=True`일 때만 `repo_id`를 검사하므로, 실장비 녹화 시 오타 `repo_id`로 전체 시연을 녹화한 뒤에야 `convert_v3_to_v2.py:278`에서 거부된다. | `qa_episodes.py:94-99`에 카메라 `shape` 검증 없음; `record_with_stages.py:151`은 `if mock and ...`만 검사. | `[정적 확인]` | `qa_episodes.py:_load_v3`에서 3대 카메라 `shape`를 검증하고, `record_with_stages.py:validate_options`에서 `not mock`일 때 `repo_id`를 `robot.yaml`의 `repo_id`/`pilot_repo_id`로 제한한다. |
| H-11 | P3 | H | `rby1_resfit/data/key_listener.py:16-66`<br>`rby1_resfit/data/stage_recorder.py:215` | **미사용 레거시 `StdinKeyListener` 잔존 및 토크 `.npz` 비원자적 쓰기.** (1) `record_with_stages.py:388`은 `RecordingKeys`를 쓰며 `key_listener.py`는 방향키 이스케이프 시퀀스를 파싱하지 못하는 구버전으로 데이터 파이프라인에서 사용되지 않는다. (2) `_write_json`은 임시 파일 + `os.replace`를 쓰지만 `_write_torque`(`215`)는 최종 경로에 직접 `np.savez_compressed`를 호출해 중단 시 깨진 `.npz`를 남길 수 있다. | `stage_recorder.py:54-57` vs `215`; `record_with_stages.py:388`은 `RecordingKeys`만 import. | `[정적 확인]` | 타 모듈 미사용 확인 후 `key_listener.py`를 정리하고, `_write_torque`도 임시 파일에 쓴 뒤 `os.replace`로 원자적 교체한다. |

---

## 3. Pass 2 결과

해당 없음.

---

## 4. 사양 재검토

없음.

---

## 5. 커버리지 표

| 체크리스트 항목 | 확인 여부 | 방법 및 비고 |
|---|---|---|
| 녹화 래퍼 키 처리(`a`/`1`/`0`/`e`/`r`/`q` 등) | 확인함 (결함: H-04, H-05, H-07, H-11) | `record_with_stages.py`, `stage_recorder.py`, `recording_keys.py`, `key_listener.py` 정적 읽기 |
| 정렬 표시 없는 에피소드 처리 | 확인함 (문제 없음 — `full` 모드에서 `1` 거부, 경고·`missing_align` 기록 후 `edit_stage_meta.py`로 보정, 미보정 시 QA 제외) | `stage_recorder.py:158-163,243`, `edit_stage_meta.py:38-55`, `qa_episodes.py:52-60` 정적 읽기 |
| 녹화 옵션 검사 및 재개(`--resume`) 검증 | 확인함 (결함: H-01, H-08, H-10) | `record_with_stages.py:65-205,340-385`, `configs/robot.yaml` 정적 읽기 |
| sidecar 기록 및 샘플·타이밍 검증 | 부분 확인 (결함: H-09, H-11; `recording_rby1.py` 미첨부) | `stage_recorder.py:170-216`, `validate_samples.py` 정적 읽기 |
| QA 제외 규칙 및 옛 지시문 처리(ADR-042/044) | 확인함 (결함: H-01, H-06, H-10) | `qa_episodes.py`, `edit_stage_meta.py`, `configs/robot.yaml` 정적 읽기 |
| v3→v2.1 변환 및 선택 목록 해시 대조 | 부분 확인 (결함: H-01, H-02, H-03; `train.py`/`compute_norm_stats.py` 호출부 미첨부) | `convert_v3_to_v2.py`, `ref/openpi_connector_dataset.txt` 정적 읽기 |
| openpi config의 feature 이름·카메라 키·차원 일치 | 부분 확인 (`observation.images.{front,left,right}`, `observation.state`, `action` 16D, `delta_action_mask(14,-2)`, `action_horizon=40` 일치 확인; `rby1_policy.py` 및 생략 구간 미확인) | `qa_episodes.py:21-25,94-99`, `ref/openpi_rby1_config.txt` 정적 읽기 |
| norm stats 경로 일치 | 확인 못함 | `compute_norm_stats.py`, `train.py`, `config.py`의 `create_base_config` 미첨부 |

---

## 6. 확인하지 못한 것과 이유

1. **`rby1_resfit/robot/recording_rby1.py` 및 `rby1_resfit/robot/mock_rby1.py`** (미첨부): `resfit_take_command`, `resfit_latest`, `resfit_arm_idx`, `_resolved_model`, `_resolved_version` 구현과 실제 토크/전류/명령 로깅의 프레임 정렬 정확성을 확인할 수 없었다.
2. **`rby1-openpi/scripts/compute_norm_stats.py`, `rby1-openpi/scripts/train.py`, `rby1-openpi/src/openpi/training/data_loader.py`** (미첨부): 공식 학습·통계 계산 스크립트가 실제로 `connector_dataset.verify_dataset`과 `selection_id`를 호출하는지, 그리고 norm stats 저장·로드 경로가 일치하는지 확인할 수 없었다.
3. **`rby1-openpi/src/openpi/training/config.py` 생략 구간(줄 1–224, 282–602, 618–649) 및 `rby1-openpi/src/openpi/policies/rby1_policy.py`** (미첨부): `DataConfigFactory.create_base_config`의 norm stats 경로 규칙, `pi05_rby1_connector_pilot` 설정, `RBY1Inputs`/`RBY1Outputs`의 입력 키·차원 변환·패딩을 확인할 수 없었다.
4. **`lerobot/scripts/lerobot_record.py` 및 `lerobot/utils/keyboard_input.py`** (미첨부): `record_loop` 내부 `SystemExit` 발생 시 `dataset.finalize()` 실행 여부(H-04), 리셋 루프 중 `rerecord_episode=True` 설정 시 다음 에피소드 동작(H-05), `RecordingKeys`가 의존하는 `TerminalKeyListener` 내부 속성(`_running`, `_fd`, `_read_char`)의 호환성을 확인할 수 없었다.
5. **`rby1_resfit/data/precompute_base_actions.py` 및 `rby1_resfit/tools/deploy_stamp.py`·타 모듈** (미첨부): 사전계산 `a_base`와 동기 실행기 chunk 위상 일치, `resfit_selection.json` 해시 연계, `key_listener.py`의 타 모듈 참조 여부를 확인할 수 없었다.

---

## 7. 재현 테스트 코드

### H-02 재현 테스트 (`_extract_video`의 `pict_type` 미초기화로 인한 GOP 키프레임 어긋남 및 B-frame 원본 처리 검증)

```python
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

from third_party.lerobot_conversion.convert_v3_to_v2 import _extract_video


def _make_source_video(path: Path, num_frames: int, *, bframes: int, gop: int = 30) -> None:
    width, height = 64, 64
    with av.open(str(path), "w") as container:
        stream = container.add_stream("libx264", rate=30)
        stream.width = width
        stream.height = height
        stream.pix_fmt = "yuv420p"
        stream.options = {"crf": "18", "preset": "medium", "g": str(gop), "bf": str(bframes)}
        for i in range(num_frames):
            img = np.full((height, width, 3), (i * 3) % 255, dtype=np.uint8)
            frame = av.VideoFrame.from_ndarray(img, format="rgb24")
            frame.pts = i
            frame.time_base = Fraction(1, 30)
            container.mux(stream.encode(frame))
        container.mux(stream.encode())


def _keyframe_indices(path: Path) -> list[int]:
    keys = []
    with av.open(str(path)) as container:
        for idx, packet in enumerate(container.demux(container.streams.video[0])):
            if packet.dts is None:
                continue
            if packet.is_keyframe:
                keys.append(idx)
    return keys


class TestExtractVideoPictType(unittest.TestCase):
    def test_mid_gop_cut_respects_output_gop_not_source_gop(self) -> None:
        """원본 GOP=30(키프레임 0,30,60)에서 first=15, length=60으로 자를 때
        출력 키프레임이 [0, 30]이어야 하며 원본 경계인 [0, 15, 45]로 틀어지면 결함이다."""
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src.mp4"
            dst = Path(td) / "dst.mp4"
            _make_source_video(src, num_frames=90, bframes=0, gop=30)
            _extract_video(src, dst, first=15, length=60, shape=[64, 64, 3])
            keyframes = _keyframe_indices(dst)
            self.assertEqual(
                keyframes,
                [0, 30],
                f"원본 pict_type이 전파되어 출력 GOP=30이 깨짐: keyframes={keyframes}",
            )

    def test_mid_gop_cut_from_bframe_source_succeeds_with_clean_gop(self) -> None:
        """B-frame이 포함된 원본 MP4에서 GOP 중간 절단 시 예외 없이 변환되고
        키프레임이 [0, 30]으로 정렬되어야 한다."""
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "src_b.mp4"
            dst = Path(td) / "dst_b.mp4"
            _make_source_video(src, num_frames=90, bframes=2, gop=30)
            _extract_video(src, dst, first=15, length=60, shape=[64, 64, 3])
            keyframes = _keyframe_indices(dst)
            self.assertEqual(
                keyframes,
                [0, 30],
                f"B-frame 원본에서 pict_type 전파로 출력 키프레임 깨짐: keyframes={keyframes}",
            )


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: `frame.pict_type`을 초기화하지 않으면 `test_mid_gop_cut_respects_output_gop_not_source_gop`에서 `keyframes`가 `[0, 30]` 대신 `[0, 15, 45]`(또는 30번 키프레임 누락)로 나와 `assertEqual`이 실패하거나, `test_mid_gop_cut_from_bframe_source_succeeds_with_clean_gop`에서 인코딩/타이밍 오류가 발생한다.

---

### H-04 재현 테스트 (`align_only` 실장비 모드에서 `a` 입력 전 `q` 중단 시 `record_loop` 내부 `SystemExit`로 `finalize()` 누락 여부 검증)

```python
import tempfile
import types
import unittest
from contextlib import ExitStack
from pathlib import Path

from rby1_resfit.data.record_with_stages import install_hooks
from rby1_resfit.data.stage_recorder import StageRecorder


class TestAlignOnlyAbortBeforeStartKey(unittest.TestCase):
    def test_quit_before_align_key_should_not_skip_finalize(self) -> None:
        """align_only 실장비 모드에서 이전 에피소드를 저장한 뒤 다음 에피소드의 a 입력 전
        q로 세션을 중단할 때 record_loop가 SystemExit를 던져 루프 후 finalize()를 건너뛰면 결함이다."""
        finalized = False

        class FakeDataset:
            features = {"action": {"names": [f"j{i}" for i in range(16)]}}

            def __init__(self) -> None:
                self.episode_buffer = {"size": 0}
                self.num_episodes = 0

            def add_frame(self, frame: dict) -> None:
                self.episode_buffer["size"] += 1

            def save_episode(self) -> None:
                self.num_episodes += 1
                self.episode_buffer["size"] = 0

            def clear_episode_buffer(self) -> None:
                self.episode_buffer["size"] = 0

            def finalize(self) -> None:
                nonlocal finalized
                finalized = True

        def fake_record_loop(*, dataset=None, events=None, control_time_s=1.0, **_kwargs):
            # a를 누르기 전에 q가 들어와 루프가 조기 종료되는 상황 시뮬레이션
            if dataset is not None and events is not None:
                events["stop_recording"] = True
                events["exit_early"] = True

        def fake_main():
            ds = FakeDataset()
            _, events = lr.init_keyboard_listener()
            lr.record_loop(dataset=ds, events=events, control_time_s=10.0)
            if not events["stop_recording"]:
                ds.save_episode()
            # lerobot_record.record()에서 루프 종료 후 finalize가 호출되는 패턴
            ds.finalize()

        lr = types.SimpleNamespace(
            make_robot_from_config=lambda cfg: None,
            make_teleoperator_from_config=lambda cfg: None,
            init_keyboard_listener=lambda: (None, {}),
            LeRobotDataset=FakeDataset,
            record_loop=fake_record_loop,
            main=fake_main,
        )

        with tempfile.TemporaryDirectory() as td:
            recorder = StageRecorder(
                Path(td),
                mode="align_only",
                fps=30,
                task="test",
                insert_hand="left",
                extra_meta={"mock": False},
            )
            with ExitStack() as stack:
                install_hooks(lr, recorder, mock=False, stack=stack)
                try:
                    lr.main()
                except SystemExit as exc:
                    self.fail(
                        f"a 입력 전 q 중단에서 record_loop가 SystemExit({exc})를 발생시켜 "
                        f"dataset.finalize()가 건너뛰어짐 (finalized={finalized})"
                    )
            self.assertTrue(finalized, "dataset.finalize()가 호출되지 않음")


if __name__ == "__main__":
    unittest.main()
```

- **기대 결과**: 현재 `record_with_stages.py:299-300`은 `stop_recording=True`인 경우에도 `_buffer_size == 0`이면 `SystemExit`를 발생시키므로 `self.fail(...)`이 터지고 `finalized`가 `False`로 남는다. (실제 `lerobot.scripts.lerobot_record.record`에서 `dataset.finalize()`가 `try...finally` 밖에서 호출되는지 함께 확인해야 한다.)

