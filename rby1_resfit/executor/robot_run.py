"""[UPC] Real-robot executor: mock -> dry -> base_only -> zero -> train, eval, ab, full (docs/09).

    python -m rby1_resfit.executor.robot_run <stage> --run DIR --calibration port.npz --checkpoint-id ID --init init.pt ...

Stages and what each one needs before it runs:
    mock       nothing. Every sending stage once with in-process stand-ins (robot, leader arm, π0.5, learner).
    dry        mock passed with this code. Connects with --real and reads; never sends a command.
    base_only  dry passed. π0.5 alone (residual 0).
    zero       base_only passed. The untrained actor of init.pt: every a_exec must equal a_base.
    train      zero passed. Repeated attempts with the learner's newest actor snapshot.
    eval, ab   zero passed. Deterministic actor; ab runs an ab_assign plan blind and writes its scores.csv.
    full       zero passed. The whole task with the regrasp gate (ADR-035), π0.5 alone or with --checkpoint.
"Passed" means a completed record in runs/stage_log.jsonl with the same code (git commit and
local changes), safety.yaml values, port calibration, π0.5 checkpoint and init.pt, whose evidence
files still match their sha256 and meet the safety.yaml `stages` thresholds (ADR-039). Starting
mock, dry, base_only or zero again revokes the passes after it. A mock pass is keyed by code only.

Every stage that connects to the robot is run by the user (ADR-024) and needs --real, robot.yaml
executor.allow_real: true and an approved safety.yaml (docs/08 §0). --mock runs one stage with
stand-ins and never reads or writes the stage log; `mock-setup` writes the files it needs.

Every attempt records front and left video. train, eval and ab take a start catalogue from
tools.sample_starts (--catalogue with four --start-tolerance values): the reference is shown
before the reset and a start outside the tolerance is refused before the first command.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import time
from collections import Counter
from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import numpy as np
import yaml

from ..rl.train import digest
from ..safety.checks import TORQUE_CURRENT, Rejected, SystemFault, check
from ..safety.config import DEFAULT as SAFETY
from ..safety.config import Incomplete, load_safety, mock_values
from ..tools.deploy_stamp import stamped_version
from ..tools.episode_logger import EpisodeVideo
from ..tools.sample_starts import StartCheck
from ..tools.sample_starts import load as load_catalogue
from .episode_runner import ZERO_CHECK, SafetyStop
from .kinematics import ModelM, Port
from .operator import HELP, Operator
from .pi05_client import ChunkPolicy, Pi05
from .rby1_env import Rby1Env
from .session import load_policy, run_attempt
from .stage_detector import StageDetector

REPO = Path(__file__).resolve().parents[2]
ROBOT_CONFIG = REPO / "rby1_resfit/configs/robot.yaml"
STAGE_LOG = REPO / "runs/stage_log.jsonl"
CHAIN = ("mock", "dry", "base_only", "zero")
REQUIRES = {"mock": None, "dry": "mock", "base_only": "dry", "zero": "base_only",
            "train": "zero", "eval": "zero", "ab": "zero", "full": "zero"}
SENDS = ("base_only", "zero", "train", "eval", "ab", "full")
MOCK_PROMPT = "mock left insertion"
# Dry reasons that do not depend on where the arm happens to be. Dry cannot
# reach an alignment pose (connecting homes the gripper), so workspace, step
# and speed rejections of π0.5 proposals are reported but do not fail it.
DRY_BLOCKING = (TORQUE_CURRENT,)


CODE_PATHS = ("rby1_resfit", "rby1-lerobot", "third_party/lerobot/src", ":!rby1_resfit/configs/*.yaml")


def code_version() -> str:
    """HEAD commit, plus a hash of uncommitted changes (untracked contents included) in the code we run.

    Configs are not code: safety.yaml and robot.yaml have their own digests in the stage key.
    Without a .git folder, the deployed stamp (tools/deploy_stamp.py, ADR-045). 'unknown' if neither.
    """

    def git(*args):
        return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, check=True).stdout

    if not (REPO / ".git").exists():
        return stamped_version(REPO)
    try:
        head = git("rev-parse", "HEAD").strip()
        changes = git("status", "--porcelain", "--untracked-files=all", "--", *CODE_PATHS)
        changes += git("diff", "HEAD", "--", *CODE_PATHS)
        for name in filter(None, git("ls-files", "-z", "--others", "--exclude-standard", "--", *CODE_PATHS).split("\0")):
            changes += name + hashlib.sha256((REPO / name).read_bytes()).hexdigest()
    except (OSError, subprocess.CalledProcessError):
        return stamped_version(REPO)
    return head if not changes else f"{head}+{hashlib.sha256(changes.encode()).hexdigest()[:12]}"


def stage_key(safety, port: Port, checkpoint_id: str, init: Path | None, mock: bool, config: Path | None = None) -> dict:
    return {"code": code_version(), "safety": safety.digest, "calibration": port.id, "pi05": checkpoint_id,
            "init": None if init is None else digest(init), "mock": mock,
            "config": None if config is None else digest(config)}


def healthy(stage: str, records: list[dict], safety) -> bool:
    """Pass criteria of the chain stages. Thresholds come only from safety.yaml (ADR-039)."""
    if stage == "mock":
        return bool(records) and all(r.get("passed") is True for r in records)
    if stage == "dry":
        if len(records) != 1:
            return False
        r = records[0]
        return bool(
            r["frames"] >= round(safety.stages.dry_seconds * 30)
            and not r["blocking_events"]
            and r["stop_key_checked"]
            and r.get("watchdog_stop") is not False
            and r["age_p99_s"] is not None
            and r["age_p99_s"] < safety.limits.max_age
            and r["pause_max_s"] < safety.limits.max_pause
        )
    need = safety.stages.base_only_attempts if stage == "base_only" else safety.stages.zero_attempts
    valid = [r for r in records if r["result"] in ("0", "1")]
    return (
        len(valid) >= need
        and not any(r.get("failure_code") == "F8" or r.get("system_fault") or r.get("zero_check") for r in records)
        and (stage != "zero" or all(r.get("max_residual_q") == 0.0 for r in valid))
    )


class StageLog:
    """Append-only, fsynced. The chain is re-derived from the evidence files at every check."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def entries(self) -> list[dict]:
        if not self.path.is_file():
            return []
        return [json.loads(line) for line in self.path.read_text().splitlines() if line.strip()]

    @staticmethod
    def proven(entry: dict, safety) -> bool:
        evidence = entry.get("evidence") or {}
        files = evidence.get("files") or {}
        if not files or evidence.get("records") not in files:
            return False
        for name, sha in files.items():
            path = Path(name)
            if not path.is_file() or digest(path) != sha:
                return False
        try:
            records = [json.loads(line) for line in Path(evidence["records"]).read_text().splitlines() if line.strip()]
            return healthy(entry["stage"], records, safety)
        except (KeyError, TypeError, ValueError):  # malformed evidence never counts
            return False

    def passes(self, key: dict, safety) -> list[str]:
        passed: list[str] = []
        for e in self.entries():
            stage = e["stage"]
            if stage not in CHAIN:
                continue
            if not (e["key"].get("code") == key["code"] if stage == "mock" else e["key"] == key):
                continue
            n = CHAIN.index(stage)
            del passed[n:]
            if e["passed"] is True and len(passed) == n and self.proven(e, safety):
                passed.append(stage)
        return passed

    def require(self, stage: str, key: dict, safety) -> None:
        if key["code"] == "unknown":
            raise SystemExit("[run] 코드 버전을 알 수 없다(git도 deploy_stamp.json도 없다). 단계 기록을 남길 수 없다")
        need = REQUIRES[stage]
        if need and need not in self.passes(key, safety):
            raise SystemExit(
                f"[run] {stage} 거부: 같은 설정의 {need} 통과 기록(증거 파일 포함)이 없다 "
                f"(code {key['code'][:12]}, safety {key['safety'][:12]}, 보정 {key['calibration'][:12]}, "
                f"π0.5 {key['pi05']}, init {str(key['init'])[:12]}). 순서: mock → dry → base_only → zero → train/eval/ab/full"
            )

    def record(self, stage: str, key: dict, passed, **details) -> dict:
        entry = {"stage": stage, "passed": passed, "key": key, "time": time.time(), **details}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as log:
            log.write(json.dumps(entry, ensure_ascii=False, allow_nan=False) + "\n")
            log.flush()
            os.fsync(log.fileno())
        return entry


