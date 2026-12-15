"""RB-Y1 LeRobot recording with stage keys and torque/current sidecars.

  ./rby1-record --mock --dataset.repo_id=local/mock --dataset.num_episodes=1
  ./rby1-record --real --dataset.repo_id=local/rby1_connector_pilot --dataset.num_episodes=4
  ./rby1-record --real --dataset.repo_id=NAME/SET --resume=true --dataset.root=SESSION

--real activates the robot and grippers. Configure robot.local.yaml first.
--mock never connects. Old --stage.mock / --stage.confirm_real flags still work.
--stage.mode=full (default) or align_only. --stage.config=FILE overrides the YAML path.
New sessions append _YYYYMMDD_HHMMSS to --dataset.root (default HF_LEROBOT_HOME/repo_id).
The task, cameras, address, robot and teleoperator come from the project defaults.
Defaults include --dataset.num_episodes=50 --dataset.fps=30 --dataset.push_to_hub=false
--dataset.episode_time_s=60 --dataset.reset_time_s=60 --display_data=false --play_sounds=false. See docs/05.
"""

from __future__ import annotations

import importlib.metadata
import json
import math
import re
import subprocess
import sys
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

import yaml

from rby1_resfit.data.stage_recorder import HELP, StageRecorder

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "robot.yaml"


STAGE_KEYS = {"mode", "config", "meta_dir", "cameras", "mock", "confirm_real"}
# Keep untrusted overrides of the nested draccus objects out of the CLI. In
# particular no second robot/teleop/camera object or abbreviated --push_to_hu.
RECORD_KEYS = {
    "robot.type",
    "robot.address",
    "robot.id",
    "teleop.type",
    "teleop.id",
    "dataset.repo_id",
    "dataset.root",
    "dataset.fps",
    "dataset.single_task",
    "dataset.push_to_hub",
    "dataset.num_episodes",
    "dataset.episode_time_s",
    "dataset.reset_time_s",
    "dataset.num_image_writer_processes",
    "dataset.num_image_writer_threads_per_camera",
    "dataset.video_encoding_batch_size",
    "dataset.streaming_encoding",
    "dataset.encoder_queue_maxsize",
    "dataset.encoder_threads",
    "dataset.rgb_encoder.vcodec",
    "dataset.vcodec",
    "play_sounds",
    "display_data",
    "resume",
}


def split_args(argv: list[str]) -> tuple[dict[str, str], list[str]]:
    stage, rest, seen = {}, [], set()
    it = iter(argv)
    for tok in it:
        if tok in ("--real", "--mock"):
            if "stage.mock" in seen or "stage.confirm_real" in seen:
                sys.exit("[stage] --real/--mock과 기존 장비 선택 인자를 중복 사용할 수 없다")
            seen.update(("stage.mock", "stage.confirm_real"))
            stage.update(
                mock="true" if tok == "--mock" else "false",
                confirm_real="true" if tok == "--real" else "false",
            )
            continue
        key, sep, value = tok.removeprefix("--").partition("=")
        if not sep:
            value = next(it, "")
        if not tok.startswith("--") or key in seen or not value.strip() or value.startswith("--"):
            sys.exit(f"[stage] 중복 또는 잘못된 인자 {tok}")
        seen.add(key)
        if key.startswith("stage.") and key[6:] in STAGE_KEYS:
            stage[key[6:]] = value
        elif key in RECORD_KEYS:
            rest.append(f"--{key}={value}")
        else:
            sys.exit(f"[stage] 지원하지 않는 옵션 --{key}")
    return stage, rest


def arg_value(args: list[str], key: str) -> str | None:
    return next((a.split("=", 1)[1] for a in args if a.startswith(key + "=")), None)


