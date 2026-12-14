"""[UPC] Real-robot executor: dry -> base_only -> zero -> train, then eval and ab (docs/09).

    python -m rby1_resfit.executor.robot_run <stage> --run DIR --calibration port.npz --checkpoint-id ID ...

Stages and what each one needs before it runs:
    dry        nothing. Connects and reads; never sends a command.
    base_only  dry passed. π0.5 alone (residual 0, no RL checkpoint).
    zero       base_only passed. Untrained actor (init.pt, update 0): a_exec must equal a_base.
    train      zero passed. Repeated attempts with the learner's newest actor snapshot.
    eval, ab   zero passed. Deterministic actor; ab runs an ab_assign plan blind.
"Passed" means a record in the stage log with the same safety.yaml values,
port calibration, π0.5 checkpoint and mock flag. Changing any of them starts
again at dry, and mock records never unlock real stages.

Every stage that connects to the robot is run by the user (ADR-024). Command
stages need --real, robot.yaml executor.allow_real: true and an approved
safety.yaml (docs/08 §0). --mock replaces robot, leader arm, π0.5 and the
learner with in-process stand-ins; `mock-setup` writes the files it needs.
"""

from __future__ import annotations

import argparse
import csv
import json
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
import yaml

from ..safety.checks import Rejected, SystemFault, check
from ..safety.config import DEFAULT as SAFETY
from ..safety.config import Incomplete, load_safety
from .kinematics import ModelM, Port
from .operator import HELP, Operator
from .pi05_client import ChunkPolicy, Pi05, wrist
from .rby1_env import Rby1Env
from .session import load_policy, run_attempt
from .stage_detector import StageDetector

REPO = Path(__file__).resolve().parents[2]
ROBOT_CONFIG = REPO / "rby1_resfit/configs/robot.yaml"
STAGE_LOG = REPO / "runs/stage_log.jsonl"
REQUIRES = {"dry": None, "base_only": "dry", "zero": "base_only", "train": "zero", "eval": "zero", "ab": "zero"}
SENDS = ("base_only", "zero", "train", "eval", "ab")
DEFAULT_ATTEMPTS = {"base_only": 10, "zero": 10, "eval": 10}  # zero: docs/11 12/18, 10 episodes
ZERO_TOLERANCE = 1e-6
MOCK_PROMPT = "mock left insertion"
# Dry reasons that do not depend on where the arm happens to be. Dry cannot
# reach an alignment pose (connecting homes the gripper), so workspace, step
# and speed rejections of π0.5 proposals are reported but do not fail it.
DRY_BLOCKING = ("torque/current",)
# Columns of ab_assign scores.csv, so rows can be pasted there.
AB_COLUMNS = ("trial", "pair", "start_id", "reset_seed", "order", "label", "result", "failure_code", "steps",
              "safety_events", "front_video", "left_video", "note")