@dataclass
class Spec:
    mode: str  # run_attempt mode: base_only, eval or train
    checkpoint: Path | None
    folder: Path
    name: str
    label: str = ""
    full_task: bool = False
    zero: bool = False
    extra: dict = field(default_factory=dict)
    start: dict | None = None  # start catalogue reference checked before the first command
    video_root: Path | None = None  # video paths are relative to it (default: the run folder)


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
    log: StageLog | None
    mock: bool
    stage: str = ""
    init: Path | None = None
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
    records: Path | None = None
    starts: dict | None = None  # catalogue references by id
    tolerance: list | None = None
    catalogue: str | None = None  # sha256 of the catalogue file
    blind: bool = False  # ab: console messages never show error text (it could name the policy)

    def wait(self, seconds: float = 0.05) -> None:
        self.env.beat()
        self.tick(seconds)

    def phase(self, name: str, message: str = "") -> None:
        if message:
            self.say(message)
        self.notify(name)

    def write(self, record: dict) -> None:
        line = json.dumps({"time": time.time(), **record}, ensure_ascii=False, allow_nan=False) + "\n"
        for path in (self.run / "cycle_log.jsonl", self.records):
            if path is not None:
                with path.open("a") as log:
                    log.write(line)
                    log.flush()
                    os.fsync(log.fileno())


# ----- operator flow -------------------------------------------------------------


def _halt(ctx: Context) -> str | None:
    """Stop the arm. A failed cancel is reported, never raised: the session and its log go on (R-02)."""
    try:
        ctx.env.stop()
    except Exception as exc:  # noqa: BLE001 - the 1 s command hold still stops the arm
        ctx.say(f"[run] 정지 명령 실패: {type(exc).__name__}: {exc}. 명령 유지 시간(1 s)이 지나면 팔이 멈춘다. 확인한다")
        return f"stop failed: {type(exc).__name__}: {exc}"
    return None


def _disarm(ctx: Context) -> str | None:
    """Close the watchdog. A failed or unconfirmed watchdog stop is reported, never raised."""
    try:
        ctx.env.disarm()
    except Exception as exc:  # noqa: BLE001
        ctx.say(f"[run] watchdog 종료 실패: {type(exc).__name__}: {exc}")
        return f"watchdog: {type(exc).__name__}: {exc}"
    return None


def reset(ctx: Context) -> str:
    """t: retreat along port -z, ready pose, leader sync and teleop. Returns start, stop or quit."""
    ctx.operator.begin()
    if ctx.operator.quit or ctx.operator.stopped:
        return "quit" if ctx.operator.quit else "stop"
    s = ctx.safety
    result = "stop"
    try:
        ctx.env.arm()
        ctx.say("[run] 리셋 1/3: 포트 -z 방향 후퇴(관절공간 저속)")
        reason = ctx.env.retreat(ctx.model, ctx.port, s.limits, s.reset.retreat, s.reset.max_joint_speed)
        if not reason:
            ctx.say("[run] 리셋 2/3: ready 자세(safety.yaml reset.ready_q, 관절공간 저속)")
            reason = ctx.env.ready(ctx.model, s.limits, s.reset.ready_q, s.reset.max_joint_speed)
        if reason:
            ctx.say(f"[run] 리셋 중단: {reason}. 상태를 확인한 뒤 t로 다시 시도한다. 풀리지 않으면 q 후 수동 조치")
        else:
            ctx.say("[run] 리셋 3/3: 리더암을 같은 자세로 맞춘 뒤 텔레옵")
            result = ctx.env.teleop_until_start(ctx.teleop, ctx.model, s.limits, step=s.reset.teleop_step)
    except Exception as exc:  # noqa: BLE001 - ADR-040: stop, report, wait for the operator
        kind = "시스템 오류" if isinstance(exc, SystemFault) else "예상하지 못한 오류"
        done = "정지했다" if _halt(ctx) is None else "정지 명령이 실패했다. 팔이 멈췄는지 직접 확인한다"
        ctx.say(f"[run] 리셋 중 {kind}: {type(exc).__name__}: {exc}. {done}. t로 다시 시도한다")
    finally:
        if _disarm(ctx) is not None:
            result = "stop"
    return result