def cameras_arg(cfg: dict, allow_placeholder: bool) -> str:
    layout = {"front": (640, 480, 0), "left": (480, 640, 90), "right": (480, 640, 90)}
    if not isinstance(cfg.get("cameras"), dict) or set(cfg["cameras"]) != set(layout):
        sys.exit("[stage] front, left, right 카메라가 모두 필요하다")
    cams, seen = {}, set()
    for name, shape in layout.items():
        c = cfg["cameras"][name]
        if (
            not isinstance(c, dict)
            or (c.get("width"), c.get("height"), c.get("rotation")) != shape
            or c.get("fps") != 30
        ):
            sys.exit(f"[stage] {name} 카메라 해상도, 회전, fps 오류")
        serial = str(c.get("serial", "")).strip()
        placeholder = allow_placeholder and serial == f"<{name.upper()}_SERIAL>"
        if serial in seen or not (placeholder or re.fullmatch(r"[0-9]+", serial) and serial.strip("0")):
            sys.exit(f"[stage] {name} 카메라 시리얼 누락, 형식 오류 또는 중복")
        seen.add(serial)
        cams[name] = {
            "type": "intelrealsense",
            "serial_number_or_name": serial,
            "fps": 30,
            "width": c["width"],
            "height": c["height"],
            "rotation": c["rotation"],
        }
    return "--robot.cameras=" + json.dumps(cams)


def load_config(stage: dict, args: list[str]) -> dict:
    default = DEFAULT_CONFIG.with_name("robot.local.yaml") if stage.get("mock") == "false" else DEFAULT_CONFIG
    config = Path(stage.get("config", default)).expanduser()
    if not config.is_file():
        sys.exit(f"[stage] 설정 파일이 없다: {config}. 카메라 설정: python -m rby1_resfit.tools.setup_cameras")
    cfg = yaml.safe_load(config.read_text())
    reference = yaml.safe_load(DEFAULT_CONFIG.read_text())
    if cfg.get("task_prompt") != reference["task_prompt"]:
        if (
            arg_value(args, "--dataset.single_task") is not None
            or cfg.get("task_prompt") not in reference.get("legacy_task_prompts", ())
        ):
            sys.exit("[stage] 로컬 설정의 task_prompt를 configs/robot.yaml의 최종 지시문으로 갱신하세요(ADR-035)")
        # Reuse only the hardware settings. Do not rewrite the UPC's local file or old sessions.
        cfg["task_prompt"] = reference["task_prompt"]
        print("[stage] 이전 지시문을 감지했다. 이번 녹화에 왼손 최초 파지·재파지·삽입 지시문을 적용한다")
    return cfg


def validate_options(stage: dict, args: list[str], cfg: dict) -> bool:
    stage.setdefault("mode", "full")
    defaults = {
        "robot.type": "rby1",
        "teleop.type": "rby1_leader_arm",
        "dataset.single_task": cfg["task_prompt"],
        "dataset.fps": "30",
        "dataset.push_to_hub": "false",
        "play_sounds": "false",
    }
    if stage.get("mock") == "false":
        defaults["robot.address"] = cfg["robot"]["address"]
    for key, value in defaults.items():
        if arg_value(args, f"--{key}") is None:
            args.append(f"--{key}={value}")
    if stage.get("mode") not in ("full", "align_only"):
        sys.exit("[stage] --stage.mode=full 또는 --stage.mode=align_only 가 필요하다")
    if stage.get("mock") not in ("true", "false"):
        sys.exit("[stage] 장비 선택이 필요하다. 실장비는 --real, 모의 녹화는 --mock")
    mock = stage["mock"] == "true"
    if stage.get("confirm_real", "false") != ("false" if mock else "true"):
        sys.exit("[stage] 실장비 녹화에만 --stage.confirm_real=true 가 필요하다")
    if stage.get("cameras", "config") != "config":
        sys.exit("[stage] 카메라 변경은 robot.yaml에서만 가능하다")
    if arg_value(args, "--robot.type") != "rby1" or arg_value(args, "--teleop.type") != "rby1_leader_arm":
        sys.exit("[stage] --robot.type=rby1 --teleop.type=rby1_leader_arm 이 필요하다")
    if not mock and arg_value(args, "--robot.address") != cfg["robot"]["address"]:
        sys.exit("[stage] --robot.address가 장비 설정과 다르다")
    if cfg.get("insert_hand") != "left" or arg_value(args, "--dataset.single_task") != cfg["task_prompt"]:
        sys.exit("[stage] 왼손 삽입 및 고정 지시문이 필요하다")
    if cfg["dataset"]["fps"] != 30 or arg_value(args, "--dataset.fps") != "30":
        sys.exit("[stage] --dataset.fps=30 이 필요하다")
    if arg_value(args, "--dataset.push_to_hub") != "false":
        sys.exit("[stage] --dataset.push_to_hub=false 가 필요하다")
    for key in ("--resume", "--play_sounds", "--display_data", "--dataset.streaming_encoding"):
        if arg_value(args, key) not in (None, "true", "false"):
            sys.exit(f"[stage] 잘못된 {key} 값")
    try:
        count = int(arg_value(args, "--dataset.num_episodes") or "50")
        duration = float(arg_value(args, "--dataset.episode_time_s") or "60")
        reset = float(arg_value(args, "--dataset.reset_time_s") or "60")
    except ValueError:
        sys.exit("[stage] 녹화 횟수·시간은 숫자로 지정해야 한다")
    if count < 1 or not math.isfinite(duration) or duration <= 0 or not math.isfinite(reset) or reset < 0:
        sys.exit("[stage] 녹화 횟수·시간 범위 오류")
    repo_id = arg_value(args, "--dataset.repo_id")
    if not repo_id or not re.fullmatch(r"[\w-]+/[\w-]+", repo_id):
        sys.exit("[stage] --dataset.repo_id=소유자/이름 이 필요하다")
    if mock and repo_id in (cfg["dataset"]["repo_id"], cfg["dataset"]["pilot_repo_id"]):
        sys.exit("[stage] 모의 녹화는 별도 데이터셋을 사용해야 한다")
    args.append(cameras_arg(cfg, allow_placeholder=mock))
    return mock


