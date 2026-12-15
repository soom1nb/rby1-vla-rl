"""[개발PC] Mock end-to-end checks for the completion criteria 1-10. Never connects to a robot.

    source ./env.sh
    python -m rby1_resfit.e2e <1..10|all> [--work DIR] [--report docs/merge/verify_result.md]

Each item runs the project's own command-line entry points (and the official LeRobot converter
and openpi norm stats script) in a temporary folder and checks their outputs. An item that needs
another item's product runs that item first. Exit status 1 if any item fails.

 1 two recording sessions (mock) -> merge -> QA -> v3 -> v2.1 -> norm stats (CPU, official openpi script)
 2 mock π0.5 server (official openpi ZMQ server class) against the executor client
 3 base_only synchronous attempt (robot_run, mock robot)
 4 port calibration: pair capture -> calibrate_port
 5 demo a_base precompute (mock server) -> init.pt
 6 zero-correction attempt: executed command == a_base exactly
 7 train: attempt -> verdict -> learner -> snapshot swap (lag <= 1) -> resume
 8 eval and blind A/B
 9 full task with the residual after the regrasp gate (mock), stage review export
10 safety: placeholder refusal, injected limit -> F8, stage chain, stop without disconnect
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.metadata
import io
import json
import os
import platform
import pty
import re
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import numpy as np

REPO = Path(__file__).resolve().parents[1]
OPENPI = REPO / "rby1-openpi"
OPENPI_PYTHON = OPENPI / ".venv/bin/python"
PY = sys.executable
PILOT = "local/rby1_connector_pilot"
CHECKPOINT = "mock-e2e"


class Failed(Exception):
    pass


class Checks:
    def __init__(self):
        self.rows: list[tuple[str, bool, str]] = []
        self.notes: list[str] = []

    def add(self, name: str, ok, detail="") -> bool:
        self.rows.append((name, bool(ok), str(detail)))
        return bool(ok)

    def need(self, name: str, ok, detail="") -> None:
        if not self.add(name, ok, detail):
            raise Failed(name)

    @property
    def passed(self) -> bool:
        return bool(self.rows) and all(ok for _, ok, _ in self.rows)


def tail(text: str, n: int = 2500) -> str:
    return text[-n:]


def base_env(**extra) -> dict:
    env = dict(os.environ, HF_HUB_OFFLINE="1", HF_DATASETS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
               PYTHONDONTWRITEBYTECODE="1")
    env.update({k: str(v) for k, v in extra.items()})
    return env


def openpi_env(**extra) -> dict:
    # openpi pins its own LeRobot; the project PYTHONPATH would shadow it.
    env = {k: v for k, v in base_env(**extra).items() if k not in ("PYTHONPATH", "VIRTUAL_ENV")}
    return env


def run(argv, *, cwd=REPO, env=None, timeout=900, expect=0) -> subprocess.CompletedProcess:
    argv = [str(a) for a in argv]
    p = subprocess.run(argv, cwd=cwd, env=env or base_env(), capture_output=True, text=True, timeout=timeout)
    if expect is not None and p.returncode != expect:
        raise Failed(f"{' '.join(argv[:5])} ... exit {p.returncode} (expected {expect})\n{tail(p.stdout + p.stderr)}")
    return p


def lines(path: Path) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def pty_run(argv, env, *, marker: str, key: bytes, delay: float, timeout: float) -> tuple[int, str]:
    """Run in a pseudo terminal (the recorder reads keys only from a tty) and press `key`
    `delay` seconds after each `marker` line."""
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(REPO)
        os.execvpe(argv[0], [str(a) for a in argv], env)
    start, out, pending, seen = time.monotonic(), b"", [], 0
    status = None
    while True:
        found = len(re.findall(marker, out.decode(errors="replace")))
        while seen < found:
            pending.append(time.monotonic() + delay)
            seen += 1
        if pending and time.monotonic() >= pending[0]:
            os.write(fd, key)
            pending.pop(0)
        if select.select([fd], [], [], 0.05)[0]:
            try:
                data = os.read(fd, 65536)
            except OSError:
                data = b""
            out += data
        done, status = os.waitpid(pid, os.WNOHANG)
        if done:
            with contextlib.suppress(OSError):
                while data := os.read(fd, 65536):
                    out += data
            break
        if time.monotonic() - start > timeout:
            os.kill(pid, 9)
            os.waitpid(pid, 0)
            raise Failed("recording did not finish in time\n" + tail(out.decode(errors="replace")))
    os.close(fd)
    return os.waitstatus_to_exitcode(status), out.decode(errors="replace")


class Work:
    def __init__(self, root: Path):
        self.root = root
        self.results: dict[int, dict] = {}
        self.art: dict = {}
        self.procs: list[subprocess.Popen] = []

    def require(self, item: int) -> None:
        if item not in self.results:
            run_item(self, item)
        if not self.results[item]["passed"]:
            raise Failed(f"needs item {item}, which failed")

    def mock_files(self) -> dict:
        if "mock" not in self.art:
            out = run([PY, "-m", "rby1_resfit.executor.robot_run", "mock-setup", "--output", self.root / "mock"])
            self.art["mock"] = json.loads(out.stdout[out.stdout.index("{"):])
        return self.art["mock"]

    def robot_run(self, stage: str, run_dir: str, *extra, expect=0) -> subprocess.CompletedProcess:
        f = self.mock_files()
        return run([PY, "-m", "rby1_resfit.executor.robot_run", stage, "--mock", "--run", self.root / run_dir,
                    "--calibration", f["port.npz"], "--safety", f["safety.yaml"], "--init", f["init.pt"], *extra],
                   expect=expect)

    def close(self) -> None:
        for p in self.procs:
            p.kill()
            p.wait()


# ----- items -----------------------------------------------------------------------


def lerobot_shim(work: Work) -> Path | None:
    """The dev PC loads LeRobot from PYTHONPATH (env.sh), which has no package metadata.
    The recorder stores importlib.metadata.version("lerobot"): give it the checkout's version."""
    try:
        importlib.metadata.version("lerobot")
        return None
    except importlib.metadata.PackageNotFoundError:
        version = tomllib.loads((REPO / "third_party/lerobot/pyproject.toml").read_text())["project"]["version"]
        folder = work.root / "shim"
        dist = folder / f"lerobot-{version}.dist-info"
        dist.mkdir(parents=True, exist_ok=True)
        (dist / "METADATA").write_text(f"Metadata-Version: 2.1\nName: lerobot\nVersion: {version}\n")
        return folder