def wait_start(ctx: Context) -> bool:
    """Wait until r. t runs the reset. False on q."""
    ctx.operator.wait_for_request()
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
            ctx.operator.wait_for_request()
            ctx.phase("idle", "[run] t=리셋  r=시작  q=종료")
            continue
        if ctx.operator.take("start"):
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
    """One attempt: run, confirm, save, and one cycle_log.jsonl line.

    Q6: a system fault or any unexpected error stops the arm and marks the attempt
    invalid (x); the session waits for the operator. A limit after the first
    command is F8 inside collect (saved, reward 0).
    """
    ctx.operator.begin()
    if ctx.operator.stopped or ctx.operator.quit:
        ctx.say("[run] 시작 요청 취소. 시도 명령을 보내지 않았다")
        return {"result": "not_started", "reason": "operator cancelled start"}, None
    ctx.count += 1
    started = ctx.clock()
    record = {"stage": ctx.stage, "name": spec.name, "mode": spec.mode, "label": spec.label,
              "full_task": spec.full_task, "mock": ctx.mock, "seed": [ctx.seed, ctx.count],
              "code": ctx.key.get("code"), "safety": ctx.safety.digest, **spec.extra}
    if spec.checkpoint is not None:
        record.setdefault("actor_sha256", digest(spec.checkpoint))
    if ctx.last_end is not None and ctx.ready_at is not None:
        record["reset_s"] = round(ctx.ready_at - ctx.last_end, 3)
    if ctx.ready_at is not None:
        record["wait_s"] = round(started - ctx.ready_at, 3)
    check = None
    if spec.start is not None:
        check = StartCheck(spec.start, ctx.tolerance, ctx.model)
        record.update(start_id=spec.start["id"], reset_seed=spec.start["seed"], start_errors=check.errors)
    root = spec.video_root or ctx.run
    folder = root / "video" / "_".join((*spec.folder.relative_to(ctx.run).parts, spec.name, str(time.time_ns())))
    folder.mkdir(parents=True)
    video = EpisodeVideo(folder)
    ctx.phase("attempt")
    ep, notes = None, {}
    halted = None
    limits, max_steps = ctx.safety.limits, ctx.safety.max_steps
    if spec.full_task and ctx.safety.full_task is not None:  # the whole task's own envelope and step cap
        limits, max_steps = ctx.safety.full_task.apply(limits), ctx.safety.full_task.max_steps
    try:
        ctx.env.arm()
        try:
            with video:
                ep = run_attempt(
                    ctx.env,
                    ctx.model,
                    ctx.port,
                    limits,
                    ctx.infer,
                    ctx.prompt,
                    checkpoint=spec.checkpoint,
                    output=None,
                    seed=[ctx.seed, ctx.count],
                    mode=spec.mode,
                    real=not ctx.mock,
                    device=ctx.device,
                    max_steps=max_steps,
                    rule=ctx.safety.rule,
                    episode_id=spec.name,
                    full_task=spec.full_task,
                    zero_required=spec.zero,
                    notes=notes,
                    start_check=check,
                    video=video,
                )
        finally:
            halted = "; ".join(e for e in (_halt(ctx), _disarm(ctx)) if e) or None  # both always run
        record["result"] = "x" if ep is None else ""
        if ep is None:
            record["reason"] = "operator x/q"
    except SystemFault as exc:
        _halt(ctx)
        ep = None
        record.update(result="x", reason=f"system: {exc}", system_fault=True)
        if str(exc) == ZERO_CHECK:
            record["zero_check"] = True
    except SafetyStop as exc:  # a stop right after the first command: F8, nothing to learn from
        _halt(ctx)
        ep = None
        record.update(result="0", failure_code="F8", f8_reason=str(exc), steps=1, transitions=0)
    except (TimeoutError, ConnectionError) as exc:  # π0.5 request
        _halt(ctx)
        ep = None
        record.update(result="x", reason=f"system: {exc}", system_fault=True)
    except Rejected as exc:  # collect raises it only before the first command
        record.update(result="not_started", reason=str(exc))
        if str(exc) == ZERO_CHECK:
            record["zero_check"] = True
        ctx.say(f"[run] 시작하지 않음: {'사유는 실행 기록에' if ctx.blind else exc}. 리셋 후 다시 r")
    except Exception as exc:  # noqa: BLE001 - Q6: stop, invalid, keep the session
        _halt(ctx)
        ep = None
        record.update(result="x", reason=f"error: {type(exc).__name__}: {exc}", system_fault=True)
    if halted and record.get("result") not in ("x", "not_started"):
        ep = None  # the stop or its watchdog could not be confirmed: the robot state is unknown
        for key in ("failure_code", "f8_reason"):
            record.pop(key, None)
        record.update(result="x", reason=halted, system_fault=True)
    elif halted:
        record["stop_error"] = halted
    record.update({k: v for k, v in notes.items() if v is not None})
    record["attempt_s"] = round(ctx.clock() - started, 3)
    if video.index and video.error is None and not video.worker.is_alive():
        record.update(video.evidence(root), video_frames=len(video.index))
    elif not video.index:
        shutil.rmtree(folder)
    if record.get("system_fault"):
        reason = "사유는 실행 기록에" if ctx.blind else record["reason"]
        ctx.say(f"[run] 무효(x)로 기록하고 정지했다: {reason}. 확인한 뒤 t 또는 r")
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
                file=str(path.resolve()),
                sha256=digest(path),
                max_residual_q=float(np.max(np.abs(ep.action[:, 7:14] - ep.base[:-1, 7:14]))),
                start_pose_error=np.round(ep.pose_error[0], 6).tolist(),
                final_pose_error=np.round(ep.pose_error[-1], 6).tolist(),
            )
    ctx.last_end = ctx.clock()
    if record["result"] in ("0", "1", "x"):
        ctx.say(f"[run] {spec.label or spec.name}: {record['result']} {record.get('failure_code', '')}".rstrip())
    ctx.write(record)
    return record, ep


def next_start(ctx: Context, folder: Path) -> dict | None:
    """Catalogue references in turn; a refused start keeps its reference."""
    if not ctx.starts:
        return None
    refs = list(ctx.starts.values())
    return refs[_count(folder) % len(refs)]


def show_start(ctx: Context, ref: dict | None) -> None:
    if ref is not None:
        ctx.say(f"[run] 시작 자세 {ref['id']}: 시연 에피소드 {ref['episode']} 프레임 {ref['frame']}. "
                f"지그·보드·커넥터 위치와 파지 방향을 이 프레임에 맞춘 뒤 r")