STAMP = re.compile(r"_\d{8}_\d{6}$")


def session_suffix(config_cls: Any, repo_id: str) -> str:
    """lerobot's own session tag: DatasetRecordConfig.stamp_repo_id (lerobot/configs/dataset.py:78-89)."""
    cfg = config_cls(repo_id=repo_id, single_task="")
    if not hasattr(cfg, "stamp_repo_id"):
        return datetime.now().strftime("_%Y%m%d_%H%M%S")
    cfg.stamp_repo_id()
    return cfg.repo_id[len(repo_id) :]


def validate_destination(root: Path, meta_dir: Path, resume: bool, expected: dict) -> None:
    if root in meta_dir.parents or meta_dir in root.parents or root == meta_dir:
        sys.exit("[stage] 데이터셋과 메타데이터는 별도 폴더에 저장해야 한다")
    if not resume:
        if root.exists() or (
            meta_dir.exists()
            and (not meta_dir.is_dir() or any(p.is_file() or p.is_symlink() for p in meta_dir.rglob("*")))
        ):
            sys.exit("[stage] 데이터셋 또는 메타데이터가 이미 있다. 이어서 녹화하려면 --resume=true")
        return
    info_path = root / "meta/info.json"
    if not info_path.is_file():
        sys.exit("[stage] --resume=true 에 필요한 데이터셋이 없다")
    info = json.loads(info_path.read_text())
    count = info["total_episodes"]
    if info["codebase_version"] != "v3.0" or info["robot_type"] != "rby1" or info["fps"] != 30:
        sys.exit("[stage] 이어서 녹화할 데이터셋의 버전 또는 형식이 다르다")
    for folder, suffix in (("episodes", "json"), ("torque", "npz")):
        paths = {p.name for p in (meta_dir / folder).glob(f"episode_*.{suffix}")}
        if (
            type(count) is not int
            or count < 1
            or paths != {f"episode_{i:06d}.{suffix}" for i in range(count)}
        ):
            sys.exit("[stage] 데이터셋과 메타데이터 에피소드가 일치하지 않는다")
    for i in range(count):
        meta = json.loads((meta_dir / "episodes" / f"episode_{i:06d}.json").read_text())
        if (
            meta.get("episode_index") != i
            or meta.get("mock") is not expected["mock"]
            or any(meta.get(k) != v for k, v in expected.items())
        ):
            sys.exit(f"[stage] 이어서 녹화할 세션의 설정이 다르다 (에피소드 {i})")


def check_live_devices(cfg: Any) -> None:
    """Read device identities before any ready-pose or leader motion."""
    import pyrealsense2 as rs
    from lerobot_robot_rby1.model_probe import detect_model_and_version

    connected = {d.get_info(rs.camera_info.serial_number) for d in rs.context().query_devices()}
    missing = [name for name, c in cfg.cameras.items() if c.serial_number_or_name not in connected]
    if missing:
        sys.exit(f"[stage] 연결된 RealSense에서 카메라를 찾을 수 없다 {missing}")
    model, version = detect_model_and_version(cfg.address, cfg.connect_timeout_sec)
    if (model, version) != ("m", "1.2"):
        sys.exit(f"[stage] Model M 1.2 필요. 감지된 모델 {model}, 버전 {version}")
    cfg.model, cfg.version = model, version