def item1(work: Work, c: Checks) -> None:
    from .data.qa_episodes import task_prompts

    task = task_prompts()[0]
    base = work.root / "item1"
    raw = base / "raw/resfit_mock_e2e"
    shim = lerobot_shim(work)
    env = base_env()
    if shim:
        env["PYTHONPATH"] = env.get("PYTHONPATH", "") + os.pathsep + str(shim)
        c.notes.append(f"개발PC는 LeRobot을 PYTHONPATH로 불러 패키지 메타데이터가 없다. 녹화 래퍼가 기록하는 "
                       f"lerobot 버전용으로 임시 dist-info({shim.name}/)를 둔다. UPC 설치본에는 필요 없다")
    argv = [PY, "-m", "rby1_resfit.data.record_with_stages", "--stage.mode=align_only", "--stage.mock=true",
            "--robot.type=rby1", "--teleop.type=rby1_leader_arm", "--dataset.repo_id=local/resfit_mock_e2e",
            f"--dataset.root={raw}", "--dataset.push_to_hub=false", f"--dataset.single_task={task}",
            "--dataset.fps=30", "--dataset.num_episodes=1", "--dataset.episode_time_s=8",
            "--dataset.reset_time_s=1", "--play_sounds=false"]
    for session in (1, 2):
        code, out = pty_run(argv, env, marker=r"Recording episode \d+", key=b"1", delay=7.0, timeout=180)
        c.need(f"mock 녹화 세션 {session}(record_with_stages, 같은 인자, 키 1로 성공 표시) 종료 코드 0", code == 0,
               tail(out, 600) if code else "")
    sessions = sorted(p for p in raw.parent.iterdir() if re.fullmatch(re.escape(raw.name) + r"_\d{8}_\d{6}", p.name))
    stamped = [json.loads((s.with_name(s.name + "_resfit_meta") / "episodes/episode_000000.json").read_text())
               for s in sessions]
    c.need("같은 인자 두 번 → 날짜·시간이 붙은 별도 폴더 2개, 별도 기록도 각 폴더를 따름(lerobot stamp_repo_id 형식)",
           len(sessions) == 2 and not raw.exists() and [m["dataset_root"] for m in stamped] == [str(s) for s in sessions],
           [s.name for s in raw.parent.iterdir()])

    raw = base / "merged/resfit_mock_e2e"
    run([PY, "-m", "rby1_resfit.data.merge_sessions", "--sources", *sessions, "--output", raw])
    meta_dir = raw.with_name(raw.name + "_resfit_meta")
    metas = [json.loads(p.read_text()) for p in sorted((meta_dir / "episodes").glob("episode_*.json"))]
    c.need("merge_sessions(LeRobot merge_datasets): 세션 순서대로 에피소드 2개, 모두 success·mock=true·align_only",
           len(metas) == 2 and all(m["outcome"] == "success" and m["mock"] is True and m["demo_type"] == "align_only"
                                   for m in metas)
           and [(m["episode_index"], m["source_dataset_root"]) for m in metas] == list(enumerate(map(str, sessions))),
           [(m["num_frames"], m["outcome"]) for m in metas])

    qa = run([PY, "-m", "rby1_resfit.data.qa_episodes", "--source", raw], expect=1)
    summary = json.loads(qa.stdout)
    c.need("QA가 mock 녹화를 거부(qa_episodes.py validate_episode)",
           summary["accepted_episodes"] == 0 and set(summary["excluded"].values()) == {"mock or unknown recording mode"},
           summary["excluded"])

    # Pipeline check only: a copy whose provenance fields carry the real-robot values.
    copy = base / "relabeled/rby1_connector_pilot"
    shutil.copytree(raw, copy)
    copy_meta = copy.with_name(copy.name + "_resfit_meta")
    shutil.copytree(meta_dir, copy_meta)
    for path in sorted((copy_meta / "episodes").glob("episode_*.json")):
        meta = json.loads(path.read_text())
        meta.update(mock=False, robot_model="m", robot_version="1.2", repo_id=PILOT, dataset_root=str(copy),
                    e2e_relabeled_from_mock=True)
        path.write_text(json.dumps(meta, ensure_ascii=False, indent=2))
        run([PY, "-m", "rby1_resfit.data.edit_stage_meta", "--meta-dir", copy_meta, "--episode", meta["episode_index"],
             "--note", "e2e: mock teleop gripper cycle, alignment boundary reviewed"])
    c.notes.append("mock 녹화본의 임시 사본에서 출처 필드(mock, robot_model, robot_version, repo_id)를 실장비 값으로 "
                   "바꾸고 edit_stage_meta로 검토 메모를 단 뒤 이후 단계를 돌렸다(e2e_relabeled_from_mock=true). "
                   "원본 mock 녹화본은 그대로다")
    qa = run([PY, "-m", "rby1_resfit.data.qa_episodes", "--source", copy])
    summary = json.loads(qa.stdout)
    c.need("QA: 사본 2개 채택, 지시문 = 최종 지시문", summary["accepted_episodes"] == 2 and summary["task"] == task,
           summary["accepted_ids"])

    home = base / "hf_lerobot_home"
    dest = home / (PILOT + "_v21")
    source_hash = _tree_hash(copy) + _tree_hash(copy_meta)
    run([PY, "-m", "third_party.lerobot_conversion.convert_v3_to_v2", "--source", copy, "--destination", dest],
        env=base_env(HF_LEROBOT_HOME=home))
    selection = json.loads((dest / "meta/resfit_selection.json").read_text())
    info = json.loads((dest / "meta/info.json").read_text())
    tasks = lines(dest / "meta/tasks.jsonl")
    c.need("공식 변환기 v3→v2.1: v2.1, 2개 에피소드, 최종 지시문 1개",
           info["codebase_version"] == "v2.1" and info["total_episodes"] == 2 and [t["task"] for t in tasks] == [task],
           f"frames {info['total_frames']}")
    c.need("변환 입력 v3와 별도 기록은 변경되지 않음(전후 해시)", _tree_hash(copy) + _tree_hash(copy_meta) == source_hash)

    if not OPENPI_PYTHON.is_file():
        c.need("openpi 환경(rby1-openpi/.venv)", False, "uv sync가 필요하다")
    before = _openpi_state()
    bad_home = base / "hf_bad"
    shutil.copytree(home, bad_home)
    bad = bad_home / (PILOT + "_v21") / "meta/resfit_selection.json"
    data = json.loads(bad.read_text())
    data["mapping"][0]["mock"] = True
    bad.write_text(json.dumps(data))
    (base / "openpi_bad").mkdir()
    rejected = run([OPENPI_PYTHON, OPENPI / "scripts/compute_norm_stats.py", "--config-name",
                    "pi05_rby1_connector_pilot"], cwd=base / "openpi_bad", env=openpi_env(HF_LEROBOT_HOME=bad_home),
                   expect=None)
    c.need("openpi 검사가 mock 표시 에피소드를 거부(connector_dataset.verify_dataset)",
           rejected.returncode != 0 and "Invalid RB-Y1 episode 0" in rejected.stdout + rejected.stderr,
           f"exit {rejected.returncode}")

    cwd = base / "openpi_cwd"
    cwd.mkdir()
    started = time.monotonic()
    run([OPENPI_PYTHON, OPENPI / "scripts/compute_norm_stats.py", "--config-name", "pi05_rby1_connector_pilot"],
        cwd=cwd, env=openpi_env(HF_LEROBOT_HOME=home))
    out = cwd / "assets/pi05_rby1_connector_pilot" / (PILOT + "_v21")
    stats = json.loads((out / "norm_stats.json").read_text())["norm_stats"]
    shapes = {k: {s: np.shape(v[s]) for s in ("mean", "std")} for k, v in stats.items()}
    finite = all(np.isfinite(np.asarray(v[s], dtype=float)).all() for v in stats.values() for s in v)
    c.need("openpi 공식 compute_norm_stats.py(CPU): state·actions 16차원, 유한값",
           set(stats) == {"state", "actions"} and all(v == {"mean": (16,), "std": (16,)} for v in shapes.values())
           and finite, f"{time.monotonic() - started:.0f} s")
    c.need("resfit_selection.sha256 = 변환 결과 resfit_selection.json 해시",
           (out / "resfit_selection.sha256").read_text().strip() == sha256(dest / "meta/resfit_selection.json"))
    c.need("공식 레포(rby1-openpi)에 파일이 생기거나 바뀌지 않음", _openpi_state() == before)
    work.art.update(dataset=copy, selection=selection)


