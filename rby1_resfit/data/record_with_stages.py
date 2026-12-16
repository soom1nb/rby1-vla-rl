"""RB-Y1 LeRobot recording with stage keys and torque/current sidecars.

  ./rby1-record --mock --dataset.repo_id=local/mock --dataset.num_episodes=1
  ./rby1-record --real --dataset.repo_id=local/rby1_connector_pilot --dataset.num_episodes=4
  ./rby1-record --real --dataset.repo_id=NAME/SET --resume=true --dataset.root=SESSION

--real activates the robot and grippers. Configure robot.local.yaml first.
--mock never connects to hardware. Old --stage.mock / --stage.confirm_real flags still work.
--stage.mode=full (default) or align_only. --stage.config=FILE overrides the YAML path.
Explicit LeRobot options override defaults, e.g. --dataset.fps=15 --dataset.single_task="test".
New sessions append _YYYYMMDD_HHMMSS to the folder unless --dataset.no_stamp=true.
One session folder contains data/, meta/, videos/ and resfit_meta/ (stage JSON and robot NPZ).
--dataset.push_to_hub=true publishes one LeRobot dataset per recording at ORG/NAME_YYYYMMDD_HHMMSS.
--dataset.no_stamp=true uses the exact ID. --stage.hub_layout=sessions selects the older archive layout.
Includes resfit_meta/ with local paths and free-form notes removed. Private by default.
--dataset.private=false explicitly allows public upload. No upload unless requested.
Defaults include --dataset.num_episodes=50 --dataset.fps=30 --dataset.push_to_hub=false
--dataset.episode_time_s=60 --dataset.reset_time_s=60 --display_data=false --play_sounds=true.
See docs/recording_options.md for available options, resume and Hub behavior.
"""

from __future__ import annotations

import importlib.metadata
import json
import math
import re
import shlex
import subprocess
import sys
from contextlib import ExitStack
from copy import copy
from pathlib import Path
from typing import Any
from unittest.mock import patch

import yaml

from rby1_resfit.data.session_paths import RESFIT_META, session_meta_dir
from rby1_resfit.data.stage_recorder import HELP, StageRecorder

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "robot.yaml"


STAGE_KEYS = {"mode", "config", "meta_dir", "cameras", "mock", "confirm_real", "hub_layout"}
# Forward individual LeRobot fields. Its typed RecordConfig parser checks the
# selected robot/teleop plugin and rejects unknown fields and abbreviations.
# Do not accept a second config file or a whole object overriding the CLI.
RECORD_FIELDS = {
    "play_sounds", "display_data", "display_mode", "display_ip", "display_port",
    "display_compressed_images", "resume",
}
# draccus parses values as YAML. Keep free text (including ':' and '#'),
# identifiers with leading zeroes, and paths exactly as the shell supplied them.
LITERAL_FIELDS = {
    "--dataset.single_task", "--dataset.root", "--dataset.repo_id",
    "--robot.address", "--robot.id", "--teleop.id", "--robot.port", "--teleop.port",
}
ALIASES = {"dataset.vcodec": "dataset.rgb_encoder.vcodec"}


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
        key = ALIASES.get(key, key)
        if not tok.startswith("--") or key in seen or not value.strip() or value.startswith("--"):
            sys.exit(f"[stage] 중복 또는 잘못된 인자 {tok}")
        seen.add(key)
        if key.startswith("stage.") and key[6:] in STAGE_KEYS:
            stage[key[6:]] = value
        elif key in RECORD_FIELDS or re.fullmatch(r"(?:robot|teleop|dataset)(?:\.\w+)+", key):
            rest.append(f"--{key}={value}")
        else:
            sys.exit(f"[stage] 지원하지 않는 옵션 --{key}")
    return stage, rest


def arg_value(args: list[str], key: str) -> str | None:
    return next((a.split("=", 1)[1] for a in args if a.startswith(key + "=")), None)