def _git_rev(path: Path) -> str | None:
    try:
        return (
            subprocess.run(
                ["git", "-C", str(path), "rev-parse", "--short", "HEAD"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            ).stdout.strip()
            or None
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _buffer_size(dataset: Any) -> int | None:
    for owner in (getattr(dataset, "writer", None), dataset):
        buf = getattr(owner, "episode_buffer", None)
        if isinstance(buf, dict) and "size" in buf:
            return int(buf["size"])
    return None


def install_hooks(lr: Any, recorder: StageRecorder, mock: bool, stack: ExitStack) -> None:
    from lerobot_robot_rby1.config_rby1 import Rby1Config
    from lerobot_robot_rby1.rby1 import Rby1

    required = (
        "make_robot_from_config",
        "make_teleoperator_from_config",
        "init_keyboard_listener",
        "LeRobotDataset",
        "record_loop",
        "main",
    )
    missing = [n for n in required if not hasattr(lr, n)]
    missing += [
        f"LeRobotDataset.{n}"
        for n in ("add_frame", "save_episode", "clear_episode_buffer", "num_episodes")
        if not hasattr(getattr(lr, "LeRobotDataset", object), n)
    ]
    if not hasattr(Rby1, "_read_ee_observation"):
        missing.append("Rby1._read_ee_observation")
    if missing:
        sys.exit(f"[stage] 이 lerobot/플러그인 버전과 래퍼가 맞지 않는다: {missing}")

    from rby1_resfit.robot.recording_rby1 import RecordingRby1

    if mock:
        from rby1_resfit.robot.mock_rby1 import MockRecordingRby1, MockTeleop

    def make_robot(cfg: Any) -> Any:
        if recorder.events["stop_recording"]:
            sys.exit("[stage] 녹화 시작 취소")
        if not isinstance(cfg, Rby1Config):
            sys.exit("[stage] --robot.type=rby1만 지원한다")
        if set(cfg.cameras) != {"front", "left", "right"}:
            sys.exit("[stage] 파싱된 카메라 구성이 잘못되었다")
        if not mock:
            check_live_devices(cfg)
            if recorder.events["stop_recording"]:
                sys.exit("[stage] 녹화 시작 취소")
        robot = (MockRecordingRby1 if mock else RecordingRby1)(cfg)
        recorder.robot = robot
        return robot

    stack.enter_context(patch.object(lr, "make_robot_from_config", make_robot))

    if mock:

        def mock_teleop(cfg: Any) -> Any:
            return MockTeleop(cfg, recorder.robot.action_features)

        stack.enter_context(patch.object(lr, "make_teleoperator_from_config", mock_teleop))

    def init_keyboard_listener(*args: Any, **kwargs: Any) -> Any:
        # The wrapper already started LeRobot's terminal reader before device setup.
        # Share events without starting a second listener or a global keyboard hook.
        return None, recorder.events

    stack.enter_context(patch.object(lr, "init_keyboard_listener", init_keyboard_listener))

    orig_loop = lr.record_loop

    def record_loop(*args: Any, **kwargs: Any) -> Any:
        recorder.start_loop(recording=kwargs.get("dataset") is not None, duration=kwargs["control_time_s"])
        try:
            result = orig_loop(*args, **kwargs)
        finally:
            recorder.end_loop()
        dataset = kwargs.get("dataset")
        if dataset is not None and _buffer_size(dataset) == 0 and not recorder.events["rerecord_episode"]:
            raise SystemExit("[stage] 저장된 프레임이 없어 빈 에피소드를 남기지 않고 종료한다")
        return result

    stack.enter_context(patch.object(lr, "record_loop", record_loop))

    ds = lr.LeRobotDataset
    orig_add, orig_save, orig_clear = ds.add_frame, ds.save_episode, ds.clear_episode_buffer

    def add_frame(self: Any, *args: Any, **kwargs: Any) -> Any:
        frame = args[0] if args else kwargs["frame"]
        command = recorder.robot.resfit_take_command(self.features["action"]["names"])
        if not recorder.accept_frame():
            return None
        frame["action"] = command
        out = orig_add(self, *args, **kwargs)
        recorder.on_add_frame()
        return out

    def save_episode(self: Any, *args: Any, **kwargs: Any) -> Any:
        size = _buffer_size(self)
        ep = recorder.begin_save(int(self.num_episodes))
        if ep.frames == 0:
            raise SystemExit("[stage] 빈 에피소드는 저장할 수 없다")
        out = orig_save(self, *args, **kwargs)
        recorder.finish_save(ep, size)
        return out

    def clear_episode_buffer(self: Any, *args: Any, **kwargs: Any) -> Any:
        out = orig_clear(self, *args, **kwargs)
        recorder.on_clear()
        return out

    for name, hook in (
        ("add_frame", add_frame),
        ("save_episode", save_episode),
        ("clear_episode_buffer", clear_episode_buffer),
    ):
        stack.enter_context(patch.object(ds, name, hook))


def main(argv: list[str] | None = None) -> None:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv in (["--help"], ["-h"]):
        print(__doc__, HELP, sep="\n")
        return
    stage, args = split_args(argv)
    cfg = load_config(stage, args)
    mock = validate_options(stage, args, cfg)
    mode, task = stage["mode"], cfg["task_prompt"]
    if not mock and not sys.stdin.isatty():
        sys.exit("[stage] 실장비 녹화에는 보조자 키를 입력할 터미널(TTY)이 필요하다")

    import lerobot_robot_rby1  # noqa: F401  (registers --robot.type=rby1)

    try:
        import lerobot_teleoperator_rby1  # noqa: F401
    except ImportError:
        if not mock:
            raise
    import lerobot.scripts.lerobot_record as lr
    from lerobot.utils.constants import HF_LEROBOT_HOME

    repo_id = arg_value(args, "--dataset.repo_id")
    resume = arg_value(args, "--resume") == "true"
    stamp = "" if resume else session_suffix(lr.DatasetRecordConfig, repo_id)
    root = Path(arg_value(args, "--dataset.root") or HF_LEROBOT_HOME / repo_id).expanduser().resolve()
    if mock and STAMP.sub("", root.name) in {cfg["dataset"][k].split("/")[-1] for k in ("repo_id", "pilot_repo_id")}:
        sys.exit("[stage] 모의 녹화는 별도 경로를 사용해야 한다")
    root = root.with_name(root.name + stamp)
    args = [arg for arg in args if not arg.startswith("--dataset.root=")]
    args.append(f"--dataset.root={root}")
    # We already used LeRobot's timestamp above. Avoid generating a different
    # timestamp after device setup; the stable ID matches the JSON sidecars.
    if hasattr(lr.DatasetRecordConfig, "no_stamp"):
        args.append("--dataset.no_stamp=true")
    meta_dir = Path(stage.get("meta_dir") or f"{root}_resfit_meta").expanduser().resolve()
    if stage.get("meta_dir"):
        meta_dir = meta_dir.with_name(meta_dir.name + stamp)
    expected = {"repo_id": repo_id, "task": task, "fps": 30, "insert_hand": "left", "mock": mock}
    validate_destination(root, meta_dir, resume, expected)

    recorder = StageRecorder(
        meta_dir,
        mode,
        30,
        task,
        cfg["insert_hand"],
        extra_meta={
            "repo_id": repo_id,
            "dataset_root": str(root),
            "lerobot_version": importlib.metadata.version("lerobot"),
            "rb_git_rev": _git_rev(Path(__file__).resolve().parents[2]),
            "mock": mock,
        },
    )
    with ExitStack() as stack:
        install_hooks(lr, recorder, mock, stack)
        if sys.stdin.isatty():
            from rby1_resfit.data.recording_keys import RecordingKeys

            listener = RecordingKeys(recorder)
            listener.start()
            stack.callback(listener.stop)
        print(f"[stage] mode={mode} mock={mock} lerobot={importlib.metadata.version('lerobot')}")
        print(f"[stage] dataset={root}  meta={meta_dir}")
        print(HELP, flush=True)
        stack.enter_context(patch.object(sys, "argv", [sys.argv[0], *args]))
        try:
            lr.main()
        finally:
            print(recorder.summary())


if __name__ == "__main__":
    main()
