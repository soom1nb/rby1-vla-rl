"""Build a reference catalogue from reviewed demos. This module never moves the arms."""

import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

from ..data.qa_episodes import read_frames, review_episodes, task_prompts
from ..data.session_paths import session_meta_dir
from ..executor.kinematics import ModelM, Port, finite
from ..executor.stage_detector import StageDetector
from ..safety.checks import Rejected


def task() -> str:
    return task_prompts()[0]


def signature(q, state):
    # Identical reset poses must not become new held-out starts under another ID.
    return hashlib.sha256(
        np.r_[q[4:24], state[14:]].astype("<f8").tobytes()
    ).hexdigest()


def entry(model, port, q, state, episode, frame):
    q, state = finite(q, (26,)), finite(state, (16,))
    if not np.allclose(q[model.arms], state[:14], atol=1e-5, rtol=0):
        raise ValueError("Start arms differ from the sidecar")
    if np.any((state[14:] < 0) | (state[14:] > 1)):
        raise ValueError("Bad gripper reference")
    key = signature(q, state)
    return {
        "id": key[:16],
        "seed": int(key[:8], 16),
        "episode": episode,
        "frame": frame,
        "q": q.tolist(),
        "state": state.tolist(),
        "port_error": port.error(model.fk(q)).tolist(),
    }


def build(root, port, rule, split, *, exclude=None, meta_dir=None):
    if split == "evaluation" and not exclude:
        raise ValueError("Provide training references for exclusion")
    if exclude and exclude["rule"] != asdict(rule):
        raise ValueError("Training and evaluation alignment rules differ")
    model = ModelM()
    meta_dir = session_meta_dir(root, meta_dir)
    review = review_episodes(root, meta_dir=meta_dir)
    excluded = {item["seed"] for item in exclude["starts"]} if exclude else set()
    refs, skipped = [], dict(review.excluded)
    for meta in review.approved:
        i, frame = meta["episode_index"], meta["align_start_frame"]
        if meta["task"] != task():
            raise ValueError(f"Different task in episode {i}")
        frames = read_frames(root, review.records[i])
        states = np.asarray(frames["observation.state"].to_pylist())
        with np.load(meta_dir / meta["torque_file"], allow_pickle=False) as data:
            positions = data["position"]
        gate = StageDetector(rule, require_regrasp=meta["demo_type"] == "full")
        # The operator annotation can lead the stable gate by a few frames.
        first = None
        for j in range(min(len(states), frame + 16)):
            if gate.update(states[j], port.error(model.fk(positions[j]))[:3]):
                first = j
                break
        if first is None or first >= len(states) - 1 or abs(first - frame) > 15:
            skipped[i] = "review handover / alignment boundary"
            continue
        ref = entry(model, port, positions[first], states[first], i, first)
        if ref["seed"] in excluded:
            skipped[i] = "duplicate or training pose"
            continue
        excluded.add(ref["seed"])
        refs.append(ref)
    if not refs:
        raise ValueError(
            f"No usable {split} starts. Check annotations and split: {skipped}"
        )
    return {
        "split": split,
        "rule": asdict(rule),
        "task": task(),
        "calibration_id": port.id,
        "starts": refs,
        "skipped": skipped,
        "excluded_seeds": sorted(x["seed"] for x in exclude["starts"])
        if exclude
        else [],
    }


def load(path, split, model, port):
    data = json.loads(path.read_text())
    if (
        data["split"] != split
        or data["task"] != task()
        or data["calibration_id"] != port.id
        or not data["starts"]
    ):
        raise ValueError("Incorrect start split, task or calibration")
    used = set(data["excluded_seeds"])
    if split == "evaluation" and not used:
        raise ValueError("Missing training exclusion list")
    for ref in data["starts"]:
        expected = entry(
            model, port, ref["q"], ref["state"], ref["episode"], ref["frame"]
        )
        if (
            ref["id"] != expected["id"]
            or ref["seed"] != expected["seed"]
            or ref["seed"] in used
            or not np.allclose(ref["port_error"], expected["port_error"])
        ):
            raise ValueError("Altered, duplicate or training reference")
        used.add(ref["seed"])
    return data


def deviation(obs, ref, model):
    pose = model.fk(obs.q)
    goal = model.fk(np.asarray(ref["q"]))
    return np.array(
        [
            np.linalg.norm(pose[:3, 3] - goal[:3, 3]),
            Rotation.from_matrix(goal[:3, :3].T @ pose[:3, :3]).magnitude(),
            np.max(np.abs(obs.state[:14] - np.asarray(ref["state"][:14]))),
            np.max(np.abs(obs.state[14:] - np.asarray(ref["state"][14:]))),
        ]
    )


class StartCheck:
    """Observe a manual reset and reject an unmatched pose before any command."""

    def __init__(self, ref, tolerances, model):
        self.ref = ref
        self.model = model
        self.errors = []
        self.tolerances = finite(tolerances, (4,))
        if np.any(self.tolerances <= 0):
            raise ValueError("Expected measured positive start tolerances")

    def __call__(self, obs):
        errors = deviation(obs, self.ref, self.model)
        self.errors.append([float(e) if np.isfinite(e) else None for e in errors])  # the log is strict JSON
        if not np.isfinite(errors).all() or np.any(errors > self.tolerances):
            raise Rejected(f"Manual reset outside tolerance [m,rad,rad,grip]: {errors}")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--meta-dir", type=Path)
    p.add_argument("--calibration", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--split", required=True, choices=("train", "evaluation"))
    p.add_argument("--exclude", type=Path, help="Training start catalogue")
    p.add_argument("--safety", type=Path, required=True, help="safety.yaml: its gate is the alignment rule")
    args = p.parse_args()
    from ..safety.config import load_safety

    port = Port.load(args.calibration)
    rule = load_safety(args.safety).rule
    exclude = load(args.exclude, "train", ModelM(), port) if args.exclude else None
    data = build(
        args.root, port, rule, args.split, exclude=exclude, meta_dir=args.meta_dir
    )
    with args.output.open("x") as f:
        json.dump(data, f, indent=2, allow_nan=False)
    print(f"Saved {len(data['starts'])} references. Skipped: {data['skipped']}")


if __name__ == "__main__":
    main()