def series(ctx: Context, make_spec, attempts: int | None, after=None, before=None) -> list[dict]:
    """Attempts until `attempts` valid (0/1) results, q, or make_spec returns None."""
    records, valid = [], 0
    while attempts is None or valid < attempts:
        if before is not None:
            before()
        if not wait_start(ctx):
            break
        ctx.ready_at = ctx.clock()
        spec = make_spec()
        if ctx.operator.quit:
            break
        if ctx.operator.stopped:
            ctx.say("[run] 대기 중 정지. 새 시작 입력이 필요하다")
            continue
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
        "zero_check": sum(bool(r.get("zero_check")) for r in records),
        "max_residual_q": max((r["max_residual_q"] for r in valid), default=None),
    }


def _count(folder: Path) -> int:
    return len(list(folder.glob("*.npz"))) if folder.is_dir() else 0


# ----- stages --------------------------------------------------------------------


def _watchdog_stop(ctx: Context) -> bool:
    """dry, after s: the watchdog must confirm its stop and exit cleanly. Then a new one is armed."""
    dog = ctx.env.watchdog
    deadline = ctx.clock() + 1.0
    while dog.status.value == 1 and ctx.clock() < deadline:
        ctx.tick(0.01)
    confirmed = dog.status.value == 2
    error = _disarm(ctx)
    ctx.env.arm(check_only=True)
    return confirmed and error is None


def run_dry(ctx: Context) -> dict:
    """Read only: observe at 30 Hz for stages.dry_seconds, request chunks, check every proposal.

    A real dry also runs the watchdog (F2-13): s must reach it and its stop must be confirmed.
    """
    limits = ctx.safety.limits
    policy = ChunkPolicy(ctx.infer, ctx.prompt)
    gate = StageDetector(ctx.safety.rule)
    events, ages, pauses, stops = Counter(), [], [], []
    active, stop_checked = 0, False
    seconds = ctx.safety.stages.dry_seconds
    frames = round(seconds * 30)
    ctx.say(f"[dry] {seconds:g} s 동안 관측만 한다. 명령은 보내지 않는다. 중간에 s를 한 번 눌러 정지 키 경로를 확인한다")
    ctx.phase("dry")
    ctx.env.arm(check_only=True)  # mock has no watchdog
    armed = ctx.env.watchdog is not None
    try:
        for _ in range(frames):
            if ctx.operator.quit:
                break
            if ctx.operator.stopped:
                stop_checked = True
                ctx.say("[dry] s 입력 확인")
                ctx.operator.acknowledge_dry_stop()  # never used in a sending stage
                if armed:
                    try:
                        stops.append(_watchdog_stop(ctx))
                    except Exception as exc:  # noqa: BLE001 - no watchdog again: dry fails and stops here
                        stops.append(False)
                        events[f"system: {type(exc).__name__}: {exc}"] += 1
                        break
            try:
                if ctx.env.watchdog is not None:
                    try:
                        ctx.env.watchdog.require()
                    except SystemFault:
                        raise
                    except Rejected as exc:
                        if not ctx.operator.stopped:  # no s: the watchdog saw a joint load over the limit
                            raise SystemFault(f"watchdog stop without s: {exc}") from exc
                        raise
                obs = ctx.env.observe()
                base = policy.action(obs.state, obs.images)
                pauses.append(policy.latency)
                if ctx.clock() - obs.timestamp >= limits.max_age:
                    obs = ctx.env.observe()  # the executor re-reads after a chunk request too
                active += gate.update(obs.state, ctx.port.error(ctx.model.fk(obs.q))[:3])
                age = ctx.clock() - obs.timestamp
                ages.append(age)
                check(ctx.model, ctx.port, obs, obs.state, base, limits, age=age, pause=policy.latency)
            except SystemFault as exc:
                events[f"system: {exc}"] += 1
            except (TimeoutError, ConnectionError) as exc:
                events[f"system: {exc}"] += 1
                policy.reset()
            except Rejected as exc:
                events[str(exc)] += 1
            ctx.env.pace()
    finally:
        error = _disarm(ctx)
        if error:
            events[f"system: {error}"] += 1
    observed = len(ages)
    return {
        "frames": observed,
        "events": dict(events),
        "blocking_events": {k: v for k, v in events.items() if k.startswith("system") or k in DRY_BLOCKING},
        "age_p99_s": float(np.percentile(ages, 99)) if ages else None,
        "pause_max_s": max(pauses, default=None),
        "gate_active_fraction": active / observed if observed else 0.0,
        "stop_key_checked": stop_checked,
        "watchdog_stop": (all(stops) and bool(stops)) if armed else None,
    }


def check_actor(ctx: Context, path: Path, *, zero: bool = False):
    return _check_actor(path, ctx.safety, ctx.port, ctx.mock, ctx.key["pi05"], ctx.device, zero=zero)


def _check_actor(path: Path, safety, port, mock: bool, pi05_id: str, device: str, *, zero: bool = False):
    agent, data = load_policy(path, device)
    safety.check_learner(agent.config)
    pi05, calibration = data["setup"]
    if calibration != port.id or bool(data["synthetic"]) != mock or pi05 != pi05_id:
        raise SystemExit(f"[run] {path.name}: 보정, π0.5 체크포인트 또는 mock 여부가 이 실행과 다르다")
    if data.get("alignment_rule") != asdict(safety.rule):
        raise SystemExit(f"[run] {path.name}: 시연 경계 규칙(manifest alignment_rule)이 safety.yaml gate와 다르다")
    if zero:
        import torch

        if agent.updates != 0 or any(torch.count_nonzero(v) for v in agent.actor[-1].parameters()):
            raise SystemExit("[run] zero 단계는 학습 전 actor(init.pt, update 0, 출력층 0)만 쓴다")
    return agent, data


