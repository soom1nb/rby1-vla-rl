"""Operator-paced attempts. Mock by default. No automatic reset or hardware startup."""

import argparse
import fcntl
import json
import os
import time
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path

import numpy as np
import torch
import yaml

from ..rl.learner import Learner, LearnerConfig
from ..rl.train import CONFIG, Schedule, Trainer, digest, train
from ..safety.checks import Rejected, check
from ..safety.config import CONFIGS, Site
from ..safety.watchdog import Watchdog
from ..tools.episode_logger import EpisodeVideo
from ..tools.sample_starts import StartCheck
from ..tools.sample_starts import load as load_catalogue
from .episode_runner import collect
from .evaluation import BlindSchedule
from .exchange import Exchange
from .kinematics import ModelM, Port
from .operator_keys import Operator
from .pi05_client import ChunkPolicy, Pi05, wrist
from .run import Mock, mock_setup
from .session import BaseOnly
from .stage_detector import Rule
from .stages import stage_session


def mock_state(model, seed):
    port, limits, policy = mock_setup(model)
    cfg = LearnerConfig(hidden_dim=32, embed_dim=16, ensemble_size=2)
    demo = collect(
        Mock(model),
        policy,
        Learner(cfg),
        model,
        port,
        limits,
        mode="base_only",
        rng=None,
        episode_id="demo",
        checkpoint_id="mock-only",
    )
    trainer = Trainer(
        [demo],
        cfg,
        Schedule(batch_size=4, learning_starts=5, critic_warmup=1, capacity=5000),
        synthetic=True,
        seed=seed,
    )
    trainer.task = policy.prompt
    return port, limits, policy, trainer


class FullMock(Mock):
    def observe(self):
        # Script only the measured gripper sequence, with the EE always near
        # the port to test that the first left grasp cannot trigger correction.
        self.state[14:] = [0.0, 1.0] if 1 <= self.count <= 3 else [1.0, 0.0]
        return super().observe()


def dry_check(hw, site, model, port, policy, agent, count, base_only):
    """Read-only 30 Hz target diagnostics, never open a stream or append replay."""
    results = []
    for _ in range(count):
        start = time.monotonic()
        obs = hw.read()
        base = policy.action(obs.state, obs.images)
        if time.monotonic() - obs.timestamp >= site.limits.max_age:
            obs = hw.read()
        proposal = base.copy()
        if not base_only:
            proposal, _ = agent.act(
                obs.state,
                base,
                wrist(obs.images),
                *model.features(obs.q, base, port),
                mode="eval",
            )
        age = time.monotonic() - obs.timestamp
        check(
            model,
            port,
            obs,
            obs.state,
            proposal,
            site.limits,
            age=age,
            pause=policy.latency,
        )
        results.append((age, policy.latency))
        time.sleep(max(0, start + 1 / 30 - time.monotonic()))
    return {
        "dry": True,
        "samples": count,
        "p99_seconds_age_latency": np.percentile(results, 99, axis=0).tolist(),
    }


def _equipment(args, model):
    if not args.real and not args.dry:
        if any(
            (args.checkpoint, args.demos, args.calibration, args.safety, args.robot)
        ):
            raise ValueError("Do not mix mock and site assets")
        port, limits, policy, trainer = mock_state(model, args.seed)
        return port, limits, policy, trainer.learner, trainer, "mock-only", None, None
    if not all((args.robot, args.safety, args.calibration)):
        raise ValueError("Need --robot, --safety and --calibration")
    cfg = yaml.safe_load(args.robot.read_text())
    if cfg["insert_hand"] != "left" or cfg["dataset"]["fps"] != 30:
        raise Rejected("Require left insertion at 30 Hz")
    expected = yaml.safe_load((CONFIGS / "robot.yaml").read_text())["task_prompt"]
    if cfg["task_prompt"] != expected:
        raise Rejected("Stale site task. Check regrasp instruction before running.")
    port = Port.load(args.calibration)
    policy_id = yaml.safe_load(args.safety.read_text())["checkpoint_id"]
    if not policy_id or args.checkpoint_id and args.checkpoint_id != policy_id:
        raise Rejected("Missing or mismatched frozen π0.5 ID")
    site = Site.load(args.safety, port.id, policy_id, real=args.real)
    if args.max_steps > site.max_steps:
        raise Rejected("Requested duration exceeds approval")
    if args.mode == "base_only" and not args.checkpoint:
        infer = Pi05(args.host, args.port, site.timeout_ms, policy_id)
        infer.ping()
        return (
            port,
            site.limits,
            ChunkPolicy(infer, expected),
            BaseOnly(site),
            None,
            None,
            site,
            cfg,
        )
    if not args.checkpoint:
        raise ValueError("Need --checkpoint for residual modes")
    data = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
    if data["setup"][0] != policy_id:
        raise Rejected("Wrong π0.5 policy")
    policy_id, cal_id = data["setup"]
    if data["synthetic"] is not False or cal_id != port.id or data["task"] != expected:
        raise Rejected("Wrong calibration, task or synthetic checkpoint")
    if data.get("alignment_rule") != asdict(site.rule):
        raise Rejected(
            "Rebuild demonstrations and checkpoint with the site alignment rule"
        )
    if args.real and args.mode == "train" and not args.learner:
        if not args.demos:
            raise ValueError("Training requires --demos for replay and updates")
        online = args.run / "online"
        online.mkdir(exist_ok=True)
        # Rebuild the immutable replay and recover pending episodes before
        # touching hardware. Resume checks hashes, schema and episode order.
        trainer = train(
            args.demos,
            online,
            args.run / "checkpoints" / f"start_{time.time_ns()}.pt",
            resume=args.checkpoint,
            config=args.config,
            device=args.device,
            seed=args.seed,
        )
        if trainer.alignment_rule != asdict(site.rule):
            raise Rejected("Demonstration alignment rule differs from the site")
        agent = trainer.learner
    else:
        trainer = data if args.learner else None
        agent = Learner.from_state_dict(data["learner"], device=args.device)
        if args.mode == "zero" and (
            agent.updates != 0
            or any(torch.count_nonzero(v) for v in agent.actor[-1].parameters())
        ):
            raise Rejected("Zero requires an untrained actor with zero output")
    site.check_actor(agent.config)
    infer = Pi05(args.host, args.port, site.timeout_ms, policy_id)
    infer.ping()
    return (
        port,
        site.limits,
        ChunkPolicy(infer, expected),
        agent,
        trainer,
        data["demo_hash"],
        site,
        cfg,
    )


