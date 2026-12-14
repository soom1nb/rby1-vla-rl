"""Pilot recording report (docs/05 §7, docs/08 §4). Offline: reads files only, never connects to the robot.

python -m rby1_resfit.tools.pilot_report --dataset-root DIR [--meta-dir DIR] [--repo-id ID]
    [--frames-out DIR] [--urdf PATH] [--episodes 0,1,2]

1. timing   : real fps / dropped frames from the sidecar wall clock, get_observation calls per frame
2. alignment: PNG frames around align_start_frame (hand B wrist + front) for visual check
3. force    : |tau - gravity| and |current| per joint, free (before align) vs insert (align..end),
              threshold candidates = 1.3 x p99.9(insert), capped at 0.5 x URDF torque limit
4. speed    : hand B EE speed (FK of ee_left, measured state_time) p99, v_port = 1.2 x p99

Only actual, explicitly successful, QA-approved Model M 1.2 data can yield
candidates. Mock and failed recordings can still have timing and PNG diagnostics.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from zipfile import BadZipFile

import numpy as np

from rby1_resfit.data.qa_episodes import review_episodes, validate_episode
from rby1_resfit.data.validate_samples import timing, validate_samples, validate_timing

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
            validate_samples(meta, z)
            validate_timing(meta, z)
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
    args = ap.parse_args()
    meta_dir = args.meta_dir or Path(f"{args.dataset_root}_resfit_meta")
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

    frames = []
    if args.frames_out and items:
        frames = export_frames(args.dataset_root, args.repo_id, items, args.frames_out, hand)
        print(f"## 2. alignment frames: {len(frames)} PNG in {args.frames_out}")

    report = {
        "timing": timings,
        "force": forces,
        "ee_speed": speed,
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
