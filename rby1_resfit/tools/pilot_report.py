"""Pilot recording report (docs/05 §7, docs/08 §4). Offline: reads files only, never connects to the robot.

python -m rby1_resfit.tools.pilot_report --dataset-root DIR [--meta-dir DIR] [--repo-id ID]
    [--frames-out DIR] [--urdf PATH] [--episodes 0,1,2]
    [--port port.npz] [--empty-episodes 5] [--base-manifest demos/manifest.json]

1. timing   : real fps / dropped frames from the sidecar wall clock, get_observation calls per frame
2. alignment: PNG frames around align_start_frame (hand B wrist + front) for visual check
3. force    : |tau - gravity| and |current| per joint, free (before align) vs insert (align..end),
              threshold candidates = 1.3 x p99.9(insert), capped at 0.5 x URDF torque limit
4. speed    : hand B EE speed (FK of ee_left, measured state_time) p99, v_port = 1.2 x p99
5. grip     : measured gripper values -> g_close, g_open, g_empty (--empty-episodes)
6. motion   : per-joint step |a(t)-a(t-1)| x1.5 and tracking |q(t)-a(t-1)| x2 (p99.9, insert)
7. port     : with --port, over_insertion, work envelope, d_on/d_off, alignment-start angle
              error (F3 cause baseline) and residual scale (--base-manifest or a proxy)
8. full task: with --port, full demos only: whole-episode EE box + margin, max_steps = ceil(1.2 x p95 length)
              (one frame = one 30 Hz executor step) for safety.yaml full_task

Only actual, explicitly successful, QA-approved Model M 1.2 data can yield
candidates. Mock and failed recordings can still have timing and PNG diagnostics.
The safety_candidates block uses configs/safety.yaml keys. Candidates are not
approved values (docs/08 §4, §7).
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile

import numpy as np

from rby1_resfit.data.qa_episodes import review_episodes, validate_episode
from rby1_resfit.data.session_paths import session_meta_dir
from rby1_resfit.data.validate_samples import timing, validate_samples

DEFAULT_URDF = Path(__file__).resolve().parents[2] / "rby1-sdk/models/rby1m/urdf/model_v1.2.urdf"
PCTS = (50, 99, 99.9)


def load_meta(meta_dir: Path, episodes: list[int], excluded: dict[int, str]) -> list[tuple[dict, dict]]:
    """Keep valid diagnostics even for episodes excluded from threshold calculations."""
    out = []
    for i in episodes:
        try:
            meta = json.loads((meta_dir / f"episodes/episode_{i:06d}.json").read_text())
            expected = f"torque/episode_{i:06d}.npz"
            if meta["episode_index"] != i or meta["torque_file"] != expected:
                raise ValueError("sidecar file or index mismatch")
            with np.load(meta_dir / expected, allow_pickle=False) as archive:
                z = {k: archive[k] for k in archive.files}
            validate_samples(meta, z)
            out.append((meta, z))
        except (BadZipFile, EOFError, OSError, ValueError, KeyError, TypeError) as exc:
            excluded[i] = str(exc)
    return out


def _validated(items: list[tuple[dict, dict]]) -> list[tuple[dict, dict]]:
    valid = []
    for meta, z in items:
        try:
            validate_episode(meta)
            validate_samples(meta, z)  # cadence is reported per episode (timing), as in QA
        except (ValueError, TypeError, KeyError):
            continue
        valid.append((meta, z))
    return valid


def segment_stats(values: np.ndarray) -> dict:
    if len(values) == 0:
        return {}
    a = np.abs(values)
    res = {f"p{p}": np.nanpercentile(a, p, axis=0).round(4).tolist() for p in PCTS}
    res["max"] = np.nanmax(a, axis=0).round(4).tolist()
    return res


def force(items: list[tuple[dict, dict]], torque_limit: np.ndarray | None) -> dict:
    items = _validated(items)
    if not items or torque_limit is None:
        return {}
    limits = np.asarray(torque_limit)
    if limits.shape != (26,) or not np.isfinite(limits[10:24]).all() or (limits[10:24] <= 0).any():
        raise ValueError("invalid Model M URDF torque limits")
    report: dict = {}
    for arm in ("left", "right"):
        tau = {"free": [], "insert": []}
        cur = {"free": [], "insert": []}
        for meta, z in items:
            idx = z[f"{arm}_arm_idx"]
            a = meta["align_start_frame"]
            ext = (z["torque"] - z["gravity"])[:, idx]
            c = z["current"][:, idx]
            tau["free"].append(ext[:a])
            tau["insert"].append(ext[a:])
            cur["free"].append(c[:a])
            cur["insert"].append(c[a:])
        r = {}
        for seg in ("free", "insert"):
            r[f"tau_ext_{seg}"] = segment_stats(np.concatenate(tau[seg]))
            r[f"current_{seg}"] = segment_stats(np.concatenate(cur[seg]))
        tau_th = 1.3 * np.array(r["tau_ext_insert"]["p99.9"])
        idx = items[0][1][f"{arm}_arm_idx"]
        tau_th = np.minimum(tau_th, 0.5 * limits[idx])
        r["candidate_tau_th"] = tau_th.round(3).tolist()
        r["candidate_i_th"] = (1.3 * np.array(r["current_insert"]["p99.9"])).round(3).tolist()
        free = r["tau_ext_free"].get("p99.9")
        if free:
            r["margin_vs_free_noise"] = (tau_th / np.maximum(np.array(free), 1e-6)).round(2).tolist()
        report[arm] = r
    return report


def make_fk(urdf: Path, insert_hand: str):
    try:
        import rby1_sdk as rby
        import rby1_sdk.dynamics as dyn
    except ImportError:
        return None, None
    robot = dyn.Robot(dyn.load_robot_from_urdf(str(urdf), "base"))
    names = list(rby.Model_M().robot_joint_names)
    state = robot.make_state(["base", f"ee_{insert_hand}"], names)
    limit = np.asarray(robot.get_limit_torque(state))

    def ee_pos(q: np.ndarray) -> np.ndarray:
        state.set_q(q)
        robot.compute_forward_kinematics(state)
        return np.asarray(robot.compute_transformation(state, 0, 1))[:3, 3]

    return ee_pos, limit


def ee_speed(items: list[tuple[dict, dict]], ee_pos) -> dict:
    if ee_pos is None:
        return {}
    speeds = []
    for meta, z in _validated(items):
        a = meta["align_start_frame"]
        p = np.array([ee_pos(q) for q in z["position"][a:]])
        if len(p) > 1:
            dt = np.diff(z["state_time"][a:].astype(np.float64))
            speeds.append(np.linalg.norm(np.diff(p, axis=0), axis=1) / dt)
    if not speeds:
        return {}
    v = np.concatenate(speeds)
    return {
        "p50": float(np.percentile(v, 50)),
        "p99": float(np.percentile(v, 99)),
        "max": float(v.max()),
        "candidate_v_port": float(1.2 * np.percentile(v, 99)),
    }


@dataclass(frozen=True)
class Recorded:
    """One episode: dataset state/action (16D) and the sidecar q26 of the same frames."""

    index: int
    align: int | None
    state: np.ndarray
    action: np.ndarray
    q: np.ndarray


def _dist(values) -> dict:
    v = np.asarray(values, dtype=np.float64).ravel()
    if not len(v):
        return {}
    out = {f"p{p}": float(np.percentile(v, p)) for p in (0.1, 1, 50, 99, 99.9)}
    return {**out, "min": float(v.min()), "max": float(v.max()), "n": len(v)}


def _settled(command: np.ndarray, closed: bool, frames: int = 15) -> np.ndarray:
    """Frames whose binary command has been the same for `frames` frames (jaws stopped)."""
    side = command < 0.5 if closed else command >= 0.5
    run = np.zeros(len(side), dtype=int)
    for t in range(len(side)):
        run[t] = run[t - 1] + 1 if side[t] and t else int(side[t])
    return run > frames


def _midpoint(low: dict, high: dict) -> float | None:
    """Halfway between the upper tail of one group and the lower tail of the other."""
    if not low or not high or low["p99.9"] >= high["p0.1"]:
        return None
    return round((low["p99.9"] + high["p0.1"]) / 2, 4)


def grip(episodes: list[Recorded], empty: list[Recorded]) -> dict:
    """Measured gripper (1 open, 0 closed). In the insert segment hand B holds and hand A has let go."""
    groups = {k: [] for k in ("left_holding", "left_open", "right_holding", "right_released", "left_empty")}
    for ep in episodes:
        a = ep.align
        left, right = ep.state[:, 15], ep.state[:, 14]
        groups["left_holding"].append(left[a:])
        groups["right_released"].append(right[a:])
        groups["left_open"].append(left[_settled(ep.action[:, 15], closed=False)])
        before = _settled(ep.action[:, 14], closed=True)
        before[a:] = False
        groups["right_holding"].append(right[before])
    for ep in empty:
        groups["left_empty"].append(ep.state[_settled(ep.action[:, 15], closed=True), 15])
    stats = {k: _dist(np.concatenate(v)) if v else {} for k, v in groups.items()}
    close = _midpoint(stats["left_holding"], stats["left_open"])
    opened = _midpoint(stats["right_holding"], stats["right_released"])
    empty_th = _midpoint(stats["left_empty"], stats["left_holding"])
    notes = []
    if close is None:
        notes.append("left holding and open values overlap or are missing")
    if opened is None:
        notes.append("right holding and released values overlap or are missing")
    if empty_th is None:
        notes.append("no separable empty-close sample (--empty-episodes); keep empty: null")
    if None not in (close, opened) and not (
        (empty_th is None or 0 <= empty_th < close) and 0 <= close < opened <= 1
    ):
        notes.append("candidates violate 0 <= empty < close < opened <= 1")
    return {"stats": stats, "close": close, "opened": opened, "empty": empty_th, "notes": notes}


def motion(episodes: list[Recorded]) -> dict:
    """Step and tracking in the insert segment, where the executor applies them (docs/08 §1 #6, #9)."""
    steps, tracking = [], []
    for ep in episodes:
        a = ep.align
        cmd = ep.action[a:, :14]
        steps.append(np.abs(np.diff(cmd, axis=0)))
        tracking.append(np.abs(ep.state[a + 1 :, :14] - cmd[:-1]))
    if not steps:
        return {}
    step, track = np.concatenate(steps), np.concatenate(tracking)
    p_step, p_track = np.percentile(step, 99.9, axis=0), np.percentile(track, 99.9, axis=0)
    return {
        "step_p99.9": p_step.round(5).tolist(),
        "tracking_p99.9": p_track.round(5).tolist(),
        "candidate_step_rad": (1.5 * p_step).round(5).tolist(),
        "candidate_tracking_rad": (2.0 * p_track).round(5).tolist(),
    }


def port_geometry(episodes: list[Recorded], port, model, *, margin=0.01, right_margin=0.02) -> dict:
    """Insert-segment geometry in the calibrated port frame. Rotation is relative to the mouth pose."""
    start_pos, start_rot, end_rot, excess, lateral = [], [], [], [], []
    left_pts, right_pts, seated = [], [], []
    for ep in episodes:
        a = ep.align
        measured = np.stack([port.error(model.fk(q)) for q in ep.q[a:]])
        targets = [model.target(q, act) for q, act in zip(ep.q[a:], ep.action[a:], strict=True)]
        commanded = np.stack([port.error(model.fk(t))[:3] for t in targets])
        start_pos.append(measured[0, :3])
        start_rot.append(measured[0, 3:])
        end_rot.append(measured[-1, 3:])
        excess.append(commanded[:, 2].max() - port.depth)
        seated.append(measured[-1, 2] - port.depth)
        left_pts.append(np.concatenate((measured[:, :3], commanded)))
        right_pts.append(np.stack([model.fk(t, right=True)[:3, 3] for t in targets]))
        if len(commanded) > 10:
            lateral.append(np.abs(commanded[10:] - commanded[:-10]))
    if not episodes:
        return {}
    start_pos, start_rot, end_rot = map(np.stack, (start_pos, start_rot, end_rot))
    left, right = np.concatenate(left_pts), np.concatenate(right_pts)
    distance = np.linalg.norm(start_pos, axis=1)
    near = float(np.percentile(distance, 95))
    worst = float(max(excess))
    deg = np.degrees
    angles = {
        "tilt_deg": _dist(deg(np.linalg.norm(start_rot[:, :2], axis=1))),
        "roll_deg": _dist(deg(np.abs(start_rot[:, 2]))),
        "per_axis_deg": {axis: _dist(deg(start_rot[:, i])) for i, axis in enumerate("xyz")},
        "seated_tilt_deg": _dist(deg(np.linalg.norm(end_rot[:, :2], axis=1))),
        "by_episode": {
            ep.index: deg(r).round(3).tolist() for ep, r in zip(episodes, start_rot, strict=True)
        },
    }
    out = {
        "align_start_distance_m": _dist(distance),
        "align_start_angle": angles,
        "commanded_depth_beyond_seat_m": _dist(excess),
        "measured_seat_minus_depth_m": _dist(seated),
        "candidate_near_m": round(near, 4),
        "candidate_far_m": round(1.6 * near, 4),
        "candidate_over_insertion_m": round(max(0.001, 1.2 * worst), 4),
        "candidate_left_min_m": (left.min(0) - margin).round(4).tolist(),
        "candidate_left_max_m": (left.max(0) + margin).round(4).tolist(),
        "candidate_right_min_m": (right.min(0) - right_margin).round(4).tolist(),
        "candidate_right_max_m": (right.max(0) + right_margin).round(4).tolist(),
    }
    if lateral:
        proxy = np.percentile(np.concatenate(lateral), 90, axis=0).clip(0.001, 0.005)
        out["proxy_scale_m"] = proxy.round(4).tolist()
    return out


def full_task(episodes: list[Recorded], port, model, *, margin=0.01, right_margin=0.02) -> dict:
    """Whole episodes, measured and commanded: hand B in the port frame, hand A in the base frame."""
    if not episodes:
        return {}
    left, right = [], []
    for ep in episodes:
        poses = [*ep.q, *(model.target(q, act) for q, act in zip(ep.q, ep.action, strict=True))]
        left.append(np.stack([port.error(model.fk(q))[:3] for q in poses]))
        right.append(np.stack([model.fk(q, right=True)[:3, 3] for q in poses]))
    left, right = np.concatenate(left), np.concatenate(right)
    lengths = [len(ep.q) for ep in episodes]
    return {
        "left_min_m": (left.min(0) - margin).round(4).tolist(),
        "left_max_m": (left.max(0) + margin).round(4).tolist(),
        "right_min_m": (right.min(0) - right_margin).round(4).tolist(),
        "right_max_m": (right.max(0) + right_margin).round(4).tolist(),
        "max_steps": int(np.ceil(1.2 * np.percentile(lengths, 95))),
        "episode_frames": _dist(lengths),
    }


def safety_candidates(
    forces: dict, speed: dict, grips: dict, motions: dict, geometry: dict, manifest, whole: dict | None = None
) -> dict:
    """Same keys as configs/safety.yaml. None where the data could not support a value."""

    def arm(key):
        return {side: forces.get(side, {}).get(key) for side in ("right", "left")}

    def split(values):
        return None if values is None else {"right": values[:7], "left": values[7:]}

    scale = (manifest or {}).get("suggested_scale_m")
    return {
        "limits": {
            "torque_nm": arm("candidate_tau_th"),
            "current_a": arm("candidate_i_th"),
            "tracking_rad": split(motions.get("candidate_tracking_rad")),
            "step_rad": split(motions.get("candidate_step_rad")),
            "port_speed_mps": speed.get("candidate_v_port"),
            "left_min_m": geometry.get("candidate_left_min_m"),
            "left_max_m": geometry.get("candidate_left_max_m"),
            "right_min_m": geometry.get("candidate_right_min_m"),
            "right_max_m": geometry.get("candidate_right_max_m"),
            "over_insertion_m": geometry.get("candidate_over_insertion_m"),
        },
        "gate": {
            "close": grips.get("close"),
            "opened": grips.get("opened"),
            "empty": grips.get("empty"),
            "near_m": geometry.get("candidate_near_m"),
            "far_m": geometry.get("candidate_far_m"),
        },
        "residual": {
            "action_scale_m": scale if scale is not None else geometry.get("proxy_scale_m"),
            "action_scale_source": "precompute manifest" if scale is not None else "proxy (no π0.5)",
        },
        "full_task": {key: (whole or {}).get(key) for key in
                      ("left_min_m", "left_max_m", "right_min_m", "right_max_m", "max_steps")},
    }


def load_recorded(dataset_root: Path, review, meta_dir: Path, indices: list[int], *, align=True) -> list:
    from rby1_resfit.data.qa_episodes import read_frames

    out = []
    for i in indices:
        frames = read_frames(dataset_root, review.records[i])
        meta = json.loads((meta_dir / f"episodes/episode_{i:06d}.json").read_text())
        if meta.get("mock") is not False or (meta.get("robot_model"), meta.get("robot_version")) != ("m", "1.2"):
            raise SystemExit(f"episode {i}: expected a real Model M 1.2 recording")
        with np.load(meta_dir / f"torque/episode_{i:06d}.npz", allow_pickle=False) as z:
            q = np.asarray(z["position"], dtype=np.float64)
        state = np.asarray(frames["observation.state"].to_pylist(), dtype=np.float64)
        action = np.asarray(frames["action"].to_pylist(), dtype=np.float64)
        if q.shape != (len(state), 26) or not np.isfinite(q).all():
            raise SystemExit(f"episode {i}: sidecar q26 does not match the frames")
        out.append(Recorded(i, meta["align_start_frame"] if align else None, state, action, q))
    return out


def export_frames(
    dataset_root: Path, repo_id: str, items: list[tuple[dict, dict]], out: Path, hand: str
) -> list[str]:
    from lerobot.datasets.lerobot_dataset import LeRobotDataset
    from PIL import Image

    ds = LeRobotDataset(repo_id, root=dataset_root)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for meta, _ in items:
        a = meta.get("align_start_frame")
        ep = ds.meta.episodes[meta["episode_index"]]
        if type(a) is not int or not 0 <= a < ep["length"] or ep["length"] != meta["num_frames"]:
            continue
        for off in (-15, 0, 15):
            f = int(np.clip(a + off, 0, ep["length"] - 1))
            item = ds[ep["dataset_from_index"] + f]
            for cam in (f"observation.images.{hand}", "observation.images.front"):
                if cam not in item:
                    continue
                img = (item[cam].permute(1, 2, 0).numpy() * 255).clip(0, 255).astype(np.uint8)
                path = (
                    out
                    / f"ep{meta['episode_index']:03d}_f{f:04d}_{'align' if off == 0 else f'{off:+d}'}_{cam.split('.')[-1]}.png"
                )
                Image.fromarray(img).save(path)
                written.append(str(path))
    return written


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset-root", type=Path, required=True)
    ap.add_argument("--meta-dir", type=Path)
    ap.add_argument("--repo-id", default="local/rby1_connector_pilot")
    ap.add_argument("--frames-out", type=Path)
    ap.add_argument("--urdf", type=Path, default=DEFAULT_URDF)
    ap.add_argument("--episodes", type=lambda s: [int(x) for x in s.split(",")])
    ap.add_argument("--port", type=Path, help="port.npz from calibrate_port (geometry, angles, over_insertion)")
    ap.add_argument(
        "--empty-episodes",
        type=lambda s: [int(x) for x in s.split(",")],
        default=[],
        help="real episodes where hand B closed without the connector (g_empty)",
    )
    ap.add_argument("--base-manifest", type=Path, help="precompute manifest.json with suggested_scale_m")
    args = ap.parse_args()
    meta_dir = session_meta_dir(args.dataset_root, args.meta_dir)
    review = review_episodes(args.dataset_root, meta_dir=meta_dir)
    indices = list(range(len(review.records))) if args.episodes is None else sorted(set(args.episodes))
    if not indices or indices[0] < 0 or indices[-1] >= len(review.records):
        raise SystemExit("unknown episode index")
    excluded = {i: reason for i, reason in review.excluded.items() if i in indices}
    items = load_meta(meta_dir, indices, excluded)
    approved = [(m, z) for m, z in items if m["episode_index"] not in excluded]
    hand = "left"
    print("Excluded from candidate calculations:", excluded)

    print("## 1. timing")
    timings = {m["episode_index"]: timing(m, z) for m, z in items}
    for ep, t in timings.items():
        print(
            ep,
            t,
            "align_start_frame=",
            next(m.get("align_start_frame") for m, _ in items if m["episode_index"] == ep),
        )

    if approved and args.urdf.read_bytes() != DEFAULT_URDF.read_bytes():
        raise SystemExit("Model M 1.2 torque candidates require the matching project URDF")
    ee_pos, limit = make_fk(args.urdf, hand) if approved else (None, None)
    if ee_pos is None:
        print("No approved real samples or missing SDK. Skipping all candidates.")
    print("## 3. force (hand B =", hand, ")")
    forces = force(approved, limit)
    for arm, r in forces.items():
        print(arm, "tau_ext insert p99.9", r["tau_ext_insert"].get("p99.9"))
        print(arm, "candidate tau_th", r["candidate_tau_th"], "candidate i_th", r["candidate_i_th"])
        print(arm, "margin vs free-space noise", r.get("margin_vs_free_noise"))
    print("## 4. hand B EE speed (insert segment)")
    speed = ee_speed(approved, ee_pos)
    print(speed)

    grips, motions, geometry, whole = {}, {}, {}, {}
    if approved and ee_pos is not None:
        ids = [m["episode_index"] for m, _ in _validated(approved)]
        recorded = load_recorded(args.dataset_root, review, meta_dir, ids)
        empty = load_recorded(args.dataset_root, review, meta_dir, args.empty_episodes, align=False)
        print("## 5. grip (measured, 1 open)")
        grips = grip(recorded, empty)
        print({k: grips[k] for k in ("close", "opened", "empty", "notes")})
        print("## 6. step / tracking (insert segment)")
        motions = motion(recorded)
        print(motions)
        if args.port:
            from rby1_resfit.executor.kinematics import ModelM, Port

            print("## 7. port geometry and alignment-start angle error")
            geometry = port_geometry(recorded, Port.load(args.port), ModelM())
            print({k: v for k, v in geometry.items() if k != "align_start_angle"})
            print("align-start tilt (deg)", geometry["align_start_angle"]["tilt_deg"])
            print("align-start roll (deg)", geometry["align_start_angle"]["roll_deg"])
            print("## 8. full task box and max_steps (whole episodes)")
            full = {m["episode_index"] for m, _ in approved if m.get("demo_type") == "full"}
            whole = full_task([r for r in recorded if r.index in full], Port.load(args.port), ModelM())
            print(whole)
        else:
            print("## 7-8. skipped: --port port.npz is required for geometry, angles and the full-task box")
    manifest = json.loads(args.base_manifest.read_text()) if args.base_manifest else None
    if manifest and args.port:
        from rby1_resfit.executor.kinematics import Port

        if manifest.get("calibration_id") != Port.load(args.port).id:
            raise ValueError("Manifest uses a different port calibration")
    candidates = safety_candidates(forces, speed, grips, motions, geometry, manifest, whole)
    print("## safety.yaml candidates (not approved)")
    print(json.dumps(candidates, indent=2, ensure_ascii=False))

    frames = []
    if args.frames_out and items:
        frames = export_frames(args.dataset_root, args.repo_id, items, args.frames_out, hand)
        print(f"## 2. alignment frames: {len(frames)} PNG in {args.frames_out}")

    report = {
        "timing": timings,
        "force": forces,
        "ee_speed": speed,
        "grip": grips,
        "motion": motions,
        "port_geometry": geometry,
        "safety_candidates": candidates,
        "port_calibration": str(args.port) if args.port else None,
        "frames": frames,
        "qa_approved_ids": [m["episode_index"] for m, _ in approved],
        "excluded": excluded,
        "candidate_only": True,
        "speed_clock": "state_time",
    }
    out = meta_dir / "pilot_report.json"
    out.write_text(json.dumps(report, indent=2, allow_nan=False))
    print("report:", out)


if __name__ == "__main__":
    main()
