"""Pair each RealSense color frame with its capture time, in the RL executor process only (G-03).

LeRobot's RealSense reader stores a frame and its perf_counter capture time together under
`frame_lock` (lerobot/cameras/realsense/camera_realsense.py:701-709), but `async_read` returns only
the frame, and the reader thread may store a newer time before the robot has read its other cameras.
`pair_color_timestamps` gives the executor's camera objects an `_async_read` with the same steps as
camera_realsense.py:771-789 plus `last_color_read = (frame, capture time)` taken under that lock.
The LeRobot sources, the recorder and every other process keep the official reader.
"""

from __future__ import annotations

from types import MethodType
from typing import Any

REQUIRED = ("thread", "new_frame_event", "frame_lock", "latest_color_frame", "latest_depth_frame", "latest_timestamp")


def _async_read(self: Any, timeout_ms: float, read_depth: bool = False) -> Any:
    if self.thread is None or not self.thread.is_alive():
        raise RuntimeError(f"{self} read thread is not running.")
    if not self.new_frame_event.wait(timeout=timeout_ms / 1000.0):
        raise TimeoutError(f"Timed out waiting for frame from camera {self} after {timeout_ms} ms.")
    with self.frame_lock:
        frame = self.latest_depth_frame if read_depth else self.latest_color_frame
        if not read_depth and frame is not None:
            self.last_color_read = (frame, self.latest_timestamp)
        self.new_frame_event.clear()
    if frame is None:
        raise RuntimeError(f"Internal error: Event set but no frame available for {self}.")
    return frame


def pair_color_timestamps(cameras: dict[str, Any]) -> None:
    from lerobot.cameras.realsense.camera_realsense import RealSenseCamera

    for name, camera in cameras.items():
        if not isinstance(camera, RealSenseCamera):
            continue  # mock cameras record last_color_read themselves
        missing = [a for a in REQUIRED if not hasattr(camera, a)]
        if missing:
            raise RuntimeError(f"{name}: unsupported LeRobot RealSense reader, missing {missing}")
        camera.last_color_read = None
        camera._async_read = MethodType(_async_read, camera)