def cameras_arg(cfg: dict, allow_placeholder: bool) -> str:
    """Strict project layout for RL execution and the camera setup tool only."""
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
    """Load project defaults without requiring device-specific YAML for CLI cameras."""
    base = yaml.safe_load(DEFAULT_CONFIG.read_text())
    rby1 = arg_value(args, "--robot.type") in (None, "rby1")
    need_local = (
        stage.get("mock") == "false" and rby1
        and arg_value(args, "--robot.cameras") is None
        and stage.get("cameras", "config") == "config"
    )
    local = DEFAULT_CONFIG.with_name("robot.local.yaml")
    use_local = need_local or (rby1 and stage.get("mock") == "false" and local.is_file())
    default = local if use_local else DEFAULT_CONFIG
    path = Path(stage.get("config", default)).expanduser()
    if not path.is_file():
        sys.exit(f"[stage] 설정 파일이 없다: {path}. 카메라 설정: python -m rby1_resfit.tools.setup_cameras")
    if path == DEFAULT_CONFIG:
        return base
    config = yaml.safe_load(path.read_text())
    if not isinstance(config, dict):
        sys.exit(f"[stage] YAML 설정 형식 오류: {path}")
    cfg = base | config
    for section in ("robot", "dataset"):
        if not isinstance(config.get(section, {}), dict):
            sys.exit(f"[stage] YAML {section} 설정 형식 오류")
        cfg[section] = base[section] | config.get(section, {})
    # Old UPC setup files include a copy of the old project prompt. A CLI
    # prompt always wins, including when intentionally recording another task.
    if arg_value(args, "--dataset.single_task") is None and cfg["task_prompt"] in base.get("legacy_task_prompts", ()):
        cfg["task_prompt"] = base["task_prompt"]
        print("[stage] 이전 지시문을 감지했다. 이번 녹화에 왼손 최초 파지·재파지·삽입 지시문을 적용한다")
    return cfg


def recording_cameras(cfg: dict, mock: bool) -> str:
    """Convert YAML shorthand to LeRobot camera configs. The RL layout stays separate."""
    if not isinstance(cfg.get("cameras"), dict):
        sys.exit("[stage] YAML cameras 설정 형식 오류")
    cameras = {}
    serials = set()
    for name, spec in cfg["cameras"].items():
        if not isinstance(spec, dict):
            sys.exit(f"[stage] {name} 카메라 설정 형식 오류")
        camera = dict(spec)
        if "serial" in camera:
            camera["serial_number_or_name"] = str(camera.pop("serial")).strip()
        if camera.setdefault("type", "intelrealsense") == "intelrealsense":
            serial = str(camera.get("serial_number_or_name", "")).strip()
            placeholder = mock and serial == f"<{name.upper()}_SERIAL>"
            if not serial or serial in serials or (not placeholder and (serial.startswith("<") or not serial.strip("0"))):
                sys.exit(f"[stage] {name} 카메라 시리얼 누락, 형식 오류 또는 중복")
            serials.add(serial)
            camera["serial_number_or_name"] = serial
        cameras[name] = camera
    return json.dumps(cameras)