def execute(args):
    args.run.mkdir(parents=True, exist_ok=True)
    with (args.run / ".session.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.attempts < 1 or args.max_steps < 1 or args.seed < 0:
            raise ValueError("Invalid attempt count, duration or seed")
        if args.learner and (
            not args.real
            or args.mode not in ("train", "eval")
            or args.demos
            or args.full_task
        ):
            raise ValueError(
                "Use --learner only for real alignment train/eval. Supply demos on the learner PC."
            )
        if args.mode == "zero" and (args.full_task or args.dry):
            raise ValueError("Zero is a separate alignment stage")
        if not (args.real or args.dry):
            return _execute(args)
        if not all((args.robot, args.safety, args.calibration)):
            raise ValueError("Need --robot, --safety and --calibration")
        if not args.checkpoint_id:
            args.checkpoint_id = yaml.safe_load(args.safety.read_text())[
                "checkpoint_id"
            ]
        with stage_session(args) as rows:
            rows.extend(_execute(args))
            return rows


def _execute(args):
    blind = args.mode == "blind"
    if blind and (args.full_task or args.dry):
        raise ValueError("Blind comparisons require alignment trials")
    if blind and args.real and not args.catalogue:
        raise ValueError("A held-out start catalogue is required")
    if args.catalogue and (args.full_task or args.dry or not args.start_tolerance):
        raise ValueError(
            "Start matching requires alignment mode and four explicit tolerances"
        )
    if args.start_tolerance and not args.catalogue:
        raise ValueError("Specify --catalogue with --start-tolerance")
    if args.start_id and (not args.catalogue or blind):
        raise ValueError("Manual start selection requires a non-blind catalogue run")

    if args.mode == "train" and (args.full_task or args.dry):
        raise ValueError("Only alignment trials can train. Dry mode never trains.")
    if args.dry and (args.full_task or args.attempts != 1):
        raise ValueError("Dry diagnostics are for one alignment sequence")
    if args.real and not os.isatty(0):
        raise Rejected("Physical control requires an interactive terminal")
    torch.set_num_threads(1)
    args.run.mkdir(parents=True, exist_ok=True)
    model = ModelM()
    port, limits, policy, agent, trainer, demo_hash, site, cfg = _equipment(args, model)
    policy_id = policy.infer.checkpoint_id if site else "mock-only"
    refs = None
    if args.catalogue:
        selected = load_catalogue(
            args.catalogue, "evaluation" if blind else "train", model, port
        )
        if selected["rule"] != asdict(site.rule if site else Rule()):
            raise ValueError("Alignment rules differ from start catalogue")
        refs = {item["id"]: item for item in selected["starts"]}
        if args.start_id and args.start_id not in refs:
            raise ValueError("Unknown start ID")
    schedule = None
    if blind:
        binding = {
            "mock": not site,
            "calibration": port.id,
            "policy": policy_id,
            "max_steps": args.max_steps,
            "tolerance": args.start_tolerance,
            "seed": args.seed,
        }
        for key in ("checkpoint", "catalogue", "safety", "robot"):
            path = getattr(args, key)
            if path:
                binding[key] = digest(path)
        schedule = BlindSchedule(args.run, refs, binding)
        if schedule.next == len(schedule.rows):
            print("All planned trials are complete")
            return []
    if site:
        from ..robot.live import Live, devices

        connection = devices(cfg, model, site)
    else:
        connection = nullcontext()
    kind = (
        "online"
        if args.mode == "train"
        else ("full" if args.full_task else "evaluation")
    )
    if blind:
        kind = "blind"
    folder = args.run / (kind if site else "mock_" + kind)
    if not site and not blind and folder.exists():
        raise FileExistsError("Use a new directory for each mock experiment")
    records = []
    exchange = Exchange(args.learner, args.run / "cache") if args.learner else None
    with (
        connection as hw,
        Operator(full_task=args.full_task) if args.real else nullcontext() as keys,
    ):
        if args.dry:
            return [
                dry_check(
                    hw,
                    site,
                    model,
                    port,
                    policy,
                    agent,
                    args.max_steps,
                    args.mode == "base_only",
                )
            ]
        folder.mkdir(exist_ok=True)
        series = sorted(folder.glob("*.npz"))
        if any(len(p.stem) != 6 or not p.stem.isdecimal() for p in series):
            raise ValueError("Attempts must be numbered NNNNNN.npz")
        start = int(series[-1].stem) + 1 if series else 1
        if schedule:
            start = schedule.next + 1
            if any(int(p.stem) >= start for p in series):
                raise ValueError(
                    "Unscored prior episode. Review evidence before resuming."
                )
        frozen = None
        if exchange:
            online = args.run / "online"
            online.mkdir(exist_ok=True)
        for index in range(start, start + args.attempts):
            if schedule and index > len(schedule.rows):
                break
            name = f"{index:06d}"
            out = folder / f"{name}.npz"
            if out.exists() or out.is_symlink() or index > 999999:
                raise FileExistsError(out)
            snapshot = None
            if exchange:
                received = frozen or exchange.receive(
                    online,
                    trainer,
                    abort=lambda: keys.abort,
                    max_lag=0 if args.mode == "eval" else 1,
                )
                if received is None:
                    break
                snapshot, path = received
                agent = Learner.from_state_dict(snapshot["learner"], device=args.device)
                site.check_actor(agent.config)
                if args.mode == "eval":
                    frozen = received
                    mode = "eval"
                else:
                    mode = (
                        "warmup"
                        if snapshot["steps"] < snapshot["schedule"]["learning_starts"]
                        else "explore"
                    )
            else:
                mode = trainer.mode if args.mode == "train" else args.mode
            if mode == "zero":
                mode = "eval"
            seed = args.seed + index - 1
            ref = None
            if schedule:
                assignment = schedule.key[index - 1]
                mode = {"base": "base_only", "residual": "eval"}[assignment["policy"]]
                seed = assignment["reset_seed"]
                print(
                    f"Trial {index} label {assignment['label']} start {assignment['start_id']}",
                    flush=True,
                )
                if refs:
                    ref = refs[assignment["start_id"]]
            elif refs:
                ref = (
                    refs[args.start_id]
                    if args.start_id
                    else list(refs.values())[(index - 1) % len(refs)]
                )
            start_check = None
            if ref:
                start_check = StartCheck(ref, args.start_tolerance, model)
                print(
                    json.dumps(
                        {
                            "start_id": ref["id"],
                            "episode": ref["episode"],
                            "frame": ref["frame"],
                            "reference_state": ref["state"],
                            "port_error": ref["port_error"],
                        }
                    ),
                    flush=True,
                )
            trial = {
                "id": name,
                "seed": seed,
                "mode": "blind"
                if schedule
                else ("zero" if args.mode == "zero" else mode),
                "full_task": args.full_task,
                "mock": not site,
                "checkpoint_id": policy_id,
                "calibration_id": port.id,
                "actor_version": agent.updates,
            }
            if snapshot:
                trial.update(
                    snapshot=path.name,
                    learner_id=snapshot["run_id"],
                    actor_hash=digest(path),
                    lag=0 if frozen else index - 1 - snapshot["episodes"],
                )
            if schedule:
                trial.update(
                    {
                        k: assignment[k]
                        for k in ("pair", "label", "order", "start_id", "reset_seed")
                    }
                )
            if ref:
                trial.update(
                    start_id=ref["id"],
                    reset_seed=ref["seed"],
                    start_errors=start_check.errors,
                )
            if args.real:
                watchdog = Watchdog(cfg["robot"]["address"], site)
                if not keys.start(watchdog.interrupt):
                    break
                env = Live(hw, watchdog, keys)
            else:
                env = FullMock(model, steps=12) if args.full_task else Mock(model)
            trial_dir = args.run / "attempts" / f"{kind}_{name}_{time.time_ns()}"
            trial_dir.mkdir(parents=True, exist_ok=False)
            video = EpisodeVideo(trial_dir)
            try:
                with video:
                    try:
                        if args.real:
                            env.arm(agent.config)
                        ep = collect(
                            env,
                            policy,
                            agent,
                            model,
                            port,
                            limits,
                            mode=mode,
                            rng=np.random.default_rng(trial["seed"]),
                            episode_id=name,
                            checkpoint_id=policy_id,
                            max_steps=args.max_steps,
                            real=args.real,
                            rule=site.rule if site else Rule(),
                            full_task=args.full_task,
                            start_check=start_check,
                            video=video,
                            zero_required=args.mode == "zero",
                        )
                    finally:
                        env.stop()
            except BaseException as exc:
                trial.update(result="x", reason=type(exc).__name__, error=str(exc))
                raise
            else:
                if ep is None:
                    trial.update(result="x", reason="operator invalidated")
                else:
                    trial.update(video.evidence(args.run))
                    trial.update(
                        result=int(ep.reward[-1]),
                        steps=len(ep),
                        max_residual_q=float(
                            np.max(np.abs(ep.action[:, 7:14] - ep.base[:-1, 7:14]))
                        )
                        if not blind
                        else None,
                        failure=ep.failure_code,
                        alignment_step=getattr(env, "alignment_step", 0),
                    )
            finally:
                if args.real:
                    trial["safety_stop"] = (
                        env.safety_stop
                        or keys.decision == "F8"
                        or trial.get("failure") == "F8"
                    )
                    np.savez_compressed(
                        trial_dir / "timing.npz", trace=np.asarray(env.trace)
                    )
                (trial_dir / "result.json").write_text(json.dumps(trial, indent=2))
            if video.index:
                trial.update(
                    video_frames=len(video.index),
                    duration_s=video.index[-1]["time"] - video.index[0]["time"],
                )
            records.append(trial)
            if ep is not None:
                ep.save(out)
                if exchange and not frozen:
                    exchange.sync(folder, "online")
                elif args.mode == "train":
                    metrics = trainer.add(ep)
                    trainer.history.append((out.name, digest(out)))
                    ckpt = (
                        args.run
                        / ("checkpoints" if site else "mock_checkpoints")
                        / (name + ".pt")
                    )
                    trainer.save(ckpt, demo_hash)
                    trial.update(
                        next_mode=trainer.mode,
                        updates=agent.updates,
                        checkpoint=str(ckpt),
                        steps_total=trainer.steps,
                        metrics=metrics,
                    )
            (trial_dir / "summary.json").write_text(json.dumps(trial, indent=2))
            if frozen and ep is not None:
                exchange.publish_scores(args.run, snapshot["run_id"])
            if schedule:
                schedule.record(trial)
            print(json.dumps(trial), flush=True)
            if (
                (keys and keys.abort)
                or trial.get("safety_stop")
                or (ep is not None and ep.failure_code == "F8")
            ):
                break
    return records


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    backend = p.add_mutually_exclusive_group()
    backend.add_argument(
        "--real",
        action="store_true",
        help="physical control, site opt-in also required",
    )
    backend.add_argument(
        "--dry", action="store_true", help="device observations only, no writes"
    )
    p.add_argument(
        "--mode", choices=("base_only", "zero", "train", "eval", "blind"), required=True
    )
    p.add_argument(
        "--full-task",
        action="store_true",
        help="evaluation only, left-right-left transfer",
    )
    p.add_argument(
        "--stage-log",
        type=Path,
        help="Shared physical bring-up log for this experiment",
    )
    p.add_argument(
        "--checkpoint-id", help="Expected frozen π0.5 server ID (defaults to site file)"
    )
    p.add_argument(
        "--learner", help="Separate learner folder, local or user@host:/absolute/path"
    )
    p.add_argument("--attempts", type=int, default=1)
    p.add_argument("--catalogue", type=Path, help="Reviewed manual reset references")
    p.add_argument(
        "--start-tolerance",
        type=float,
        nargs=4,
        metavar=("XYZ_M", "ROT_RAD", "JOINT_RAD", "GRIP"),
    )
    p.add_argument("--start-id", help="Select a particular non-blind reset reference")
    p.add_argument("--max-steps", type=int, default=450)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--device", default="cpu")
    p.add_argument("--run", type=Path, required=True)
    for key in ("robot", "safety", "calibration", "checkpoint", "demos"):
        p.add_argument("--" + key, type=Path)
    p.add_argument("--config", type=Path, default=CONFIG)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=5555)
    return p


def main():
    args = parser().parse_args()
    results = execute(args)
    if args.dry:
        print(json.dumps(results[0]))


if __name__ == "__main__":
    main()