def stage_train(ctx: Context, episodes: int | None) -> dict:
    import torch

    from .exchange import RETRYABLE

    online = ctx.run / "online"
    online.mkdir(parents=True, exist_ok=True)
    anchor = torch.load(ctx.init, map_location="cpu", weights_only=True)

    def make_spec():
        start = ctx.clock()
        if ctx.service is not None:  # mock: in-process learner
            ctx.service.poll()
        found = ctx.exchange.receive(
            online, anchor, abort=lambda: ctx.operator.quit or ctx.operator.stopped, max_lag=1, say=ctx.say
        )
        if found is None or ctx.operator.stopped or ctx.operator.quit:
            return None
        data, path = found
        check_actor(ctx, path)
        n = _count(online) + 1
        extra = {
            "snapshot": path.name,
            "learner_id": data["run_id"],
            "snapshot_episodes": data["episodes"],
            "lag": n - 1 - data["episodes"],
            "learner_wait_s": round(ctx.clock() - start, 3),
        }
        return Spec("train", path, online, f"{n:06d}", extra=extra, start=next_start(ctx, online))

    def after(record, ep):
        if ep is None:
            return
        try:
            ctx.exchange.sync(online, "online")
        except RETRYABLE as exc:  # receive() sends it again before the next attempt
            ctx.say(f"[run] learner로 전송 실패, 다음 시도 전에 다시 보낸다: {exc}")
        if ctx.service is not None:
            ctx.service.poll()

    return summarize(series(ctx, make_spec, episodes, after, lambda: show_start(ctx, next_start(ctx, online))))


def stage_eval(ctx: Context, checkpoint: Path | None, attempts: int) -> dict:
    import torch

    if checkpoint is None:
        _, checkpoint = ctx.exchange.latest()
    check_actor(ctx, checkpoint)
    run_id = torch.load(checkpoint, map_location="cpu", weights_only=True).get("run_id")
    folder = ctx.run / "eval" / checkpoint.stem
    extra = {"snapshot": checkpoint.name, "learner_id": run_id}

    def after(record, _):
        if ctx.exchange is not None and run_id:
            ctx.exchange.publish_scores(ctx.run, run_id)  # the learner keeps the best evaluated snapshot

    return summarize(series(ctx, lambda: Spec("eval", checkpoint, folder, f"{_count(folder) + 1:06d}", extra=extra,
                                              start=next_start(ctx, folder)),
                            attempts, after, lambda: show_start(ctx, next_start(ctx, folder))))


def stage_full(ctx: Context, checkpoint: Path | None, attempts: int) -> dict:
    """Whole task through the synchronous executor; the residual turns on only after the regrasp gate."""
    if checkpoint is not None:
        check_actor(ctx, checkpoint)
    folder = ctx.run / "full" / ("base" if checkpoint is None else checkpoint.stem)
    mode = "base_only" if checkpoint is None else "eval"
    return summarize(series(ctx, lambda: Spec(mode, checkpoint, folder, f"{_count(folder) + 1:06d}", full_task=True),
                            attempts))


def stage_ab(ctx: Context, plan_dir: Path, checkpoint: Path) -> dict:
    """Blind A/B over an ab_assign plan: the screen shows only the label and start condition (docs/10 §2).

    Results go into the plan's scores.csv in order, bound to this setup (evaluation_setup.json), with
    neutral notes. A rerun resumes at the first unscored trial after checking the earlier rows against
    cycle_log.jsonl.
    """
    from .evaluation import BlindSchedule
    from .evaluation import records as logged

    check_actor(ctx, checkpoint)
    ctx.blind = True
    binding = {"mock": ctx.mock, "code": ctx.key["code"], "config": ctx.key.get("config"), "prompt": ctx.prompt,
               "safety": ctx.safety.digest, "calibration": ctx.port.id, "pi05": ctx.key["pi05"],
               "init": ctx.key["init"], "checkpoint": digest(checkpoint), "max_steps": ctx.safety.max_steps,
               "catalogue": ctx.catalogue, "tolerance": ctx.tolerance}
    schedule = BlindSchedule(plan_dir, ctx.starts, binding, logged(ctx.run, "ab"))
    records = []
    while schedule.next < len(schedule.key):
        trial = schedule.key[schedule.next]
        public = {k: trial[k] for k in ("trial", "pair", "start_id", "reset_seed", "order")}  # never the policy
        ref = ctx.starts[trial["start_id"]] if ctx.starts else None
        while True:
            ctx.say(f"[ab] 시행 {trial['trial']}/{len(schedule.key)}  라벨 {trial['label']}  시작 조건 {trial['start_id']} "
                    f"(reset_seed {trial['reset_seed']}). 이 조건으로 리셋한 뒤 r")
            show_start(ctx, ref)
            if not wait_start(ctx):
                return _ab_summary(records)
            ctx.ready_at = ctx.clock()
            base = trial["policy"] == "base"
            spec = Spec("base_only" if base else "eval", None if base else checkpoint, ctx.run / "ab",
                        f"trial{trial['trial']:03d}", label=trial["label"], extra={**public, "plan": schedule.plan},
                        start=ref, video_root=plan_dir)
            record, _ = attempt(ctx, spec)
            if record["result"] != "not_started":
                break
        records.append(record)
        schedule.record(record)
        if ctx.operator.quit:
            break
    if schedule.next == len(schedule.key):
        ctx.say("[ab] 모든 시행을 기록했다. 판정자에게는 scores.csv와 video/만 전달한다")
    return _ab_summary(records)


def _ab_summary(records: list[dict]) -> dict:
    out = summarize(records)
    for k in ("success", "failure_codes", "max_residual_q"):  # per-label outcomes would unblind
        out.pop(k)
    return out


def run_stage(ctx: Context, stage: str, args) -> tuple[bool | None, dict]:
    """One stage on a built context. Returns (passed for chain stages else None, details)."""
    s = ctx.safety.stages
    if stage == "dry":
        details = run_dry(ctx)
        ctx.write(details)
        return healthy("dry", [details], ctx.safety), details
    if stage == "base_only":
        folder = ctx.run / "eval/base_only"
        records = series(ctx, lambda: Spec("base_only", None, folder, f"{_count(folder) + 1:06d}"),
                         s.base_only_attempts)
        return healthy("base_only", records, ctx.safety), summarize(records)
    if stage == "zero":
        check_actor(ctx, ctx.init, zero=True)
        folder = ctx.run / "eval/zero"
        records = series(ctx, lambda: Spec("eval", ctx.init, folder, f"{_count(folder) + 1:06d}", zero=True),
                         s.zero_attempts)
        return healthy("zero", records, ctx.safety), summarize(records)
    if stage == "train":
        return None, stage_train(ctx, args.episodes)
    if stage == "eval":
        return None, stage_eval(ctx, args.checkpoint, args.attempts)
    if stage == "full":
        return None, stage_full(ctx, args.checkpoint, args.attempts)
    return None, stage_ab(ctx, args.ab_dir, args.checkpoint)


