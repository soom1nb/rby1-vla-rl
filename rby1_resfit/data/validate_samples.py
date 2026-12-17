"""Shared, offline validation of RB-Y1 Model M telemetry linked to LeRobot frames."""

from __future__ import annotations

import numpy as np

from .stage_recorder import STATE_FIELDS


def validate_samples(meta: dict, z: dict) -> None:
    """Reject mismatched, stale or incomplete samples before using the episode."""
    n = meta.get("num_frames")
    if type(n) is not int or n < 2 or meta.get("fps") != 30:
        raise ValueError("need >=2 frames at 30 Hz")

    def array(name: str, shape: tuple[int, ...], integral: bool = False) -> np.ndarray:
        if name not in z:
            raise ValueError(f"missing {name}")
        v = np.asarray(z[name])
        if v.shape != shape or v.dtype.kind not in ("iu" if integral else "fiu") or not np.isfinite(v).all():
            raise ValueError(f"invalid {name}, expected finite {shape} samples")
        return v

    frames = array("frame_index", (n,), True)
    if not np.array_equal(frames, np.arange(n)):
        raise ValueError("frame_index mismatch")
    if not np.allclose(array("dataset_timestamp", (n,)), frames / 30, atol=1e-5, rtol=0):
        raise ValueError("dataset_timestamp mismatch")
    calls = array("obs_count", (n,), True)
    if calls[0] < 1 or not np.all(np.diff(calls.astype(np.int64)) == 1):
        raise ValueError("missing or repeated observation")
    for name in ("obs_wall_time", "state_time", "add_frame_wall_time"):
        if not np.all(np.diff(array(name, (n,)).astype(np.float64)) > 0):
            raise ValueError(f"non-increasing {name}")
    for name in STATE_FIELDS:
        array(name, (n, 26))
    for name, start in (("right_arm_idx", 10), ("left_arm_idx", 17)):
        if not np.array_equal(array(name, (7,), True), np.arange(start, start + 7)):
            raise ValueError(f"unexpected Model M {name}")


def timing(meta: dict, z: dict) -> dict:
    dt = np.diff(z["add_frame_wall_time"])
    obs = np.diff(z["obs_count"])
    lag = z["obs_wall_time"] - z["state_time"]
    return {
        "frames": len(z["frame_index"]),
        "json_frames": meta["num_frames"],
        "fps_median": float(1.0 / np.median(dt)),
        "dt_max_ms": float(dt.max() * 1000),
        "dropped_gt_1.5x": int((dt > 1.5 / meta["fps"]).sum()),
        "obs_calls_per_frame": sorted(set(obs.tolist())),
        "state_lag_ms_median": float(np.median(lag) * 1000),
    }


def timing_warning(meta: dict, z: dict) -> str | None:
    """docs/05 §5 cadence criteria. A warning only: lerobot-record has no such filter, and frames,
    observations and clocks are already checked by validate_samples."""
    report = timing(meta, z)
    if report["fps_median"] < 29.5 or report["dropped_gt_1.5x"] >= 0.01 * (report["frames"] - 1):
        return (
            f"recording cadence outside pilot tolerances (median {report['fps_median']:.2f} Hz, "
            f"{report['dropped_gt_1.5x']} gaps > 1.5 frames, max {report['dt_max_ms']:.0f} ms)"
        )
    return None
