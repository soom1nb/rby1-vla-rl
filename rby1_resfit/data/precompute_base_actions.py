"""Build one immutable replay set from approved LeRobot v3 insertion segments."""

import argparse
import json
import os
from dataclasses import asdict
from pathlib import Path

import numpy as np

from ..executor.kinematics import ModelM, Port
from ..executor.pi05_client import CAMERAS, PREFIX, ChunkPolicy, Pi05, wrist
from ..executor.stage_detector import Rule, StageDetector
from ..rl.replay import Episode
from .qa_episodes import JOINTS, select_episodes, validate_episode

RL_CONFIG = Path(__file__).resolve().parents[1] / "configs/rl.yaml"

def convert_episode(dataset, meta, q, model, port, infer, checkpoint_id, rotation_axes=(), rule=None):
    """Alg1 L1 (demo buffer): frozen π0.5 a_base on the online k=20 schedule. Full demos need the regrasp first."""
    validate_episode(meta)
    for key in ("observation.state", "action"):
        if dataset.meta.features[key]["names"] != JOINTS:
            raise ValueError(f"Wrong joint order for {key}")
    n = meta["num_frames"]
    if len(dataset) != n or q.shape != (n, 26) or not np.isfinite(q).all():
        raise ValueError("Dataset, sidecar and q26 must agree")
    policy = ChunkPolicy(infer, meta["task"])
    start = meta["align_start_frame"]
    gate = StageDetector(rule or Rule(), require_regrasp=meta["demo_type"] == "full")
    boundary = None
    records, commands, errors = [], [], []
    for i in range(n):
        frame = dataset[i]
        if int(frame["episode_index"]) != meta["episode_index"] or int(frame["frame_index"]) != i:
            raise ValueError("Unexpected episode or discontinuous frames")
        state = np.asarray(frame["observation.state"], dtype=np.float32)
        if state.shape != (16,) or not np.allclose(state[:14], q[i, model.arms], atol=1e-5, rtol=0):
            raise ValueError("Measured arm positions disagree with q26 sidecar")
        if boundary is None and gate.update(state, port.error(model.fk(q[i]))[:3]):
            boundary = i
        if i < start:
            continue
        images = {k: frame[f"observation.images.{k}"] for k in CAMERAS}
        base = policy.action(state, images) if i < n - 1 else records[-1][1].copy()
        pose, inverse, R = model.features(q[i], base, port, rotation_axes)
        records.append((state, base, wrist(images), pose, inverse, R))
        if i < n - 1:
            action = np.asarray(frame["action"], dtype=np.float32)
            commands.append(action)
            p_demo = model.fk(model.target(q[i], action))[:3, 3]
            p_base = model.fk(model.target(q[i], base))[:3, 3]
            errors.append(port.axes.T @ (p_demo - p_base))
    # Final frame is the terminal observation, never an action into the next episode.
    state, base, images, pose_error, jpinv, rotation = map(np.stack, zip(*records, strict=True))
    reward = np.zeros(len(commands), np.float32)
    reward[-1] = 1
    ep = Episode(
        state=state,
        base=base,
        images=images,
        action=np.stack(commands),
        reward=reward,
        pose_error=pose_error,
        jpinv=jpinv,
        rotation=rotation,
        checkpoint_id=checkpoint_id,
        calibration_id=port.id,
        episode_id=f"demo_{meta['episode_index']:06d}",
        source="demo",
        terminated=True,
        truncated=False,
        chunk_idx=np.arange(len(commands)) // PREFIX,
    )
    return ep, boundary, np.stack(errors)


def build(root, output, port, infer, checkpoint_id, *, meta_dir=None, rotation_axes=(), rule=None):
    os.environ["HF_HUB_OFFLINE"] = os.environ["HF_DATASETS_OFFLINE"] = "1"
    from lerobot.datasets.lerobot_dataset import LeRobotDataset

    root = Path(root).resolve(strict=True)
    output = Path(output).resolve()
    sidecars = Path(meta_dir).resolve(strict=True) if meta_dir else root.with_name(root.name + "_resfit_meta")
    selected = select_episodes(root, meta_dir=sidecars)
    if isinstance(infer, Pi05) and infer.checkpoint_id != checkpoint_id:
        raise ValueError("Specify the same frozen checkpoint ID in the client and dataset")
    if any(output.is_relative_to(d) for d in (root, sidecars)):
        raise ValueError("Output must be separate from source and sidecars")
    if not checkpoint_id.strip() or len({m["task"] for m in selected}) != 1:
        raise ValueError("Require one task and an explicit frozen policy checkpoint ID")
    model = ModelM()
    output.mkdir(parents=True, exist_ok=False)
    records, errors = [], []
    for meta in selected:
        i = meta["episode_index"]
        ds = LeRobotDataset(meta["repo_id"], root=root, episodes=[i])
        with np.load(sidecars / meta["torque_file"], allow_pickle=False) as data:
            ep, boundary, err = convert_episode(
                ds, meta, data["position"], model, port, infer, checkpoint_id, rotation_axes, rule
            )
        start = meta["align_start_frame"]
        if boundary is None or boundary >= meta["num_frames"] - 1:
            raise ValueError(f"Episode {i}: no usable automatic alignment after the required handover")
        mismatch = abs(boundary - start) > 15
        if mismatch and not meta.get("note", "").strip():
            raise ValueError(
                f"Episode {i}: review alignment mismatch (key={start}, rule={boundary}) and add note"
            )
        ep.save(output / (ep.episode_id + ".npz"))
        errors.append(err)
        records.append(
            {
                "id": ep.episode_id,
                "start": start,
                "automatic": boundary,
                "review": mismatch,
                "transitions": len(ep),
            }
        )
    scale = np.percentile(np.abs(np.concatenate(errors)), 90, axis=0).clip(0.001, 0.005)
    manifest = {
        "checkpoint_id": checkpoint_id,
        "calibration_id": port.id,
        "prefix": PREFIX,
        "alignment_rule": asdict(rule or Rule()),
        "rotation_axes": list(rotation_axes),
        "task": selected[0]["task"],
        "episodes": records,
        "suggested_scale_m": scale.tolist(),
    }
    # Published last. Never train on a half-written directory.
    with (output / "manifest.json").open("x") as fh:
        json.dump(manifest, fh, indent=2, allow_nan=False)
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", required=True, type=Path)
    p.add_argument("--meta-dir", type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--calibration", required=True, type=Path)
    p.add_argument("--checkpoint-id", required=True)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=5555)
    p.add_argument("--rl-config", type=Path, default=RL_CONFIG, help="rotation_axes must match the learner")
    p.add_argument("--safety", type=Path, help="safety.yaml: its gate thresholds (default: Rule())")
    args = p.parse_args()
    import yaml

    axes = tuple(yaml.safe_load(args.rl_config.read_text())["learner"].get("rotation_axes", ()))
    rule = None
    if args.safety:
        from ..safety.config import load_safety

        rule = load_safety(args.safety).rule
    port = Port.load(args.calibration)
    infer = Pi05(args.host, args.port, checkpoint_id=args.checkpoint_id)
    infer.ping()
    manifest = build(
        args.root, args.output, port, infer, args.checkpoint_id, meta_dir=args.meta_dir, rotation_axes=axes, rule=rule
    )
    print(f"Saved {len(manifest['episodes'])} demos. Suggested XYZ scale (m) {manifest['suggested_scale_m']}")


if __name__ == "__main__":
    main()