# ----- construction ----------------------------------------------------------------


class MockPi05:
    """π0.5 stand-in: hold the current state for the whole chunk."""

    checkpoint_id = "mock-only"
    timeout_ms = 100

    def __call__(self, state, images, prompt):
        return np.tile(np.asarray(state, dtype=np.float32), (40, 1))


class MockFullPi05(MockPi05):
    """Full-task stand-in: the first chunk of each attempt hands the connector left -> right -> left.

    Gripper columns (right, left): left holds, right takes the head while left opens, left takes it back.
    """

    def __init__(self, hold: int = 4):
        self.hold, self.fresh = hold, True

    def begin(self) -> None:
        self.fresh = True

    def __call__(self, state, images, prompt):
        chunk = super().__call__(state, images, prompt)
        chunk[:, 14:] = (1.0, 0.0)
        if self.fresh:
            self.fresh = False
            chunk[self.hold:2 * self.hold, 14:] = (0.0, 1.0)
        return chunk


class MockDriver:
    """Plays the operator in mock runs: t when idle, r in teleop, a verdict after `steps` commands.

    After `limit` attempts it presses q, so a mock run whose attempts never count ends instead of waiting.
    """

    def __init__(self, operator: Operator, verdicts=("1",), steps: int = 6, confirm_keys: str = "05", on_attempt=None,
                 limit: int = 20):
        self.operator, self.verdicts, self.steps, self.confirm_keys = operator, list(verdicts), steps, confirm_keys
        self.name, self.count, self.attempts = "idle", 0, 0
        self.on_attempt, self.limit = on_attempt, limit

    def notify(self, name: str) -> None:
        self.name, self.count = name, 0
        if name == "idle":
            self.operator.on_key("q" if self.attempts >= self.limit else "t")
        elif name == "attempt":
            self.attempts += 1
            if self.on_attempt is not None:
                self.on_attempt()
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


def build(args, stage: str) -> Context:
    """Check everything that needs no robot first, then connect (real) or build stand-ins (mock)."""
    if args.mock and args.real:
        raise SystemExit("[run] --mock과 --real은 함께 쓸 수 없다")
    try:
        safety = load_safety(args.safety)
        if not args.mock:
            safety.require_approval()
    except Incomplete as exc:
        raise SystemExit(f"[run] 실행 거부. {exc}") from exc
    cfg = yaml.safe_load(args.config.read_text())
    if not args.mock and (not args.real or cfg.get("executor", {}).get("allow_real") is not True):
        raise SystemExit("[run] 로봇에 접속하는 단계(dry 포함)는 --real과 robot.yaml executor.allow_real: true가 "
                         "모두 필요하다(ADR-039)")
    port = Port.load(args.calibration)
    checkpoint_id = MockPi05.checkpoint_id if args.mock else args.checkpoint_id
    if not checkpoint_id:
        raise SystemExit("[run] --checkpoint-id(π0.5 서버가 서빙하는 체크포인트 이름)가 필요하다")
    key = stage_key(safety, port, checkpoint_id, args.init, args.mock, args.config)
    catalogue, tolerance = getattr(args, "catalogue", None), getattr(args, "start_tolerance", None)
    starts = None
    if (catalogue is None) != (tolerance is None):
        raise SystemExit("[run] --catalogue와 --start-tolerance(실측 양수 4개)는 함께 쓴다")
    if stage == "ab" and not args.mock and catalogue is None:
        raise SystemExit("[run] 실로봇 A/B는 평가용 시작 자세 목록(--catalogue, --start-tolerance)이 필요하다(ADR-044)")
    if catalogue is not None:
        try:
            data = load_catalogue(catalogue, "evaluation" if stage == "ab" else "train", ModelM(), port)
            StartCheck(data["starts"][0], tolerance, ModelM())
        except (ValueError, KeyError) as exc:
            raise SystemExit(f"[run] 시작 자세 목록 거부: {exc}") from exc
        if data["rule"] != asdict(safety.rule):
            raise SystemExit("[run] 시작 자세 목록의 정렬 규칙이 safety.yaml gate와 다르다")
        starts = {ref["id"]: ref for ref in data["starts"]}
    log = None
    if not args.mock:
        log = StageLog(STAGE_LOG)
        log.require(stage, key, safety)
        low = safety.stages.below_floor()
        if low:
            raise SystemExit(f"[run] safety.yaml stages가 최소값보다 작다(사용자 확정 2026-12-15): {', '.join(low)}")
        if stage == "full" and safety.full_task is None:
            raise SystemExit("[run] [결정 필요] safety.yaml full_task(전체 작업 박스, max_steps)가 비어 있다. "
                             "pilot_report --port의 8번(full_task) 결과를 넣는다")
    # The actor files are checked before any robot connection (M2-02); the stages check them again.
    actors = {"zero": [(args.init, True)], "train": [(args.init, False)]}.get(stage, [])
    if getattr(args, "checkpoint", None) is not None:
        actors.append((args.checkpoint, False))
    for path, zero in actors:
        _check_actor(path, safety, port, args.mock, checkpoint_id, args.device, zero=zero)
    run = Path(args.run)
    run.mkdir(parents=True, exist_ok=True)
    count = len((run / "cycle_log.jsonl").read_text().splitlines()) if (run / "cycle_log.jsonl").is_file() else 0
    args.say(f"[run] code {key['code']}  safety.yaml digest {safety.digest} ({safety.path}), "
             f"승인 {safety.approved_by} {safety.approved_date}")
    args.say(f"[run] 보정 {port.id[:16]}  π0.5 {checkpoint_id}  init {str(key['init'])[:16]}  mock {args.mock}")
    model = ModelM()
    sends = stage in SENDS
    if args.mock:
        from ..robot.mock_rby1 import mock_leader, mock_robot

        operator = Operator(full_task=stage == "full", say=args.say)
        infer = MockFullPi05() if stage == "full" else MockPi05()
        driver = MockDriver(operator, verdicts=args.mock_verdicts.split(","), steps=args.mock_steps,
                            on_attempt=getattr(infer, "begin", None))
        env = Rby1Env(mock_robot(safety.hold.hold_time), operator, mock=True, allow_real=False, commands=sends,
                      sleep=driver.tick, phase=driver.notify, say=args.say, grip_close=safety.rule.close)
        ctx = Context(env, operator, model, port, safety, infer, MOCK_PROMPT, run, key, log, True,
                      tick=driver.tick, notify=driver.notify, teleop=mock_leader() if sends else None, say=args.say)
    else:
        from ..data.key_listener import StdinKeyListener
        from ..data.record_with_stages import check_live_devices
        from ..robot.hold_rby1 import HoldRby1, rby1_config
        from ..safety.watchdog import Watchdog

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
        robot = HoldRby1(rcfg, hold_time=safety.hold.hold_time)
        listener = None
        operator = Operator(alive=lambda: listener is not None and listener._thread.is_alive(),
                            full_task=stage == "full")
        listener = StdinKeyListener(operator.on_key)
        print("[run] 로봇 연결: 전원·서보 켜짐, 그리퍼 호밍(그리퍼가 움직인다). dry도 같다(ADR-047)")
        if input("[run] 양손 그리퍼가 비어 있는가? 비어 있으면 y: ").strip().lower() != "y":
            raise SystemExit("[run] 그리퍼를 비운 뒤 다시 실행한다")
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
        address = cfg["robot"]["address"]
        env = Rby1Env(robot, operator, mock=False, allow_real=sends, commands=sends,
                      watchdog=lambda: Watchdog(address, safety.limits), grip_close=safety.rule.close)
        ctx = Context(env, operator, model, port, safety, infer, cfg["task_prompt"], run, key, log, False,
                      teleop=teleop)
    ctx.stage, ctx.init = stage, args.init
    ctx.starts, ctx.tolerance = starts, tolerance
    ctx.catalogue = None if catalogue is None else digest(catalogue)
    ctx.count, ctx.device, ctx.seed = count, args.device, args.seed
    if stage in ("train", "eval") and args.learner:
        from .exchange import Exchange

        ctx.exchange = Exchange(args.learner, run / "cache")
        if args.mock and stage == "train":
            from ..rl.learner_service import Service

            if args.demos is None or args.rl_config is None:
                raise SystemExit("[run] mock train은 --demos와 --rl-config가 필요하다 (mock-setup 출력)")
            ctx.service = Service(Path(args.learner), args.demos, device="cpu", config=args.rl_config, synthetic=True)
    if not args.mock:
        print(HELP)
    return ctx


