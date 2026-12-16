"""Per-episode stage marks and torque/current sidecar for lerobot recording (ADR-004, ADR-026).

Frame indices follow the lerobot writer: the n-th `add_frame` call of an episode is frame n
(lerobot dataset_writer: frame_index = episode_buffer["size"], timestamp = frame_index / fps).
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

STATE_FIELDS = ("position", "velocity", "torque", "current", "gravity", "target_position")

HELP = (
    "[stage] →/n=현재 구간 종료·리셋 단축  ←/r=재녹화  q=녹화 중단(Esc 단독은 무시)\n"
    "[stage] a=포트 앞 정밀 정렬 시작  1=성공 종료  0=실패 종료"
)

# A bare Esc is ignored: over SSH an arrow key can arrive split, and its lone
# ESC byte would otherwise stop the whole recording (N2). Only q stops it.
CONTROLS = {
    "right": "right", "n": "right",
    "left": "left", "r": "left",
    "q": "esc",
}


@dataclass
class EpisodeState:
    frames: int = 0
    rows: list = field(default_factory=list)
    align_frame: int | None = None
    align_source: str | None = None
    align_key_time: float | None = None
    outcome: str = "unreviewed"
    keys: list = field(default_factory=list)
    start_time: float | None = None
    last_frame_time: float = 0.0
    index: int | None = None

    @property
    def success(self) -> bool:
        return self.outcome == "success"


def _write_json(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    os.replace(tmp, path)


class StageRecorder:
    def __init__(
        self,
        meta_dir: Path,
        mode: str,
        fps: int,
        task: str,
        insert_hand: str | None,
        extra_meta: dict | None = None,
        active_window_s: float = 0.5,
    ) -> None:
        if mode not in ("full", "align_only"):
            raise ValueError(f"mode must be full or align_only, got {mode}")
        self.meta_dir = Path(meta_dir)
        self.has_telemetry = (extra_meta or {}).get("robot_type", "rby1") == "rby1"
        self.mode = mode
        self.fps = fps
        self.task = task
        self.insert_hand = insert_hand
        self.extra_meta = extra_meta or {}
        self.active_window_s = active_window_s
        # LeRobot's first recording starts at ready pose, before a reset loop.
        self.require_align_key = mode == "align_only" and self.extra_meta.get("mock") is False
        self.robot: Any = None
        self.events = {"exit_early": False, "rerecord_episode": False, "stop_recording": False}
        self._lock = threading.RLock()
        self._cur = EpisodeState()
        self._resetting = False
        self._in_loop = False
        self._deadline: float | None = None
        self.saved: list[int] = []
        self.missing_align: list[int] = []

    def say(self, msg: str) -> None:
        sys.stdout.write(f"\r\n{msg}\r\n")
        sys.stdout.flush()

    def accept_frame(self) -> bool:
        with self._lock:
            return not self.require_align_key or self._cur.align_frame == 0

    def on_add_frame(self) -> None:
        now = time.time()
        with self._lock:
            ep = self._cur
            idx = ep.frames
            if idx == 0:
                ep.start_time = now
                if self.mode == "align_only" and not self.require_align_key:
                    ep.align_frame, ep.align_source = 0, "auto"
            sample, obs_count = (
                self.robot.resfit_latest() if hasattr(self.robot, "resfit_latest") else (None, 0)
            )
            ep.rows.append((idx, now, sample, obs_count))
            ep.frames += 1
            ep.last_frame_time = now

    def start_loop(self, *, recording: bool, duration: float) -> None:
        # LeRobotDataset.create must create the session root itself (exist_ok=False).
        # The first recording loop runs after create/resume, before the first frame.
        if recording:
            (self.meta_dir / "episodes").mkdir(parents=True, exist_ok=True)
            if self.has_telemetry:
                (self.meta_dir / "torque").mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._in_loop = True
            self._resetting = not recording
            if not self.events.get("stop_recording"):
                self.events["exit_early"] = False
            self._deadline = time.monotonic() + duration if recording else None
            if recording and self.require_align_key:
                self.say("[stage] 정렬 준비 중. 녹화를 시작할 때 a를 누른다. 그 전 프레임은 저장하지 않는다")

    def end_loop(self) -> None:
        with self._lock:
            if (
                self._deadline is not None
                and time.monotonic() >= self._deadline
                and self._cur.outcome == "unreviewed"
            ):
                self._cur.outcome = "timeout"
            self._in_loop = False
            self._resetting = True
            self._deadline = None

    def on_clear(self) -> None:
        with self._lock:
            if self._cur.frames:
                self.say(f"[stage] 재녹화: 현재 에피소드 {self._cur.frames}프레임과 표시를 버린다")
            self._cur = EpisodeState()

    def begin_save(self, episode_index: int) -> EpisodeState:
        with self._lock:
            ep = self._cur
            if self.events.get("stop_recording") and not self._kept(ep):
                ep.outcome = "aborted"
            ep.index = episode_index
            self._cur = EpisodeState()
            self.say(f"[stage] 에피소드 {episode_index} 저장 중. 다음 Recording episode 로그까지 대기")
            return ep

    def finish_save(self, ep: EpisodeState, buffer_size: int | None) -> None:
        with self._lock:
            if buffer_size is not None and buffer_size != ep.frames:
                ep.outcome = "aborted"
                self.say(f"[stage] 경고: lerobot 버퍼 {buffer_size}프레임 != 래퍼 집계 {ep.frames}프레임")
            if self.has_telemetry:
                self._write_torque(ep)
            self._write_episode_json(ep)
            self.saved.append(ep.index)
            if self.mode == "full" and ep.align_frame is None:
                self.missing_align.append(ep.index)
                self.say(
                    f"\a[stage] *** 경고: 에피소드 {ep.index}에 정렬 시작 키(a)가 없다. "
                    "재녹화하거나 QA에서 영상으로 표시해야 한다 ***"
                )
            else:
                self.say(
                    f"[stage] 저장: 에피소드 {ep.index}, {ep.frames}프레임, "
                    f"align_start_frame={ep.align_frame}({ep.align_source}), outcome={ep.outcome}"
                )

    def _episode_dict(self, ep: EpisodeState) -> dict:
        return {
            "episode_index": ep.index,
            "align_start_frame": ep.align_frame,
            "success": ep.success,
            "outcome": ep.outcome,
            "robot_model": getattr(self.robot, "_resolved_model", None),
            "robot_version": getattr(self.robot, "_resolved_version", None),
            "note": "",  # Filled during offline review with edit_stage_meta.
            "demo_type": self.mode,
            "align_start_source": ep.align_source,
            "align_key_wall_time": ep.align_key_time,
            "num_frames": ep.frames,
            "fps": self.fps,
            "task": self.task,
            "insert_hand": self.insert_hand,
            "start_wall_time": ep.start_time,
            "end_wall_time": ep.last_frame_time,
            "keys": ep.keys,
            "torque_file": f"torque/episode_{ep.index:06d}.npz" if self.has_telemetry else None,
            **self.extra_meta,
        }

    def _write_episode_json(self, ep: EpisodeState) -> None:
        _write_json(self.meta_dir / "episodes" / f"episode_{ep.index:06d}.json", self._episode_dict(ep))

    def _write_torque(self, ep: EpisodeState) -> None:
        n = len(ep.rows)
        out: dict[str, np.ndarray] = {
            "frame_index": np.array([r[0] for r in ep.rows], dtype=np.int64),
            "add_frame_wall_time": np.array([r[1] for r in ep.rows], dtype=np.float64),
            "obs_count": np.array([r[3] for r in ep.rows], dtype=np.int64),
        }
        out["dataset_timestamp"] = out["frame_index"] / float(self.fps)
        out["obs_wall_time"] = np.array([r[2].obs_wall_time if r[2] else np.nan for r in ep.rows])
        out["state_time"] = np.array([r[2].state_time if r[2] else np.nan for r in ep.rows])
        dof = next((r[2].arrays["position"].shape[0] for r in ep.rows if r[2]), 0)
        for name in STATE_FIELDS:
            arr = np.full((n, dof), np.nan)
            for i, r in enumerate(ep.rows):
                if r[2] is not None:
                    arr[i] = r[2].arrays[name]
            out[name] = arr
        if hasattr(self.robot, "resfit_arm_idx"):
            out["right_arm_idx"], out["left_arm_idx"] = self.robot.resfit_arm_idx()
        np.savez_compressed(self.meta_dir / "torque" / f"episode_{ep.index:06d}.npz", **out)

    def _recording(self, now: float) -> bool:
        return (
            not self._resetting
            and self._cur.frames > 0
            and now - self._cur.last_frame_time < self.active_window_s
        )

    def _kept(self, ep: EpisodeState) -> bool:
        return self._resetting and ep.outcome in ("success", "failure", "timeout")

    def on_key(self, ch: str) -> None:
        control = CONTROLS.get(ch.lower())
        if control is None and ch not in ("a", "0", "1"):
            return
        # Check before waiting for the lock too. A slow NPZ write can outlast
        # the gap between episodes and LeRobot shares events across loops.
        if not self._in_loop and control != "esc":
            return
        now = time.time()
        with self._lock:
            if not self._in_loop and control != "esc":
                return
            if control == "esc":
                ch = "q"  # the abort marker understood by QA and edit_stage_meta
                if self._kept(self._cur):
                    # Pressed in the reset after a verdict: end the session, keep the saved demo's verdict.
                    from lerobot.utils.keyboard_input import apply_recording_control

                    apply_recording_control(control, self.events)
                    return
            if self._cur.outcome == "success" and ch in ("1", "a"):
                return
            self._cur.keys.append({"key": ch, "wall_time": now, "frame": self._cur.frames - 1})
            if ch == "a":
                self._key_align(now)
            elif ch in ("1", "0"):
                ep = self._cur
                if not self._recording(now) or ep.outcome in ("timeout", "aborted"):
                    self.say("[stage] 녹화 중인 에피소드가 없다. 저장한 에피소드는 검수 도구로 수정한다")
                    return
                if ch == "1":
                    if ep.outcome == "failure" or ep.align_frame is None or ep.align_frame >= ep.frames - 1:
                        self.say("[stage] 실패 표시 또는 정렬 구간 누락으로 성공을 기록할 수 없다")
                        return
                    if self._deadline is not None and time.monotonic() >= self._deadline:
                        ep.outcome = "timeout"
                        return
                    ep.outcome = "success"
                else:
                    ep.outcome = "failure"
                self.events["exit_early"] = True
                self.say(f"[stage] 현재 에피소드 outcome={ep.outcome}")
            elif control is not None:
                from lerobot.utils.keyboard_input import apply_recording_control

                if control == "esc":
                    self._cur.outcome = "aborted"
                apply_recording_control(control, self.events)

    def _key_align(self, now: float) -> None:
        if self.mode == "align_only":
            if self.require_align_key and self._deadline is not None and self._cur.align_frame is None:
                self._cur.align_frame, self._cur.align_source, self._cur.align_key_time = 0, "key", now
                self.say("[stage] 정렬 전용 모드 녹화 시작. 다음 저장 프레임이 0번이다")
            else:
                self.say("[stage] 정렬 전용 모드의 첫 프레임은 0번이다")
            return
        if not self._recording(now):
            self.say("[stage] 녹화 중이 아니다(리셋 구간). 정렬 시작 키를 무시한다")
            return
        ep = self._cur
        frame = ep.frames - 1
        if ep.align_frame is not None:
            self.say(f"[stage] 정렬 시작을 덮어쓴다: {ep.align_frame} → {frame}")
        ep.align_frame, ep.align_source, ep.align_key_time = frame, "key", now
        self.say(f"[stage] 정렬 시작 = 프레임 {frame} ({frame / self.fps:.2f} s)")

    def summary(self) -> str:
        lines = [f"[stage] 이번 세션 저장 에피소드: {self.saved}"]
        if self.missing_align:
            lines.append(f"[stage] *** 정렬 시작 키가 없는 에피소드: {self.missing_align} ***")
        lines.append(f"[stage] 메타데이터: {self.meta_dir}")
        return "\n".join(lines)