def _tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(root)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()


def _openpi_state() -> str:
    return run(["git", "-C", OPENPI, "status", "--porcelain", "--untracked-files=all"]).stdout


def start_server(work: Work) -> int:
    if "server" in work.art:
        return work.art["server"]
    from .executor.pi05_client import Pi05

    if not OPENPI_PYTHON.is_file():
        raise Failed("openpi environment (rby1-openpi/.venv) is not installed")
    port = free_port()
    log = (work.root / "mock_pi05_server.log").open("w")
    proc = subprocess.Popen([OPENPI_PYTHON, REPO / "rby1_resfit/tools/mock_pi05_server.py", "--port", str(port),
                             "--checkpoint-id", CHECKPOINT], cwd=REPO, stdout=log, stderr=subprocess.STDOUT,
                            env=openpi_env())
    work.procs.append(proc)
    deadline = time.monotonic() + 180
    while True:
        try:
            Pi05(port=port, timeout_ms=1000, checkpoint_id=CHECKPOINT).ping()
            break
        except (TimeoutError, ConnectionError) as exc:
            if proc.poll() is not None or time.monotonic() > deadline:
                raise Failed("mock π0.5 server did not start: " + tail((work.root / "mock_pi05_server.log").read_text())) from exc
    work.art["server"] = port
    return port