class StageLog:
    def __init__(self, path: Path):
        self.path = Path(path)

    def entries(self) -> list[dict]:
        if not self.path.is_file():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]

    def passed(self, stage: str, key: dict) -> bool:
        return any(e["stage"] == stage and e["passed"] is True and e["key"] == key for e in self.entries())

    def require(self, stage: str, key: dict) -> None:
        need = REQUIRES[stage]
        if need and not self.passed(need, key):
            raise SystemExit(
                f"[run] {stage} 거부: 같은 설정의 {need} 통과 기록이 없다 "
                f"(safety {key['safety'][:12]}, 보정 {key['calibration'][:12]}, π0.5 {key['pi05']}, mock {key['mock']}). "
                "순서: dry → base_only → zero → train/eval/ab"
            )

    def record(self, stage: str, key: dict, passed, **details) -> dict:
        entry = {"stage": stage, "passed": passed, "key": key, "time": time.time(), **details}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as log:
            log.write(json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n")
        return entry


@dataclass
class Spec:
    mode: str  # run_attempt mode: base_only, eval or train
    checkpoint: Path | None
    folder: Path
    name: str
    label: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class Context:
    env: Rby1Env
    operator: Operator
    model: ModelM
    port: Port
    safety: object
    infer: object
    prompt: str
    run: Path
    key: dict
    log: StageLog
    mock: bool
    tick: Callable[[float], None] = time.sleep
    notify: Callable[[str], None] = lambda name: None
    teleop: object = None
    exchange: object = None
    service: object = None
    device: str = "cpu"
    seed: int = 0
    say: Callable[[str], None] = print
    clock: Callable[[], float] = time.monotonic
    count: int = 0
    last_end: float | None = None
    ready_at: float | None = None

    def wait(self, seconds: float = 0.05) -> None:
        self.env.keep_holding()
        self.tick(seconds)

    def phase(self, name: str, message: str = "") -> None:
        if message:
            self.say(message)
        self.notify(name)


# ----- operator flow -------------------------------------------------------------


def reset(ctx: Context) -> str:
    """t: retreat along port -z, ready pose, leader sync and teleop. Returns start, stop or quit."""
    ctx.operator.begin()  # a stop from the last attempt must not block this reset
    s = ctx.safety
    ctx.say("[run] 리셋 1/3: 포트 -z 방향 후퇴")
    reason = ctx.env.retreat(ctx.model, ctx.port, s.limits, s.reset.retreat, s.reset.retreat_speed)
    if reason:
        ctx.say(f"[run] 후퇴 중단: {reason}. 상태를 확인한 뒤 t로 다시 시도한다. 풀리지 않으면 q 후 수동 조치")
        return "stop"
    ctx.say("[run] 리셋 2/3: ready 자세")
    ctx.env.ready(s.reset.ready_minimum_time)
    ctx.say("[run] 리셋 3/3: 리더암을 같은 자세로 맞춘 뒤 텔레옵")
    return ctx.env.teleop_until_start(ctx.teleop, s.limits)


def wait_start(ctx: Context) -> bool:
    """Hold until r. t runs the reset. False on q."""
    ctx.phase("idle", "[run] t=리셋  r=시작  q=종료  h=도움말")
    while True:
        if ctx.operator.quit:
            return False
        if ctx.operator.take("reset"):
            result = reset(ctx)
            if result == "start":
                return True
            if result == "quit":
                return False
            ctx.phase("idle", "[run] t=리셋  r=시작  q=종료")
            continue
        if ctx.operator.take("start"):
            ctx.env.hold_now()
            return True
        ctx.wait(0.05)


def relabel(ep, verdict: str):
    success = verdict == "success"
    reward = np.array(ep.reward, dtype=np.float32, copy=True)
    reward[-1] = float(success)
    code = "" if success else verdict
    return replace(ep, reward=reward, failure_code=code, terminated=code != "F7", truncated=code == "F7")


def confirm(ctx: Context, ep):
    """Operator label after the attempt. Returns the episode to save, or None for x.

    F8 (limit or s stop) is final: dropping or renaming it would hide the
    residuals that push too hard. An automatic failure cannot become success;
    only a timeout (F7) can, when the connector seated without a key press.
    """
    auto = "success" if ep.reward[-1] else ep.failure_code
    verdict = ctx.operator.take_verdict()
    if auto == "F8":
        if verdict and verdict != "F8":
            ctx.say("[run] 안전 정지(F8)는 다른 판정으로 바꿀 수 없다. F8로 저장한다")
        return ep
    if verdict == auto:
        return ep
    if verdict == "x":
        return None
    ctx.phase("confirm", f"[run] 자동 판정 {auto}" + (f", 입력 {verdict}" if verdict else "")
              + ". 판정 키: 0+코드 / x" + (" / 1" if auto == "F7" else ""))
    while True:
        verdict = ctx.operator.take_verdict()
        if verdict == "x" or ctx.operator.quit:
            return None
        if verdict == "success" and auto != "F7":
            ctx.say("[run] 자동 실패는 성공으로 바꿀 수 없다")
        elif verdict == "F8":
            ctx.say("[run] F8은 안전 정지 전용이다")
        elif verdict:
            return ep if verdict == auto else relabel(ep, verdict)
        ctx.wait(0.05)


def attempt(ctx: Context, spec: Spec):
    """One attempt: run, confirm, save, and one cycle_log.jsonl line."""
    ctx.operator.begin()
    ctx.count += 1
    started = ctx.clock()
    record = {"name": spec.name, "mode": spec.mode, "label": spec.label, "seed": [ctx.seed, ctx.count], **spec.extra}
    if ctx.last_end is not None and ctx.ready_at is not None:
        record["reset_s"] = round(ctx.ready_at - ctx.last_end, 3)
    if ctx.ready_at is not None:
        record["wait_s"] = round(started - ctx.ready_at, 3)
    ctx.phase("attempt")
    ep = None
    try:
        ep = run_attempt(
            ctx.env,
            ctx.model,
            ctx.port,
            ctx.safety.limits,
            ctx.infer,
            ctx.prompt,
            checkpoint=spec.checkpoint,
            output=None,
            seed=[ctx.seed, ctx.count],
            mode=spec.mode,
            real=not ctx.mock,
            device=ctx.device,
            max_steps=ctx.safety.max_steps,
            rule=ctx.safety.rule,
            episode_id=spec.name,
        )
        record["result"] = "x" if ep is None else ""
        if ep is None:
            record["reason"] = "operator x/q"
    except SystemFault as exc:
        record.update(result="x", reason=f"system: {exc}", system_fault=True)
    except (TimeoutError, ConnectionError) as exc:  # π0.5 request
        ctx.env.stop()
        record.update(result="x", reason=f"system: {exc}", system_fault=True)
    except Rejected as exc:
        record.update(result="not_started", reason=str(exc))
        ctx.say(f"[run] 시작하지 않음: {exc}. 리셋 후 다시 r")
    record["attempt_s"] = round(ctx.clock() - started, 3)
    if record.get("system_fault"):
        ctx.say(f"[run] 시스템 오류로 무효(x): {record['reason']}")
    if ep is not None:
        ep = confirm(ctx, ep)
        if ep is None:
            record.update(result="x", reason="operator x")
        else:
            spec.folder.mkdir(parents=True, exist_ok=True)
            path = spec.folder / f"{spec.name}.npz"
            ep.save(path)
            record.update(
                result="1" if ep.reward[-1] else "0",
                failure_code=ep.failure_code,
                steps=len(ep),
                file=str(path),
                max_residual_q=float(np.max(np.abs(ep.action[:, 7:14] - ep.base[:-1, 7:14]))),
                start_pose_error=np.round(ep.pose_error[0], 6).tolist(),
                final_pose_error=np.round(ep.pose_error[-1], 6).tolist(),
            )
    ctx.last_end = ctx.clock()
    if record["result"] in ("0", "1", "x"):
        ctx.say(f"[run] {spec.label or spec.name}: {record['result']} {record.get('failure_code', '')}".rstrip())
    with (ctx.run / "cycle_log.jsonl").open("a") as log:
        log.write(json.dumps({"time": time.time(), **record}, ensure_ascii=False, allow_nan=False) + "\n")
    return record, ep


def series(ctx: Context, make_spec, attempts: int | None, after=None) -> list[dict]:
    """Attempts until `attempts` valid (0/1) results, q, or make_spec returns None."""
    records, valid = [], 0
    while attempts is None or valid < attempts:
        if not wait_start(ctx):
            break
        ctx.ready_at = ctx.clock()
        spec = make_spec()
        if spec is None:
            break
        record, ep = attempt(ctx, spec)
        records.append(record)
        valid += record["result"] in ("0", "1")
        if after is not None:
            after(record, ep)
        if ctx.operator.quit:
            break
    return records


def summarize(records: list[dict]) -> dict:
    valid = [r for r in records if r["result"] in ("0", "1")]
    return {
        "attempts": len(records),
        "valid": len(valid),
        "success": sum(r["result"] == "1" for r in valid),
        "failure_codes": dict(Counter(r["failure_code"] for r in valid if r["result"] == "0")),
        "f8": sum(r.get("failure_code") == "F8" for r in valid),
        "invalid": sum(r["result"] == "x" for r in records),
        "system_faults": sum(bool(r.get("system_fault")) for r in records),
        "not_started": sum(r["result"] == "not_started" for r in records),
        "max_residual_q": max((r["max_residual_q"] for r in valid), default=None),
    }


def healthy(details: dict, attempts: int) -> bool:
    return details["valid"] >= attempts and details["f8"] == 0 and details["system_faults"] == 0


def _count(folder: Path) -> int:
    return len(list(folder.glob("*.npz"))) if folder.is_dir() else 0


# ----- stages --------------------------------------------------------------------


def run_dry(ctx: Context, seconds: float, checkpoint: Path | None = None) -> tuple[bool, dict]:
    """Read only: observe at 30 Hz, request chunks, check every proposal. Nothing is sent."""
    actor = None
    if checkpoint is not None:
        actor, _ = check_actor(ctx, checkpoint)
    limits = ctx.safety.limits
    policy = ChunkPolicy(ctx.infer, ctx.prompt)
    gate = StageDetector(ctx.safety.rule)
    events, ages, pauses = Counter(), [], []
    active, stop_checked = 0, False
    frames = round(seconds * 30)
    ctx.say(f"[dry] {seconds:.0f} s 동안 관측만 한다. 명령은 보내지 않는다. 중간에 s를 한 번 눌러 정지 키 경로를 확인한다")
    ctx.phase("dry")
    for _ in range(frames):
        if ctx.operator.quit:
            break
        if ctx.operator.stopped:
            stop_checked = True
            ctx.say("[dry] s 입력 확인")
            ctx.operator.begin()
        try:
            obs = ctx.env.observe()
            base = policy.action(obs.state, obs.images)
            pauses.append(policy.latency)
            if ctx.clock() - obs.timestamp >= limits.max_age:
                obs = ctx.env.observe()  # the executor re-reads after a chunk request too
            active += gate.update(obs.state, ctx.port.error(ctx.model.fk(obs.q))[:3])
            proposal = base
            if actor is not None:
                features = ctx.model.features(obs.q, base, ctx.port, actor.config.rotation_axes)
                proposal, _ = actor.act(obs.state, base, wrist(obs.images), *features, mode="eval")
            age = ctx.clock() - obs.timestamp
            ages.append(age)
            check(ctx.model, ctx.port, obs, obs.state, proposal, limits, age=age, pause=policy.latency)
        except SystemFault as exc:
            events[f"system: {exc}"] += 1
        except (TimeoutError, ConnectionError) as exc:
            events[f"system: {exc}"] += 1
            policy.reset()
        except Rejected as exc:
            events[str(exc)] += 1
        ctx.env.pace()
    observed = len(ages)
    blocking = {k: v for k, v in events.items() if k.startswith("system") or k in DRY_BLOCKING}
    result = {
        "frames": observed,
        "events": dict(events),
        "blocking_events": blocking,
        "age_p99_s": float(np.percentile(ages, 99)) if ages else None,
        "pause_max_s": max(pauses, default=None),
        "gate_active_fraction": active / observed if observed else 0.0,
        "stop_key_checked": stop_checked,
        "with_actor": checkpoint is not None,
    }
    passed = bool(
        observed >= frames
        and not blocking
        and stop_checked
        and result["age_p99_s"] < limits.max_age
        and result["pause_max_s"] < limits.max_pause
    )
    return passed, result


def check_actor(ctx: Context, path: Path, *, zero: bool = False):
    agent, data = load_policy(path, ctx.device)
    ctx.safety.check_learner(agent.config)
    pi05, calibration = data["setup"]
    if calibration != ctx.port.id or bool(data["synthetic"]) != ctx.mock or pi05 != ctx.key["pi05"]:
        raise SystemExit(f"[run] {path.name}: 보정, π0.5 체크포인트 또는 mock 여부가 이 실행과 다르다")
    if zero and agent.updates != 0:
        raise SystemExit("[run] zero 단계는 학습 전 actor(init.pt, update 0)만 쓴다")
    return agent, data


def next_snapshot(ctx: Context, online: Path):
    """Newest actor snapshot at most one episode behind (12/14 decision). None on q."""
    done = _count(online)
    waiting = False
    while True:
        ctx.exchange.sync(online, "online")  # retries a failed push; rsync skips files already there
        meta, path = ctx.exchange.latest()
        if meta["episodes"] >= done - 1:
            return meta, path
        if not waiting:
            ctx.say(f"[run] learner 대기: 스냅숏 반영 {meta['episodes']}개, 완료 시도 {done}개")
            waiting = True
        if ctx.operator.quit:
            return None
        if ctx.service is not None:  # mock: in-process learner
            ctx.service.poll()
        ctx.wait(0.5)


def stage_train(ctx: Context, episodes: int | None) -> dict:
    online = ctx.run / "online"
    online.mkdir(parents=True, exist_ok=True)

    def make_spec():
        start = ctx.clock()
        found = next_snapshot(ctx, online)
        if found is None:
            return None
        meta, path = found
        check_actor(ctx, path)
        n = _count(online) + 1
        extra = {
            "snapshot": meta["file"],
            "snapshot_episodes": meta["episodes"],
            "lag": n - 1 - meta["episodes"],
            "learner_wait_s": round(ctx.clock() - start, 3),
            "learner_s_of_snapshot": meta["learner_seconds"],
        }
        return Spec("train", path, online, f"{n:06d}", extra=extra)

    def after(record, ep):
        if ep is None:
            return
        try:
            ctx.exchange.sync(online, "online")
        except Exception as exc:  # retried in next_snapshot before the next attempt
            ctx.say(f"[run] learner로 전송 실패, 다음 시도 전에 다시 보낸다: {exc}")
        if ctx.service is not None:
            ctx.service.poll()

    return summarize(series(ctx, make_spec, episodes, after))


def stage_eval(ctx: Context, checkpoint: Path | None, attempts: int) -> dict:
    if checkpoint is None:
        _, checkpoint = ctx.exchange.latest()
    check_actor(ctx, checkpoint)
    folder = ctx.run / "eval" / checkpoint.stem
    scores = ctx.run / "eval_scores.json"

    def after(record, _):
        table = json.loads(scores.read_text()) if scores.is_file() else {}
        row = table.setdefault(checkpoint.name, {"success": 0, "valid": 0})
        if record["result"] in ("0", "1"):
            row["valid"] += 1
            row["success"] += record["result"] == "1"
        scores.write_text(json.dumps(table, indent=2))
        if ctx.exchange is not None:
            ctx.exchange.push(scores)  # the learner keeps the best evaluated snapshot

    return summarize(series(ctx, lambda: Spec("eval", checkpoint, folder, f"{_count(folder) + 1:06d}"), attempts, after))


def stage_ab(ctx: Context, plan_dir: Path, checkpoint: Path) -> dict:
    """Blind A/B from ab_assign: the screen shows only the label and start condition (docs/10 §2)."""
    check_actor(ctx, checkpoint)
    trials = json.loads((plan_dir / "ab_key.json").read_text())["trials"]
    sheet = ctx.run / "ab_runs.csv"
    done = set()
    if sheet.is_file():
        with sheet.open(newline="") as f:
            done = {int(r["trial"]) for r in csv.DictReader(f)}
    records = []
    for trial in (t for t in trials if t["trial"] not in done):
        public = {k: trial[k] for k in AB_COLUMNS[:6]}  # never the policy
        while True:
            ctx.say(f"[ab] 시행 {trial['trial']}/{len(trials)}  라벨 {trial['label']}  시작 조건 {trial['start_id']} "
                    f"(reset_seed {trial['reset_seed']}). 이 조건으로 리셋한 뒤 r")
            if not wait_start(ctx):
                return _ab_summary(records)
            ctx.ready_at = ctx.clock()
            base = trial["policy"] == "base"
            spec = Spec("base_only" if base else "eval", None if base else checkpoint, ctx.run / "ab",
                        f"trial{trial['trial']:03d}", label=trial["label"], extra={"trial": trial["trial"]})
            record, _ = attempt(ctx, spec)
            if record["result"] != "not_started":
                break
        records.append(record)
        new = not sheet.is_file()
        with sheet.open("a", newline="") as f:
            writer = csv.DictWriter(f, AB_COLUMNS)
            if new:
                writer.writeheader()
            writer.writerow({
                **public,
                "result": record["result"],
                "failure_code": record.get("failure_code", ""),
                "steps": record.get("steps", ""),
                "safety_events": "",
                "front_video": "",
                "left_video": "",
                "note": record.get("reason", "") or Path(record.get("file", "")).name,
            })
        if ctx.operator.quit:
            break
    return _ab_summary(records)


def _ab_summary(records: list[dict]) -> dict:
    out = summarize(records)
    for k in ("success", "failure_codes", "max_residual_q"):  # per-label outcomes would unblind
        out.pop(k)
    return out


# ----- construction ----------------------------------------------------------------


def stage_key(safety, port: Port, checkpoint_id: str, mock: bool) -> dict:
    return {"safety": safety.digest, "calibration": port.id, "pi05": checkpoint_id, "mock": mock}


def rby1_config(cfg: dict, mock: bool):
    from lerobot.cameras import Cv2Rotation
    from lerobot.cameras.realsense.configuration_realsense import RealSenseCameraConfig
    from lerobot_robot_rby1.config_rby1 import Rby1Config

    from ..data.record_with_stages import cameras_arg

    cams = json.loads(cameras_arg(cfg, allow_placeholder=mock).split("=", 1)[1])
    cameras = {
        name: RealSenseCameraConfig(
            serial_number_or_name=c["serial_number_or_name"],
            fps=30,
            width=c["width"],
            height=c["height"],
            rotation=Cv2Rotation(c["rotation"]),
        )
        for name, c in cams.items()
    }
    return Rby1Config(
        address=cfg["robot"]["address"], model="m", version="1.2", cameras=cameras, move_to_ready_on_connect=False
    )


class MockPi05:
    """π0.5 stand-in: hold the current state for the whole chunk."""

    checkpoint_id = "mock-only"
    timeout_ms = 100

    def __call__(self, state, images, prompt):
        return np.tile(np.asarray(state, dtype=np.float32), (40, 1))


class MockDriver:
    """Plays the operator in mock runs: t when idle, r in teleop, a verdict after `steps` commands."""

    def __init__(self, operator: Operator, verdicts=("1",), steps: int = 6, confirm_keys: str = "05"):
        self.operator, self.verdicts, self.steps, self.confirm_keys = operator, list(verdicts), steps, confirm_keys
        self.name, self.count, self.attempts = "idle", 0, 0

    def notify(self, name: str) -> None:
        self.name, self.count = name, 0
        if name == "idle":
            self.operator.on_key("t")
        elif name == "attempt":
            self.attempts += 1
        elif name == "confirm":
            for ch in self.confirm_keys:
                self.operator.on_key(ch)

    def tick(self, _seconds: float = 0.0) -> None:
        self.count += 1
        if self.name == "teleop" and self.count == 3:
            self.operator.on_key("r")
        elif self.name == "attempt" and self.count == self.steps:
            for ch in self.verdicts[(self.attempts - 1) % len(self.verdicts)]:
                self.operator.on_key(ch)
        elif self.name == "dry" and self.count == 5:
            self.operator.on_key("s")


def mock_robot(hold, grippers=(1.0, 0.0)):
    from ..robot.mock_rby1 import MockHoldRby1

    robot = MockHoldRby1(
        rby1_config(yaml.safe_load(ROBOT_CONFIG.read_text()), mock=True),
        hold_time=hold.hold_time,
        stop_minimum_time=hold.stop_minimum_time,
        stop_hold_time=hold.stop_hold_time,
    )
    robot.connect()
    robot.set_pose(grippers=grippers)
    return robot


def mock_leader(grippers=(1.0, 0.0)):
    from lerobot_robot_rby1.config_rby1 import READY_LEFT, READY_RIGHT

    from ..robot.mock_rby1 import MockLeader

    action = {f"right_arm_{i}": float(v) for i, v in enumerate(READY_RIGHT)}
    action.update({f"left_arm_{i}": float(v) for i, v in enumerate(READY_LEFT)})
    action.update(right_gripper_0=float(grippers[0]), left_gripper_0=float(grippers[1]))
    return MockLeader(action)


def build(args, stage: str) -> Context:
    """Check everything that needs no robot first, then connect (real) or build stand-ins (mock)."""
    if args.mock and args.real:
        raise SystemExit("[run] --mock과 --real은 함께 쓸 수 없다")
    try:
        safety = load_safety(args.safety)
        if stage in SENDS:
            safety.require_approval()
    except Incomplete as exc:
        raise SystemExit(f"[run] 실행 거부. {exc}") from exc
    cfg = yaml.safe_load(args.config.read_text())
    if not args.mock:
        if stage in SENDS and (not args.real or cfg.get("executor", {}).get("allow_real") is not True):
            raise SystemExit("[run] 명령 전송 단계는 --real과 robot.yaml executor.allow_real: true가 모두 필요하다")
        if stage == "dry" and args.real:
            raise SystemExit("[run] dry는 명령을 보내지 않는다. --real 없이 실행한다")
    port = Port.load(args.calibration)
    checkpoint_id = MockPi05.checkpoint_id if args.mock else args.checkpoint_id
    if not checkpoint_id:
        raise SystemExit("[run] --checkpoint-id(π0.5 서버가 서빙하는 체크포인트 이름)가 필요하다")
    key = stage_key(safety, port, checkpoint_id, args.mock)
    log = StageLog(args.stage_log)
    log.require(stage, key)
    run = Path(args.run)
    run.mkdir(parents=True, exist_ok=True)
    count = len((run / "cycle_log.jsonl").read_text().splitlines()) if (run / "cycle_log.jsonl").is_file() else 0
    print(f"[run] safety.yaml digest {safety.digest} ({safety.path}), 승인 {safety.approved_by} {safety.approved_date}")
    print(f"[run] 보정 {port.id[:16]}  π0.5 {checkpoint_id}  mock {args.mock}")
    model = ModelM()
    sends = stage in SENDS
    if args.mock:
        operator = Operator()
        driver = MockDriver(operator, verdicts=args.mock_verdicts.split(","))
        env = Rby1Env(mock_robot(safety.hold), operator, mock=True, allow_real=False, commands=sends,
                      sleep=driver.tick, phase=driver.notify)
        ctx = Context(env, operator, model, port, safety, MockPi05(), MOCK_PROMPT, run, key, log, True,
                      tick=driver.tick, notify=driver.notify, teleop=mock_leader() if sends else None)
    else:
        from ..data.key_listener import StdinKeyListener
        from ..data.record_with_stages import check_live_devices
        from ..robot.hold_rby1 import HoldRby1

        if not StdinKeyListener.available():
            raise SystemExit("[run] 키 입력용 터미널(tty)에서 실행해야 한다")
        infer = Pi05(
            args.pi05_host,
            args.pi05_port,
            timeout_ms=max(1, int(safety.limits.max_pause * 500) - 1),
            checkpoint_id=checkpoint_id,
        )
        infer.ping()
        rcfg = rby1_config(cfg, mock=False)
        check_live_devices(rcfg)
        robot = HoldRby1(
            rcfg,
            hold_time=safety.hold.hold_time,
            stop_minimum_time=safety.hold.stop_minimum_time,
            stop_hold_time=safety.hold.stop_hold_time,
        )
        listener = None
        operator = Operator(alive=lambda: listener is not None and listener._thread.is_alive())
        listener = StdinKeyListener(operator.on_key)
        print("[run] 로봇 연결: 전원·서보 켜짐, 그리퍼 호밍. 그리퍼에 커넥터가 없어야 한다")
        robot.connect()
        if not robot.controller_ok():
            raise SystemExit("[run] 컨트롤 매니저가 Enabled가 아니다. fault는 사용자가 확인한 뒤 해제한다")
        teleop = None
        if sends:
            from lerobot_teleoperator_rby1.config_rby1_leader_arm import Rby1LeaderArmConfig
            from lerobot_teleoperator_rby1.rby1_leader_arm import Rby1LeaderArm

            teleop = Rby1LeaderArm(
                Rby1LeaderArmConfig(version="1.2", reset_right_arm_on_record=True, reset_left_arm_on_record=True)
            )
            teleop.connect()
        listener.start()
        env = Rby1Env(robot, operator, mock=False, allow_real=sends, commands=sends)
        ctx = Context(env, operator, model, port, safety, infer, cfg["task_prompt"], run, key, log, False,
                      teleop=teleop)
    ctx.count, ctx.device, ctx.seed = count, args.device, args.seed
    if stage in ("train", "eval") and args.learner:
        from .exchange import Exchange

        ctx.exchange = Exchange(args.learner, run / "cache")
        if args.mock and stage == "train":
            from ..rl.learner_service import Service

            if args.demos is None or args.rl_config is None:
                raise SystemExit("[run] mock train은 --demos와 --rl-config가 필요하다 (mock-setup 출력)")
            ctx.service = Service(Path(args.learner), args.demos, device="cpu", config=args.rl_config, synthetic=True)
    print(HELP)
    return ctx


# ----- mock files ------------------------------------------------------------------


def mock_safety() -> dict:
    """Permissive values for the robot-free stand-ins only. Never a real-robot value."""
    seven = lambda v: {"right": [v] * 7, "left": [v] * 7}  # noqa: E731
    return {
        "approved_by": "mock",
        "approved_date": "2026-12-14",
        "limits": {
            "torque_nm": seven(10.0), "current_a": seven(60.0), "tracking_rad": seven(0.5), "step_rad": seven(0.5),
            "port_speed_mps": 0.2, "slow_radius_m": 0.03,
            "left_min_m": [-0.2, -0.2, -0.2], "left_max_m": [0.2, 0.2, 0.05],
            "right_min_m": [-2.0, -2.0, -2.0], "right_max_m": [2.0, 2.0, 2.0],
            "joint_margin_rad": 0.01, "max_age_s": 0.5, "max_pause_s": 0.5, "over_insertion_m": 0.002,
        },
        "gate": {"close": 0.3, "opened": 0.7, "empty": "off", "near_m": 0.05, "far_m": 0.08, "n_on": 3, "n_off": 5,
                 "max_steps": 60},
        "residual": {"action_scale_m": [0.002, 0.002, 0.003], "clip_q_rad": 0.02, "rotation_axes": [],
                     "rotation_scale_rad": []},
        "hold": {"hold_time_s": 1.0, "stop_minimum_time_s": 0.5, "stop_hold_time_s": 5.0},
        "reset": {"retreat_m": 0.01, "retreat_speed_mps": 0.05, "ready_minimum_time_s": 1.0},
    }


def mock_setup(output: Path) -> dict:
    """Files for a robot-free run: filled safety.yaml, port.npz at the mock ready pose,
    a small rl.yaml, two mock demos with manifest, init.pt and an empty learner folder."""
    import torch

    from ..rl.train import prepare

    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    (output / "safety.yaml").write_text("# mock only. Never use on the robot.\n" + yaml.safe_dump(mock_safety()))
    s = load_safety(output / "safety.yaml")
    rl = yaml.safe_load((REPO / "rby1_resfit/configs/rl.yaml").read_text())
    rl["learner"].update(hidden_dim=32, embed_dim=16, ensemble_size=2)
    rl["training"].update(batch_size=4, capacity=5000, utd=1, learning_starts=10, critic_warmup=2)
    (output / "rl.yaml").write_text(yaml.safe_dump(rl))

    model = ModelM()
    robot = mock_robot(s.hold)
    robot.get_observation()
    pose = model.fk(np.asarray(robot.resfit_latest()[0].arrays["position"]))
    port = Port(pose[:3, 3], pose[:3, :3], pose[:3, :3], 0.02)
    port.save(output / "port.npz")

    demos = output / "demos"
    demos.mkdir()
    operator = Operator(say=lambda _: None)
    driver = MockDriver(operator, verdicts=("1",), steps=25)
    env = Rby1Env(robot, operator, mock=True, allow_real=False, commands=True, sleep=driver.tick, say=lambda _: None)
    items = []
    for i in range(2):
        operator.begin()
        driver.notify("attempt")
        ep = run_attempt(env, model, port, s.limits, MockPi05(), MOCK_PROMPT, checkpoint=None, output=None, seed=i,
                         mode="base_only", max_steps=s.max_steps, rule=s.rule, episode_id=f"demo_{i:06d}")
        if ep is None or not ep.reward[-1]:
            raise RuntimeError("mock demo did not succeed")
        ep.save(demos / f"demo_{i:06d}.npz")
        items.append({"id": f"demo_{i:06d}", "transitions": len(ep)})
    manifest = {"checkpoint_id": MockPi05.checkpoint_id, "calibration_id": port.id, "task": MOCK_PROMPT,
                "prefix": 20, "episodes": items, "rotation_axes": []}
    (demos / "manifest.json").write_text(json.dumps(manifest, indent=2))
    (output / "learner/online").mkdir(parents=True)
    torch.set_num_threads(1)
    trainer, demo_hash, _ = prepare(demos, output / "learner/online", config=output / "rl.yaml", synthetic=True)
    trainer.save(output / "init.pt", demo_hash)
    return {k: str(output / k) for k in ("safety.yaml", "port.npz", "rl.yaml", "demos", "init.pt", "learner")}


# ----- CLI -------------------------------------------------------------------------


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="stage", required=True)
    sub.add_parser("mock-setup", help="robot-free files for --mock runs").add_argument("--output", type=Path, required=True)
    for name in ("dry", "base_only", "zero", "train", "eval", "ab"):
        s = sub.add_parser(name)
        s.add_argument("--run", type=Path, required=True, help="this executor's run folder")
        s.add_argument("--calibration", type=Path, required=True, help="port.npz from calibrate_port")
        s.add_argument("--checkpoint-id", default="", help="π0.5 checkpoint name the server reports")
        s.add_argument("--pi05-host", default="127.0.0.1")
        s.add_argument("--pi05-port", type=int, default=5555)
        s.add_argument("--safety", type=Path, default=SAFETY)
        s.add_argument("--config", type=Path, default=ROBOT_CONFIG)
        s.add_argument("--stage-log", type=Path, default=STAGE_LOG)
        s.add_argument("--device", default="cpu", help="actor inference device on this PC")
        s.add_argument("--seed", type=int, default=0)
        s.add_argument("--real", action="store_true", help="send commands (base_only and later)")
        s.add_argument("--mock", action="store_true", help="no robot: in-process stand-ins")
        s.add_argument("--mock-verdicts", default="1", help="mock only: keys per attempt, e.g. 1,05,s")
        if name == "dry":
            s.add_argument("--seconds", type=float, default=30.0)
            s.add_argument("--checkpoint", type=Path, help="optional actor whose proposals are checked too")
        if name in DEFAULT_ATTEMPTS:
            s.add_argument("--attempts", type=int, default=DEFAULT_ATTEMPTS[name], help="valid (0/1) attempts")
        if name in ("zero", "eval", "ab"):
            s.add_argument("--checkpoint", type=Path, required=name != "eval")
        if name in ("train", "eval"):
            s.add_argument("--learner", help="learner run folder: user@host:/path (rsync) or a local path")
        if name == "train":
            s.add_argument("--episodes", type=int, help="stop after this many attempts (default: until q)")
            s.add_argument("--demos", type=Path, help="mock only: demos for the in-process learner")
            s.add_argument("--rl-config", type=Path, help="mock only: learner config")
        if name == "ab":
            s.add_argument("--ab-dir", type=Path, required=True, help="folder with ab_key.json from ab_assign plan")
    args = p.parse_args(argv)
    stage = args.stage
    if stage == "mock-setup":
        print(json.dumps(mock_setup(args.output), indent=2))
        return
    if stage == "train" and not args.learner:
        raise SystemExit("[run] train은 --learner가 필요하다")
    if stage == "eval" and args.checkpoint is None and not args.learner:
        raise SystemExit("[run] eval은 --checkpoint 또는 --learner가 필요하다")
    ctx = build(args, stage)
    try:
        if stage == "dry":
            passed, details = run_dry(ctx, args.seconds, args.checkpoint)
        elif stage == "base_only":
            folder = ctx.run / "eval/base_only"
            details = summarize(series(ctx, lambda: Spec("base_only", None, folder, f"{_count(folder) + 1:06d}"),
                                       args.attempts))
            passed = healthy(details, args.attempts)
        elif stage == "zero":
            check_actor(ctx, args.checkpoint, zero=True)
            folder = ctx.run / "eval/zero"
            details = summarize(series(ctx, lambda: Spec("eval", args.checkpoint, folder, f"{_count(folder) + 1:06d}"),
                                       args.attempts))
            passed = healthy(details, args.attempts) and (details["max_residual_q"] or 0.0) < ZERO_TOLERANCE
        elif stage == "train":
            details, passed = stage_train(ctx, args.episodes), None
        elif stage == "eval":
            details, passed = stage_eval(ctx, args.checkpoint, args.attempts), None
        else:
            details, passed = stage_ab(ctx, args.ab_dir, args.checkpoint), None
    finally:
        ctx.env.hold_now()
    entry = ctx.log.record(stage, ctx.key, passed, run=str(ctx.run), **details)
    print(json.dumps(entry, indent=2, ensure_ascii=False))
    if passed is False:
        print(f"[run] {stage} 통과 기준 미달. 다음 단계는 거부된다")
    if not ctx.mock and stage in SENDS:
        print(f"[run] 세션 종료. disconnect는 하지 않는다. 마지막 정지 명령은 {ctx.safety.hold.stop_hold_time:g} s 뒤 "
              "만료된다(만료 뒤 동작: docs/08 §3). 보조자는 EMO를 계속 들고 있는다")


if __name__ == "__main__":
    main()