def validate_options(stage: dict, args: list[str], cfg: dict) -> bool:
    """Fill omissions only. Compatibility with training is decided by QA, not by recording."""
    mode = stage.setdefault("mode", "full")
    if mode not in ("full", "align_only"):
        sys.exit("[stage] --stage.mode=full 또는 --stage.mode=align_only 가 필요하다")
    if stage.setdefault("hub_layout", "root") not in ("root", "sessions"):
        sys.exit("[stage] --stage.hub_layout=root 또는 sessions를 지정한다")
    if stage.get("mock") not in ("true", "false"):
        sys.exit("[stage] 장비 선택이 필요하다. 실장비는 --real, 모의 녹화는 --mock")
    mock = stage["mock"] == "true"
    if stage.get("confirm_real", "false") != ("false" if mock else "true"):
        sys.exit("[stage] 실장비 녹화에만 --stage.confirm_real=true 가 필요하다")

    def default(key: str, value: Any) -> None:
        if arg_value(args, f"--{key}") is None:
            args.append(f"--{key}={value}")

    default("robot.type", cfg["robot"].get("type", "rby1"))
    default("teleop.type", cfg.get("teleop", {}).get("type", "rby1_leader_arm"))
    default("dataset.single_task", cfg["task_prompt"])
    default("dataset.fps", cfg["dataset"].get("fps", 30))
    default("dataset.push_to_hub", "false")
    default("dataset.private", "true")
    default("play_sounds", "true")

    for key in (
        "resume", "play_sounds", "display_data", "dataset.streaming_encoding",
        "dataset.push_to_hub", "dataset.private", "dataset.no_stamp", "dataset.video",
    ):
        value = arg_value(args, "--" + key)
        if value is not None and value.lower() not in ("true", "false"):
            sys.exit(f"[stage] --{key} 값은 true 또는 false여야 한다")
    try:
        fps = int(arg_value(args, "--dataset.fps"))
        count = int(arg_value(args, "--dataset.num_episodes") or "50")
        duration = float(arg_value(args, "--dataset.episode_time_s") or "60")
        reset = float(arg_value(args, "--dataset.reset_time_s") or "60")
    except ValueError:
        sys.exit("[stage] 녹화 FPS·횟수·시간은 숫자로 지정해야 한다")
    if fps < 1 or count < 1 or not math.isfinite(duration) or duration <= 0 or not math.isfinite(reset) or reset < 0:
        sys.exit("[stage] 녹화 FPS·횟수·시간 범위 오류")
    repo_id = arg_value(args, "--dataset.repo_id")
    if not repo_id or not re.fullmatch(r"[\w-]+/[\w-]+", repo_id):
        sys.exit("[stage] --dataset.repo_id=소유자/이름 이 필요하다")
    if mock and repo_id in (cfg["dataset"]["repo_id"], cfg["dataset"]["pilot_repo_id"]):
        sys.exit("[stage] 모의 녹화는 별도 데이터셋을 사용해야 한다")

    rby1 = arg_value(args, "--robot.type") == "rby1"
    if rby1:
        default("robot.address", cfg["robot"]["address"])
    source = stage.get("cameras", "config")
    explicit = arg_value(args, "--robot.cameras")
    if source == "cli" and explicit is None:
        sys.exit("[stage] --stage.cameras=cli에는 --robot.cameras가 필요하다")
    if source not in ("config", "cli"):
        if explicit is not None or not source.lstrip().startswith("{"):
            sys.exit("[stage] 카메라 설정은 한 번만 지정한다. --robot.cameras='{...}'")
        default("robot.cameras", source)
    elif explicit is None and rby1:
        default("robot.cameras", recording_cameras(cfg, mock))
    return mock


STAMP = re.compile(r"_\d{8}_\d{6}$")


def session_suffix(dataset: Any) -> str:
    """Use LeRobot's timestamp on a copy without resetting the user's encoder options."""
    stamped = copy(dataset)
    stamped.stamp_repo_id()
    return stamped.repo_id[len(dataset.repo_id) :]


def hub_destination(repo_id: str, layout: str, stamp: str, root: Path, resume: bool, no_stamp: bool) -> str:
    """Keep the original recording ID for QA, and reuse the local timestamp on the Hub."""
    if layout == "sessions" or no_stamp:
        return repo_id
    if resume:
        match = STAMP.search(root.name)
        stamp = match[0] if match and not repo_id.endswith(match[0]) else ""
    return repo_id + stamp