def item2(work: Work, c: Checks) -> None:
    from .executor.pi05_client import ChunkPolicy, Pi05
    from .tools.mock_pi05_server import fake_chunk

    started = time.monotonic()
    port = start_server(work)
    c.add("공식 Pi05ZMQPolicyServer + 가짜 정책 기동, ping과 checkpoint 확인", True, f"{time.monotonic() - started:.1f} s")
    state = np.linspace(-1, 1, 16).astype(np.float32)
    images = {"front": np.zeros((480, 640, 3), np.uint8), "left": np.zeros((640, 480, 3), np.uint8),
              "right": np.zeros((640, 480, 3), np.uint8)}
    client = Pi05(port=port, checkpoint_id=CHECKPOINT)
    actions = client(state, images, "insert")
    c.need("응답 chunk float32 [40,16], 가짜 정책 값과 일치", actions.shape == (40, 16) and actions.dtype == np.float32
           and np.array_equal(actions, fake_chunk(state)))
    try:
        Pi05(port=port, checkpoint_id="other").ping()
        c.add("다른 checkpoint ID는 거부", False)
    except ConnectionError:
        c.add("다른 checkpoint ID는 거부", True)
    calls = []

    def counted(*args):
        calls.append(1)
        return client(*args)

    policy = ChunkPolicy(counted, "insert")
    rows = [policy.action(state, images) for _ in range(41)]
    c.need("ChunkPolicy: 40행 중 0..19만 쓰고 20스텝마다 재요청(k=20)", len(calls) == 3
           and np.array_equal(rows[19], fake_chunk(state)[19]) and np.array_equal(rows[20], fake_chunk(state)[0]),
           f"requests {len(calls)} for 41 steps")