# ----- mock files and the mock stage ------------------------------------------------


def mock_setup(output: Path) -> dict:
    """Files for a robot-free run: filled safety.yaml, port.npz at the mock ready pose,
    a small rl.yaml, two mock demos with manifest, init.pt and an empty learner folder."""
    import torch

    from ..robot.mock_rby1 import mock_robot
    from ..rl.train import prepare

    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    (output / "safety.yaml").write_text("# mock only. Never use on the robot.\n" + yaml.safe_dump(mock_values()))
    s = load_safety(output / "safety.yaml")
    rl = yaml.safe_load((REPO / "rby1_resfit/configs/rl.yaml").read_text())
    rl["learner"].update(hidden_dim=32, embed_dim=16, ensemble_size=2)
    rl["training"].update(batch_size=4, capacity=5000, utd=1, learning_starts=10, critic_warmup=2)
    (output / "rl.yaml").write_text(yaml.safe_dump(rl))

    model = ModelM()
    robot = mock_robot(s.hold.hold_time)
    robot.get_observation()
    pose = model.fk(np.asarray(robot.resfit_latest()[0].arrays["position"]))
    port = Port(pose[:3, 3], pose[:3, :3], pose[:3, :3], 0.02)
    port.save(output / "port.npz")

    demos = output / "demos"
    demos.mkdir()
    operator = Operator(say=lambda _: None)
    driver = MockDriver(operator, verdicts=("1",), steps=25)
    env = Rby1Env(robot, operator, mock=True, allow_real=False, commands=True, sleep=driver.tick, say=lambda _: None,
                  grip_close=s.rule.close)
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
                "prefix": 20, "episodes": items, "rotation_axes": [], "alignment_rule": asdict(s.rule)}
    (demos / "manifest.json").write_text(json.dumps(manifest, indent=2))
    (output / "learner/online").mkdir(parents=True)
    torch.set_num_threads(1)
    trainer, demo_hash, _ = prepare(demos, output / "learner/online", config=output / "rl.yaml", synthetic=True)
    trainer.save(output / "init.pt", demo_hash)
    return {k: str(output / k) for k in ("safety.yaml", "port.npz", "rl.yaml", "demos", "init.pt", "learner")}


MOCK_PLAN = (("base_only", {}), ("zero", {}), ("train", {"episodes": 3}), ("eval", {"attempts": 2}),
             ("full", {"attempts": 2}), ("ab", {}))


def stage_mock(run: Path, say=print) -> tuple[bool, list[dict]]:
    """Every sending stage once with stand-ins, in a new folder under `run`. Returns (passed, per-stage rows)."""
    from ..tools import ab_assign

    root = Path(run) / f"mock_{time.time_ns()}"
    files = mock_setup(root / "files")
    ab_assign.plan(root / "ab_plan", 1, 0)
    rows = []
    for stage, options in MOCK_PLAN:
        argv = [stage, "--mock", "--run", str(root / stage), "--calibration", files["port.npz"],
                "--safety", files["safety.yaml"], "--init", files["init.pt"]]
        if stage == "train":
            argv += ["--learner", files["learner"], "--demos", files["demos"], "--rl-config", files["rl.yaml"],
                     "--episodes", str(options["episodes"])]
        if stage == "eval":
            argv += ["--learner", files["learner"], "--attempts", str(options["attempts"])]
        if stage == "full":
            argv += ["--attempts", str(options["attempts"]), "--mock-steps", "25"]
        if stage == "ab":
            argv += ["--ab-dir", str(root / "ab_plan"), "--checkpoint", files["init.pt"]]
        args = parser().parse_args(argv)
        args.say = say
        ctx = build(args, stage)
        try:
            passed, details = run_stage(ctx, stage, args)
        finally:
            ctx.env.stop()
        if passed is None:
            want = options.get("episodes") or options.get("attempts") or details["attempts"]
            passed = details["valid"] >= want and details["system_faults"] == 0 and details["f8"] == 0
        rows.append({"stage": stage, "passed": bool(passed), **details})
    return all(r["passed"] for r in rows), rows