def validate_destination(
    root: Path, meta_dir: Path, resume: bool, expected: dict, *, robot_type: str = "rby1"
) -> None:
    if meta_dir == root or meta_dir in root.parents or (
        root in meta_dir.parents and meta_dir != root / RESFIT_META
    ):
        sys.exit("[stage] 데이터셋 내부의 기록 경로는 resfit_meta/만 사용할 수 있다")
    if meta_dir.is_symlink():
        sys.exit("[stage] 메타데이터 경로가 심볼릭 링크다. 실제 폴더를 지정한다")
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
    if info["codebase_version"] != "v3.0" or info["robot_type"] != robot_type:
        sys.exit("[stage] 이어서 녹화할 데이터셋의 버전 또는 로봇 종류가 다르다")
    if info["fps"] != expected.get("fps", info["fps"]):
        sys.exit(f"[stage] 기존 세션은 {info['fps']} Hz다. FPS를 바꾸려면 새 세션으로 녹화한다")
    files = [("episodes", "json")]
    if robot_type == "rby1":
        files.append(("torque", "npz"))
    for folder, suffix in files:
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
    from lerobot_robot_rby1.model_probe import detect_model_and_version

    # Only RealSense devices are enumerated by pyrealsense2. Other LeRobot
    # camera plugins perform their own device checks when connecting.
    realsense = {
        name: str(c.serial_number_or_name)
        for name, c in cfg.cameras.items()
        if getattr(c, "type", "intelrealsense") == "intelrealsense"
    }
    if realsense:
        import pyrealsense2 as rs

        connected = {d.get_info(rs.camera_info.serial_number) for d in rs.context().query_devices()}
        missing = [name for name, serial in realsense.items() if serial not in connected]
        if missing or len(set(realsense.values())) != len(realsense):
            sys.exit(f"[stage] 연결된 RealSense 시리얼 누락 또는 중복 {missing}")
    model, version = detect_model_and_version(cfg.address, cfg.connect_timeout_sec)
    if (model, version) != ("m", "1.2"):
        sys.exit(f"[stage] Model M 1.2 필요. 감지된 모델 {model}, 버전 {version}")
    if (
        getattr(cfg, "model", "auto").lower() not in ("auto", model)
        or getattr(cfg, "version", "auto") not in ("", "auto", version)
    ):
        sys.exit("[stage] 지정한 RB-Y1 모델 또는 버전이 연결된 장비와 다르다")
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
        "record",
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

    original_make_robot = lr.make_robot_from_config

    def make_robot(cfg: Any) -> Any:
        if recorder.events["stop_recording"]:
            sys.exit("[stage] 녹화 시작 취소")
        if not isinstance(cfg, Rby1Config):
            if mock:
                sys.exit("[stage] 선택한 로봇의 모의 어댑터가 없다")
            recorder.robot = original_make_robot(cfg)
            return recorder.robot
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
        if hasattr(recorder.robot, "resfit_take_command"):
            frame["action"] = recorder.robot.resfit_take_command(self.features["action"]["names"])
        if not recorder.accept_frame():
            return None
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
    mode = stage["mode"]
    if not mock and not sys.stdin.isatty():
        sys.exit("[stage] 실장비 녹화에는 보조자 키를 입력할 터미널(TTY)이 필요하다")

    import lerobot_robot_rby1  # noqa: F401  (registers --robot.type=rby1)

    try:
        import lerobot_teleoperator_rby1  # noqa: F401
    except ImportError:
        if not mock:
            raise
    import draccus
    import lerobot.scripts.lerobot_record as lr
    from draccus.utils import DecodingError
    from lerobot.utils.constants import HF_LEROBOT_HOME

    # Use the same typed parser and plugin registration as lerobot-record.
    # Parse once so the writer, metadata and resume checks all see the same values.
    lr.register_third_party_plugins()
    typed_args = []
    for arg in args:
        key, value = arg.split("=", 1)
        typed_args.append(f"{key}={json.dumps(value, ensure_ascii=False)}" if key in LITERAL_FIELDS else arg)
    try:
        record = draccus.parse(config_class=lr.RecordConfig, args=typed_args)
    except (DecodingError, ValueError) as exc:
        sys.exit(f"[stage] {exc}")
    dataset = record.dataset
    repo_id = dataset.repo_id
    robot_type = record.robot.type
    if mock and robot_type != "rby1":
        sys.exit("[stage] 선택한 로봇의 모의 어댑터가 없다. 실장비 연결 없이 중단한다")
    resume = record.resume
    stamp = "" if resume else session_suffix(dataset)
    root = Path(dataset.root or HF_LEROBOT_HOME / repo_id).expanduser().resolve()
    if mock and STAMP.sub("", root.name) in {cfg["dataset"][k].split("/")[-1] for k in ("repo_id", "pilot_repo_id")}:
        sys.exit("[stage] 모의 녹화는 별도 경로를 사용해야 한다")
    prefix = root
    root = prefix.with_name(prefix.name + stamp)
    # Stamp only once. Local metadata retains the input ID to keep sessions mergeable.
    layout = stage["hub_layout"]
    hub_id = hub_destination(repo_id, layout, stamp, root, resume, dataset.no_stamp)
    dataset.root = root
    dataset.no_stamp = True
    meta_dir = session_meta_dir(root) if resume else root / RESFIT_META
    if stage.get("meta_dir"):
        custom = Path(stage["meta_dir"]).expanduser().resolve()
        if custom == prefix / RESFIT_META:
            meta_dir = root / RESFIT_META
        elif custom == prefix or prefix in custom.parents:
            sys.exit("[stage] 데이터셋 내부의 기록 경로는 resfit_meta/만 사용할 수 있다")
        else:
            meta_dir = custom.with_name(custom.name + stamp)
    # LeRobot v3 can store different tasks per episode but has one FPS per dataset.
    hand = cfg["insert_hand"] if robot_type == "rby1" else None
    expected = {"repo_id": repo_id, "fps": dataset.fps, "insert_hand": hand, "mock": mock}
    validate_destination(root, meta_dir, resume, expected, robot_type=robot_type)

    recorder = StageRecorder(
        meta_dir,
        mode,
        dataset.fps,
        dataset.single_task,
        hand,
        extra_meta={
            "repo_id": repo_id,
            "robot_type": robot_type,
            "teleop_type": record.teleop.type,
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
        print(f"[stage] fps={dataset.fps} task={dataset.single_task}")
        if record.play_sounds:
            # A failed blocking spd-say during shutdown must not interrupt finalize/disconnect.
            original_log_say = lr.log_say

            def log_say(*args: Any, **kwargs: Any) -> None:
                try:
                    original_log_say(*args, **kwargs)
                except (subprocess.SubprocessError, OSError) as exc:
                    print(f"[stage] 음성 안내 실패, 녹화 처리는 계속한다 ({exc})", file=sys.stderr)

            stack.enter_context(patch.object(lr, "log_say", log_say))
        if dataset.push_to_hub:
            from rby1_resfit.data.hub_sessions import upload_session

            # Keep LeRobot's shutdown order: finalize, disconnect, then upload if non-empty.
            def push_session(self: Any, *, tags: list[str] | None, private: bool) -> None:
                try:
                    upload_session(root, hub_id, meta_dir=meta_dir, private=private, tags=tags, layout=layout)
                except Exception:
                    retry = [
                        "python", "-m", "rby1_resfit.data.hub_sessions", "upload",
                        "--repo-id", hub_id, "--source", str(root), "--meta-dir", str(meta_dir),
                        "--layout", layout,
                    ]
                    if not private:
                        retry.append("--public")
                    print(f"[hub] 업로드 실패. 로컬 원본 유지. 재시도 명령\n{shlex.join(retry)}", file=sys.stderr)
                    raise

            stack.enter_context(patch.object(lr.LeRobotDataset, "push_to_hub", push_session))
            visibility = "비공개" if dataset.private else "공개 허용"
            destination = f"{hub_id}/sessions/{root.name}/" if layout == "sessions" else hub_id
            print(f"[stage] HF 업로드 예정 {destination} (resfit_meta 포함, {visibility})")
        project_task = yaml.safe_load(DEFAULT_CONFIG.read_text())["task_prompt"]
        if robot_type != "rby1" or dataset.fps != 30 or dataset.single_task != project_task:
            print("[stage] 프로젝트 기본 설정과 다르다. 녹화 후 학습용 검수를 별도로 확인한다")
        print(HELP, flush=True)
        try:
            lr.record(record)
        finally:
            print(recorder.summary())


if __name__ == "__main__":
    main()