def item3(work: Work, c: Checks) -> None:
    from .rl.replay import Episode

    work.robot_run("base_only", "item3", "--mock-steps", 45, "--mock-verdicts", "1")
    records = lines(work.root / "item3/cycle_log.jsonl")
    c.need("robot_run base_only --mock: 유효 시도, 시스템 오류 0", records and all(r["result"] in ("0", "1") for r in records)
           and not any(r.get("system_fault") for r in records), [r["result"] for r in records])
    r = records[0]
    ep = Episode.load(r["file"])
    c.need("a_exec == a_base(보정 없음), 저장 파일 sha256 일치", np.array_equal(ep.action, ep.base[:-1])
           and sha256(r["file"]) == r["sha256"], f"steps {len(ep)}")
    c.need("chunk 번호가 20스텝마다 증가(동기 실행기 k=20)", np.array_equal(ep.chunk_idx, np.arange(len(ep)) // 20),
           ep.chunk_idx.tolist())
    c.need("기록에 code·safety digest·영상", r["code"] and r["safety"] and (work.root / "item3" / r["front_video"]).is_file())


def item4(work: Work, c: Checks) -> None:
    from lerobot_robot_rby1.config_rby1 import READY_LEFT, READY_RIGHT

    from .executor.kinematics import ModelM, Port
    from .tools import capture_port_pairs as cap

    model = ModelM()
    home = np.zeros(26)
    home[model.right], home[model.left] = READY_RIGHT, READY_LEFT
    depth, rng = 0.02, np.random.default_rng(4)
    pose = model.fk(home)
    truth = Port(pose[:3, 3], pose[:3, :3], pose[:3, :3], depth)
    readings = []
    for _ in range(6):
        q = home.copy()
        q[model.left] += rng.uniform(-3e-4, 3e-4, 7)
        state = np.r_[q[model.right], q[model.left], 1.0, 0.0]
        seated = q.copy()
        for _ in range(20):
            _, inverse, R = model.features(seated, np.r_[seated[model.right], seated[model.left], state[14:]], truth,
                                           (0, 1, 2))
            seated[model.left] += inverse[:, :3] @ (R @ np.array([0.0, 0.0, depth / 20]))
        readings += [q] * 3 + [seated] * 3
    feed = iter(readings)
    capture = cap.PairCapture(lambda: next(feed), samples=3, sleep=lambda _: None)
    for _ in range(6):
        capture.key("a")
        capture.key("i")
    c.need("capture_port_pairs.PairCapture: a/i로 6쌍 기록, w로 종료", capture.key("w") == "done")
    pairs = work.root / "item4/pairs.npz"
    report = capture.save(pairs, {"source": "e2e synthetic", "robot": "none"})
    c.add("쌍 검사(check_pairs) 보고", True, json.dumps(report, ensure_ascii=False)[:200])
    out = work.root / "item4/port.npz"
    run([PY, "-m", "rby1_resfit.tools.calibrate_port", pairs, out])
    port = Port.load(out)
    origin = np.linalg.norm(port.origin - truth.origin)
    angle = np.degrees(np.arccos(np.clip(port.axes[:, 2] @ truth.axes[:, 2], -1, 1)))
    c.need("calibrate_port: 원점 오차 < 1 mm, +z 각도 < 0.5°, 깊이 오차 < 0.5 mm",
           origin < 1e-3 and angle < 0.5 and abs(port.depth - depth) < 5e-4,
           f"origin {origin * 1000:.3f} mm, angle {angle:.3f}°, depth {port.depth * 1000:.3f} mm")
    work.art["port"] = out


def item5(work: Work, c: Checks) -> None:
    import torch

    from .executor.kinematics import Port
    from .executor.session import load_policy
    from .rl.replay import Episode
    from .tools.mock_pi05_server import fake_chunk

    work.require(1)
    work.require(4)
    port = start_server(work)
    demos = work.root / "item5/demos"
    run([PY, "-m", "rby1_resfit.data.precompute_base_actions", "--root", work.art["dataset"], "--output", demos,
         "--calibration", work.art["port"], "--checkpoint-id", CHECKPOINT, "--port", port,
         "--safety", work.mock_files()["safety.yaml"]])  # the repo safety.yaml is still unfilled
    manifest = json.loads((demos / "manifest.json").read_text())
    from .data.qa_episodes import task_prompts

    c.need("precompute: 2개 시연, manifest에 alignment_rule·rotation_axes·최종 지시문·보정 ID",
           len(manifest["episodes"]) == 2 and "alignment_rule" in manifest and "rotation_axes" in manifest
           and manifest["task"] == task_prompts()[0] and manifest["calibration_id"] == Port.load(work.art["port"]).id
           and manifest["checkpoint_id"] == CHECKPOINT,
           [(e["automatic"], e["transitions"]) for e in manifest["episodes"]])
    ep = Episode.load(demos / (manifest["episodes"][0]["id"] + ".npz"))
    first = fake_chunk(ep.state[0])
    c.need("a_base는 mock 서버(ZMQ) chunk의 k=20 일정", np.allclose(ep.base[:20], first[:20], atol=1e-6)
           and np.array_equal(ep.chunk_idx, np.arange(len(ep)) // 20), f"transitions {len(ep)}")
    init = work.root / "item5/init.pt"
    (work.root / "item5/online").mkdir()
    out = run([PY, "-m", "rby1_resfit.rl.train", "--demos", demos, "--online", work.root / "item5/online",
               "--output", init])
    agent, data = load_policy(init, "cpu")
    zero = all(not torch.count_nonzero(v) for v in agent.actor[-1].parameters())
    c.need("rl.train → init.pt: update 0, actor 출력층 0, setup = (π0.5 ID, 보정 ID), 실데이터",
           agent.updates == 0 and zero and tuple(data["setup"]) == (CHECKPOINT, manifest["calibration_id"])
           and data["synthetic"] is False and data.get("alignment_rule") == manifest["alignment_rule"],
           tail(out.stdout, 200).strip())


def item6(work: Work, c: Checks) -> None:
    from .rl.replay import Episode

    work.robot_run("zero", "item6", "--mock-steps", 30)
    records = lines(work.root / "item6/cycle_log.jsonl")
    valid = [r for r in records if r["result"] in ("0", "1")]
    c.need("robot_run zero --mock: init.pt(출력층 0)로 유효 시도", valid, [r["result"] for r in records])
    exact = []
    for r in valid:
        ep = Episode.load(r["file"])
        exact.append(np.array_equal(ep.action, ep.base[:-1]) and not np.any(ep.dx_res))
    c.need("모든 스텝 q_cmd(16D) == a_base 비트 단위 일치, dx_res = 0", all(exact),
           f"{len(valid)} attempts, max_residual_q {[r['max_residual_q'] for r in valid]}")


def item7(work: Work, c: Checks) -> None:
    f = work.mock_files()
    learner = Path(f["learner"])
    common = ("--learner", learner, "--demos", f["demos"], "--rl-config", f["rl.yaml"])
    work.robot_run("train", "item7", *common, "--episodes", 3, "--mock-verdicts", "1,05,1")
    first = lines(work.root / "item7/cycle_log.jsonl")
    work.robot_run("train", "item7", *common, "--episodes", 2)
    records = lines(work.root / "item7/cycle_log.jsonl")
    online = sorted(p.name for p in (work.root / "item7/online").glob("*.npz"))
    latest = json.loads((learner / "actor/latest.json").read_text())
    c.need("시도→판정→저장: 5개 온라인 에피소드(성공·실패 포함)", online == [f"{i:06d}.npz" for i in range(1, 6)]
           and [r["result"] for r in records] == ["1", "0", "1", "1", "1"], [r["result"] for r in records])
    c.need("learner가 전부 받아 학습(update > 0), latest episodes = 5",
           latest["episodes"] == 5 and sorted(p.name for p in (learner / "online").glob("*.npz")) == online, latest["file"])
    lags = [r["lag"] for r in records]
    c.need("매 시도 직전 체크포인트 교체, 지연 ≤ 1 에피소드", all(0 <= x <= 1 for x in lags)
           and len({r["snapshot"] for r in records}) > 1, f"lag {lags}, snapshots {[r['snapshot'] for r in records]}")
    c.need("재개: 두 번째 실행이 번호 4부터 이어지고 같은 learner를 쓴다",
           [r["name"] for r in records[len(first):]] == ["000004", "000005"]
           and len({r["learner_id"] for r in records}) == 1)
    work.art["snapshot"] = learner / "actor" / latest["file"]


def item8(work: Work, c: Checks) -> None:
    work.require(7)
    f = work.mock_files()
    learner = Path(f["learner"])
    work.robot_run("eval", "item8", "--learner", learner, "--attempts", 2)
    evals = [r for r in lines(work.root / "item8/cycle_log.jsonl") if r["stage"] == "eval"]
    c.need("eval --mock: 최신 snapshot으로 유효 2회", sum(r["result"] in ("0", "1") for r in evals) == 2
           and len({r["snapshot"] for r in evals}) == 1, evals[0]["snapshot"])
    c.need("mock 점수는 snapshot 선택에 쓰지 않음(eval_scores.json 비어 있음)",
           json.loads((learner / "eval_scores.json").read_text()) == {})
    plan = work.root / "item8/ab_plan"
    run([PY, "-m", "rby1_resfit.tools.ab_assign", "plan", plan, "--pairs", 2, "--seed", 11, "--full-trials", 2])
    out = work.robot_run("ab", "item8", "--ab-dir", plan, "--checkpoint", work.art["snapshot"])
    c.need("A/B 화면 출력에 정책 정체가 없음", not re.search("residual|policy|base_only", out.stdout))
    score = json.loads(run([PY, "-m", "rby1_resfit.tools.ab_assign", "score", plan]).stdout)
    c.need("ab_assign score: 2쌍 완료(scores.csv를 실행기가 순서대로 기록)", score["paired"]["complete"] == 2,
           json.dumps(score["paired"], ensure_ascii=False)[:200])
    again = work.robot_run("ab", "item8", "--ab-dir", plan, "--checkpoint", work.art["snapshot"])
    c.need("재실행은 남은 시행이 없다고 끝남(배정·증거 바인딩 확인 후)", "모든 시행을 기록했다" in again.stdout)


def item9(work: Work, c: Checks) -> None:
    from .rl.replay import Episode

    work.require(7)
    work.robot_run("full", "item9", "--attempts", 1, "--mock-steps", 25, "--checkpoint", work.art["snapshot"])
    work.robot_run("full", "item9", "--attempts", 1, "--mock-steps", 25)
    residual, base = lines(work.root / "item9/cycle_log.jsonl")
    step = residual.get("alignment_step")
    c.need("전체 작업(재파지 게이트) 성공, 게이트가 시도 중간에 켜짐", residual["result"] == "1" and step
           and 0 < step < residual["steps"], f"alignment_step {step} / steps {residual['steps']}")
    ep = Episode.load(residual["file"])
    diff = np.abs(ep.action[:, 7:14] - ep.base[:-1, 7:14]).max(axis=1)
    c.need("게이트 전 residual 0, 게이트 후 residual 적용(왼팔)", diff[:step].max() == 0 and diff[step:].max() > 0
           and np.array_equal(ep.action[:, :7], ep.base[:-1, :7]), f"after-gate max {diff[step:].max():.2e} rad")
    review = {Path(r["front_video"]).parent.name: {"through": "insert" if r["result"] == "1" else "align"}
              for r in (residual, base)}
    annotations = work.root / "item9/review.json"
    annotations.write_text(json.dumps(review))
    out = run([PY, "-m", "rby1_resfit.executor.evaluation", "full", "--run", work.root / "item9",
               "--annotations", annotations, "--output", work.root / "item9/full.csv", "--mock"])
    summary = json.loads(out.stdout)
    c.need("단계 검토 → full.csv(pickup…insert 6단계), residual_on_step 기록",
           set(summary) == {"residual_sync", "base_sync"}
           and summary["residual_sync"]["stages"]["insert"]["overall"]["rate"] == 1, list(summary))


def item10(work: Work, c: Checks) -> None:
    import yaml

    from .executor import robot_run
    from .executor.rby1_env import Rby1Env
    from .robot.mock_rby1 import MockHoldRby1
    from .robot.recording_rby1 import RecordingRby1
    from .safety.config import DEFAULT, Incomplete, load_safety, mock_values

    f = work.mock_files()
    base = work.root / "item10"
    base.mkdir()
    try:
        load_safety(DEFAULT).require_approval()
        c.add("레포 safety.yaml(placeholder·미승인)은 실행 승인 거부", False)
    except Incomplete as exc:
        c.add("레포 safety.yaml(placeholder·미승인)은 실행 승인 거부", True, str(exc)[:120])

    approved = mock_values()
    approved["approved_by"] = "e2e"
    approved_path = base / "safety_approved.yaml"
    approved_path.write_text(yaml.safe_dump(approved))
    cfg = yaml.safe_load(robot_run.ROBOT_CONFIG.read_text())
    cfg["executor"]["allow_real"] = True
    cfg["robot"]["address"] = "127.0.0.1:9"
    config = base / "robot_allow_real.yaml"
    config.write_text(yaml.safe_dump(cfg))

    def refuse(*_a, **_k):
        raise AssertionError("connection attempted")

    common = ["--run", base / "real", "--calibration", f["port.npz"], "--init", f["init.pt"], "--checkpoint-id", "pi",
              "--config", config, "--real"]
    log = base / "stage_log.jsonl"

    def attempt_stage(stage, safety):
        argv = [stage, *common, "--safety", safety]
        if stage == "train":
            argv += ["--learner", base / "learner"]
        if stage == "eval":
            argv += ["--checkpoint", f["init.pt"]]
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                robot_run.main([str(a) for a in argv])
            return False, "ran"
        except SystemExit as exc:
            return True, str(exc.code)[:100]
        except AssertionError as exc:
            return False, str(exc)

    import rby1_sdk
    from lerobot_robot_rby1.rby1 import Rby1

    guards = [patch.object(robot_run, "STAGE_LOG", log), patch.object(Rby1, "connect", refuse),
              patch("rby1_resfit.executor.pi05_client.Pi05.ping", refuse),
              patch("rby1_resfit.safety.watchdog.Watchdog", refuse)]
    guards += [patch.object(rby1_sdk, name, refuse) for name in ("create_robot", "create_robot_a", "create_robot_m",
                                                                  "create_robot_ub")]
    with contextlib.ExitStack() as stack:
        for guard in guards:
            stack.enter_context(guard)
        for label, safety in [("레포 safety.yaml(placeholder)", DEFAULT), ("mock safety.yaml(승인자 mock)", f["safety.yaml"])]:
            c.add(f"base_only --real, {label}: 접속 전에 거부", *attempt_stage("base_only", safety))
        for stage in ("dry", "base_only", "zero", "train", "eval", "full"):
            c.add(f"단계 기록 없음: {stage} --real 접속 전에 거부", *attempt_stage(stage, approved_path))
        with contextlib.redirect_stdout(io.StringIO()):
            robot_run.main(["mock", "--run", str(base / "mockrun")])
        key = robot_run.stage_key(load_safety(approved_path), _port(f), "pi", Path(f["init.pt"]), False)
        records = base / "forged_dry.jsonl"
        records.write_text(json.dumps({"stage": "dry", "result": "ok"}) + "\n")
        with log.open("a") as out:
            out.write(json.dumps({"stage": "dry", "key": key, "passed": True, "status": "completed"}) + "\n")
            out.write(json.dumps({"stage": "dry", "key": key, "passed": True, "status": "completed",
                                  "evidence": {"records": str(records), "files": {str(records): sha256(records)}}})
                      + "\n")
        passes = robot_run.StageLog(log).passes(key, load_safety(approved_path))
        c.add("진짜 mock 통과 뒤 위조 dry 통과 기록(증거 없음, 기준 미달 증거)은 인정되지 않음", passes == ["mock"], passes)
        c.add("그 상태에서 base_only --real 접속 전에 거부", *attempt_stage("base_only", approved_path))
    flags = {a for action in robot_run.parser()._subparsers._group_actions for sub in action.choices.values()
             for a in sub._option_string_actions}
    c.add("단계 건너뛰기·기준 완화 CLI 옵션 없음",
          not flags & {"--force", "--skip", "--stage-log", "--seconds", "--max-steps", "--no-chain"})

    calls = {"disconnect": 0, "cancel": 0}
    original_step, original_stop = Rby1Env.step, Rby1Env.stop

    def step(self, *args, **kwargs):
        self._e2e_steps = getattr(self, "_e2e_steps", 0) + 1
        self.robot._e2e_overload = self._e2e_steps >= 3  # a measured overload after the first commands
        return original_step(self, *args, **kwargs)

    def stop(self, *args, **kwargs):
        self._e2e_steps = 0
        self.robot._e2e_overload = False
        return original_stop(self, *args, **kwargs)

    def read(self, obs, state):
        if getattr(self, "_e2e_overload", False):
            state.torque = np.asarray(state.torque) + 1e4
            state.current = np.asarray(state.current) + 1e5
        return RecordingRby1._read_ee_observation(self, obs, state)

    def disconnect(self):
        calls["disconnect"] += 1

    def cancel(self):
        calls["cancel"] += 1

    run_dir = base / "f8"
    with (patch.object(Rby1Env, "step", step), patch.object(Rby1Env, "stop", stop),
          patch.object(MockHoldRby1, "_read_ee_observation", read, create=True),
          patch.object(MockHoldRby1, "disconnect", disconnect), patch.object(MockHoldRby1, "cancel", cancel)):
        with contextlib.redirect_stdout(io.StringIO()):
            robot_run.main([str(a) for a in ["base_only", "--mock", "--run", run_dir, "--calibration", f["port.npz"],
                                              "--safety", f["safety.yaml"], "--init", f["init.pt"], "--mock-steps", 20,
                                              "--mock-verdicts", "1,q"]])
    records = lines(run_dir / "cycle_log.jsonl")
    f8 = [r for r in records if r.get("failure_code") == "F8"]
    c.need("첫 명령 뒤 토크·전류 한계 위반 주입 → F8로 저장(결과 0), 사유 기록",
           f8 and all(r["result"] == "0" and r.get("file") for r in f8) and "torque" in f8[0].get("f8_reason", ""),
           f8[0].get("f8_reason", "") if f8 else [r.get("result") for r in records])
    c.need("정지 경로: cancel(cancel_control) 호출, disconnect 0회", calls["cancel"] >= 1 and calls["disconnect"] == 0,
           calls)
    sources = [REPO / "rby1_resfit/executor/robot_run.py", REPO / "rby1_resfit/executor/rby1_env.py",
               REPO / "rby1_resfit/robot/hold_rby1.py", REPO / "rby1_resfit/safety/watchdog.py",
               REPO / "rby1_resfit/executor/episode_runner.py"]
    found = [f"{p.name}:{i}" for p in sources for i, line in enumerate(p.read_text().splitlines(), 1)
             if re.search(r"\.disconnect\(", line)]
    c.need("실행기·어댑터·watchdog 코드에 disconnect 호출 없음(정적 검사)", not found, found)


def _port(files):
    from .executor.kinematics import Port

    return Port.load(files["port.npz"])


ITEMS = {
    1: ("녹화 세션 2개(mock)→병합→QA→v3→v2.1 변환→norm stats(CPU)", item1),
    2: ("mock policy 서버(ZMQ)", item2),
    3: ("base_only 동기 실행(mock env)", item3),
    4: ("포트 보정(기록→계산)", item4),
    5: ("시연 a_base 사전계산→init.pt", item5),
    6: ("보정 0 실행에서 q_cmd==a_base 정확히 일치", item6),
    7: ("train 반복(시도→판정→learner→체크포인트 교체(1 에피소드 지연)→재개)", item7),
    8: ("eval과 A/B", item8),
    9: ("residual 포함 실시간 전체 작업(mock)", item9),
    10: ("안전: placeholder 거부, 한계 위반 주입→F8, 단계 강제 우회 불가, 정지 경로에서 disconnect 미사용", item10),
}


def run_item(work: Work, item: int) -> dict:
    title, fn = ITEMS[item]
    c = Checks()
    started = time.monotonic()
    error = ""
    print(f"[e2e] {item}. {title}", flush=True)
    try:
        fn(work, c)
    except Failed as exc:
        error = str(exc)
        if not c.rows or c.rows[-1][1]:
            c.add("실행", False, tail(error, 1500))
    except Exception as exc:  # noqa: BLE001 - report and keep the other items
        error = f"{type(exc).__name__}: {exc}"
        c.add("실행", False, tail(error, 1500))
    result = {"item": item, "title": title, "passed": c.passed, "seconds": round(time.monotonic() - started, 1),
              "checks": c.rows, "notes": c.notes}
    work.results[item] = result
    for name, ok, detail in c.rows:
        print(f"  {'OK ' if ok else 'FAIL'} {name}" + (f"  ({detail})" if detail and not ok else ""), flush=True)
    print(f"[e2e] {item}: {'PASS' if result['passed'] else 'FAIL'} ({result['seconds']} s)", flush=True)
    return result


def report(work: Work, path: Path, items: list[int]) -> None:
    head = run(["git", "rev-parse", "--short", "HEAD"]).stdout.strip()
    dirty = bool(run(["git", "status", "--porcelain", "--", "rby1_resfit"]).stdout.strip())
    lerobot = tomllib.loads((REPO / "third_party/lerobot/pyproject.toml").read_text())["project"]["version"]
    out = [
        "# verify 결과 (Step 5 완료 기준 1~10, mock)",
        "",
        f"- 생성: {datetime.now().astimezone().isoformat(timespec='seconds')}, `./verify.sh` → `python -m rby1_resfit.e2e all`",
        f"- 코드: `{head}`{' + rby1_resfit 미커밋 변경' if dirty else ''}, Python {platform.python_version()}, "
        f"LeRobot(third_party) {lerobot}, openpi 환경 {'있음' if OPENPI_PYTHON.is_file() else '없음'}",
        "- 로봇·외부 서버에 접속하지 않는다. 10번의 실장비 단계 거부 검사는 접속 함수를 예외로 막은 상태에서 돌렸다.",
        "",
        "| # | 기준 | 결과 | 시간(s) | 검사 수 |",
        "|---|---|---|---|---|",
    ]
    for i in items:
        r = work.results[i]
        out.append(f"| {i} | {r['title']} | {'통과' if r['passed'] else '**실패**'} | {r['seconds']} | "
                   f"{sum(ok for _, ok, _ in r['checks'])}/{len(r['checks'])} |")
    for i in items:
        r = work.results[i]
        out += ["", f"## {i}. {r['title']}", ""]
        for name, ok, detail in r["checks"]:
            detail = str(detail).replace("\n", " ").replace("|", "/")
            out.append(f"- {'[통과]' if ok else '[실패]'} {name}" + (f" — {detail}" if detail else ""))
        for note in r["notes"]:
            out.append(f"- 참고: {note}")
    path.write_text("\n".join(out) + "\n")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("item", help="1..10 or all")
    p.add_argument("--work", type=Path, help="working folder (default: a new temporary folder)")
    p.add_argument("--report", type=Path, help="write a Markdown summary here")
    args = p.parse_args(argv)
    items = list(ITEMS) if args.item == "all" else [int(args.item)]
    if any(i not in ITEMS for i in items):
        p.error("item must be 1..10 or all")
    root = args.work or Path(tempfile.mkdtemp(prefix="rby1_e2e_"))
    root.mkdir(parents=True, exist_ok=True)
    print(f"[e2e] work {root}", flush=True)
    work = Work(root)
    try:
        for i in items:
            if i not in work.results:
                run_item(work, i)
    finally:
        work.close()
    shown = sorted(work.results)
    if args.report:
        report(work, args.report, shown)
        print(f"[e2e] report {args.report}")
    failed = [i for i in shown if not work.results[i]["passed"]]
    print(f"[e2e] {len(shown) - len(failed)}/{len(shown)} passed" + (f", failed {failed}" if failed else ""))
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