# ----- CLI -------------------------------------------------------------------------


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="stage", required=True)
    sub.add_parser("mock-setup", help="robot-free files for --mock runs").add_argument("--output", type=Path, required=True)
    sub.add_parser("mock", help="every sending stage with stand-ins; unlocks dry for this code").add_argument(
        "--run", type=Path, required=True)
    for name in ("dry", "base_only", "zero", "train", "eval", "ab", "full"):
        s = sub.add_parser(name)
        s.add_argument("--run", type=Path, required=True, help="this executor's run folder")
        s.add_argument("--calibration", type=Path, required=True, help="port.npz from calibrate_port")
        s.add_argument("--init", type=Path, required=True, help="init.pt from train.py init (part of the stage key)")
        s.add_argument("--checkpoint-id", default="", help="π0.5 checkpoint name the server reports")
        s.add_argument("--pi05-host", default="127.0.0.1")
        s.add_argument("--pi05-port", type=int, default=5555)
        s.add_argument("--safety", type=Path, default=SAFETY)
        s.add_argument("--config", type=Path, default=ROBOT_CONFIG)
        s.add_argument("--device", default="cpu", help="actor inference device on this PC")
        s.add_argument("--seed", type=int, default=0)
        s.add_argument("--real", action="store_true", help="connect to the robot (every stage but --mock)")
        s.add_argument("--mock", action="store_true", help="no robot: in-process stand-ins, no stage log")
        s.add_argument("--mock-verdicts", default="1", help="mock only: keys per attempt, e.g. 1,05,s")
        s.add_argument("--mock-steps", type=int, default=6, help="mock only: commands before the verdict key")
        if name in ("eval", "full"):
            s.add_argument("--attempts", type=int, default=10, help="valid (0/1) attempts")
        if name in ("eval", "ab", "full"):
            s.add_argument("--checkpoint", type=Path, required=name == "ab", help="actor snapshot or checkpoint")
        if name in ("train", "eval"):
            s.add_argument("--learner", help="learner run folder: user@host:/path (rsync) or a local path")
        if name == "train":
            s.add_argument("--episodes", type=int, help="stop after this many valid attempts (default: until q)")
            s.add_argument("--demos", type=Path, help="mock only: demos for the in-process learner")
            s.add_argument("--rl-config", type=Path, help="mock only: learner config")
        if name == "ab":
            s.add_argument("--ab-dir", type=Path, required=True, help="folder with ab_key.json from ab_assign plan")
        if name in ("train", "eval", "ab"):
            s.add_argument("--catalogue", type=Path,
                           help="start catalogue from tools.sample_starts: train split for train/eval, evaluation for ab "
                                "(required for a real ab)")
            s.add_argument("--start-tolerance", type=float, nargs=4, metavar=("XYZ_M", "ROT_RAD", "JOINT_RAD", "GRIP"),
                           help="measured positive tolerances of the manual start, required with --catalogue")
    return p


def _evidence(ctx_run: Path, records: Path, rows: list[dict]) -> dict:
    files = {str(records.resolve()): digest(records)}
    for r in rows:
        if r.get("file"):
            files[r["file"]] = r["sha256"]
    return {"records": str(records.resolve()), "files": files}


@contextmanager
def exclusive_session(path: Path):
    """Keep a stable lock file across starts, including exceptional exits."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(f"[run] 이미 실행 중인 세션이 있다: {path}") from None
        yield


def main(argv=None) -> None:
    args = parser().parse_args(argv)
    with ExitStack() as locks:
        if args.stage != "mock-setup":
            run = args.run.resolve()
            locks.enter_context(exclusive_session(run.with_name(f".{run.name}.session.lock")))
            if args.stage == "mock" or not args.mock:
                locks.enter_context(exclusive_session(STAGE_LOG.with_suffix(".jsonl.lock")))
        _execute(args)


def _execute(args) -> None:
    stage = args.stage
    if stage == "mock-setup":
        print(json.dumps(mock_setup(args.output), indent=2))
        return
    if stage == "mock":
        run = Path(args.run)
        records = run / f"stages/mock_{time.time_ns()}.jsonl"
        records.parent.mkdir(parents=True, exist_ok=True)
        key = {"code": code_version()}
        if key["code"] == "unknown":
            raise SystemExit("[run] 코드 버전을 알 수 없다(git도 deploy_stamp.json도 없다)")
        log = StageLog(STAGE_LOG)
        log.record("mock", key, False, status="started")
        passed, rows = stage_mock(run)
        with records.open("w") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
        entry = log.record("mock", key, passed, status="completed", run=str(run),
                           evidence=_evidence(run, records, []), stages={r["stage"]: r["passed"] for r in rows})
        print(json.dumps(entry, indent=2, ensure_ascii=False))
        return
    args.say = print
    if stage == "train" and not args.learner:
        raise SystemExit("[run] train은 --learner가 필요하다")
    if stage == "eval" and args.checkpoint is None and not args.learner:
        raise SystemExit("[run] eval은 --checkpoint 또는 --learner가 필요하다")
    ctx = build(args, stage)
    chain = stage in CHAIN and ctx.log is not None
    if chain:
        ctx.records = ctx.run / f"stages/{stage}_{time.time_ns()}.jsonl"
        ctx.records.parent.mkdir(parents=True, exist_ok=True)
        ctx.records.touch()
        ctx.log.record(stage, ctx.key, False, status="started")  # an interrupted rerun revokes later passes
    try:
        passed, details = run_stage(ctx, stage, args)
    finally:
        ctx.env.stop()
        ctx.env.disarm()
    if ctx.log is not None:
        extra = {}
        if chain:
            rows = [json.loads(line) for line in ctx.records.read_text().splitlines() if line.strip()]
            extra = {"status": "completed", "evidence": _evidence(ctx.run, ctx.records, rows)}
        entry = ctx.log.record(stage, ctx.key, passed, run=str(ctx.run), **extra, **details)
    else:
        entry = {"stage": stage, "passed": passed, "mock": True, **details}
    print(json.dumps(entry, indent=2, ensure_ascii=False))
    if passed is False:
        print(f"[run] {stage} 통과 기준 미달. 다음 단계는 거부된다")
    if not ctx.mock and stage in SENDS:
        print("[run] 세션 종료. 정지는 cancel_control로 했고 disconnect는 하지 않는다. 보조자는 EMO를 계속 들고 있는다")


if __name__ == "__main__":
    main()
