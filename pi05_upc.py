"""Run the RB-Y1 LeRobot pi05_zmq client on the UPC, using the recording configuration."""

import argparse
import hashlib
import os
from dataclasses import replace
from pathlib import Path

import yaml


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="실제 RB-Y1 양팔과 그리퍼를 연속 제어합니다.", allow_abbrev=False
    )
    parser.add_argument("host", help="4090의 로봇 전용망 IPv4")
    parser.add_argument("step", type=int, help="4090에서 서비스 중인 체크포인트 번호")
    parser.add_argument("port", type=int, nargs="?", default=5555)
    parser.add_argument("--config", type=Path, default=Path("rby1_resfit/configs/robot.yaml"))
    parser.add_argument("--robot.address", dest="address", help="녹화 때 사용한 RB-Y1 주소")
    parser.add_argument(
        "--move-to-ready",
        nargs="?",
        const="local",
        metavar="POSE_ID",
        help="연결 시 UPC의 config_rby1.py 준비 자세로 한 번 이동. ID를 주면 각도 일치 여부도 확인",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--real", action="store_true", help="실기 연결 및 위치 제어 시작")
    mode.add_argument("--check-control", action="store_true", help="로봇·서버 연결 없이 제어 설정만 표시")
    args = parser.parse_args(argv)
    if args.step < 1 or not 1 <= args.port <= 65535:
        parser.error("체크포인트 번호와 포트를 확인하세요.")
    return args


def enable_ready_pose(robot, expected):
    """Check the same body/head targets that Rby1.connect() will use."""
    import numpy as np
    from lerobot_robot_rby1 import config_rby1

    body, _, _, head = config_rby1.ready_pose_for_version(robot.version)
    if np.shape(body) != (20,) or np.shape(head) != (2,):
        raise SystemExit("준비 자세는 몸통 6축, 오른팔 7축, 왼팔 7축, 머리 2축이어야 합니다.")
    degrees = np.rad2deg(np.concatenate((body, head)))
    if not np.isfinite(degrees).all():
        raise SystemExit("준비 자세에 유효하지 않은 각도가 있습니다.")
    # Use a stable fingerprint so an operator can pin a pose without publishing
    # the UPC's local joint angles or modifying the recording plugin.
    values = ",".join(f"{v:.6f}" for v in degrees)
    pose_id = hashlib.sha256(values.encode("ascii")).hexdigest()[:16]
    print(f"준비 자세 {pose_id}  {config_rby1.__file__}", flush=True)
    print(
        f"각도(°) 몸통 {degrees[:6]} 오른팔 {degrees[6:13]} 왼팔 {degrees[13:20]} 머리 {degrees[20:]}",
        flush=True,
    )
    if expected not in ("local", pose_id):
        raise SystemExit("지정한 준비 자세와 UPC 각도가 다릅니다. 실기 연결 전에 중단합니다.")
    robot.move_to_ready_on_connect = True


def position_config(settings, *, offline):
    from lerobot_robot_rby1 import config_rby1
    from rby1_resfit.robot.hold_rby1 import rby1_config

    defaults = rby1_config(settings, mock=offline)
    print(f"[RB-Y1] {config_rby1.__file__}", flush=True)
    print(f"[defaults] action_mode={defaults.action_mode} use_impedance={defaults.use_impedance}", flush=True)
    # Joint space alone does not select the controller. Pin both switches on
    # this client only, without changing the recording plugin's defaults.
    robot = replace(defaults, action_mode="joint", use_impedance=False)
    require_position(robot)
    print(
        f"[control] POSITION action_mode={robot.action_mode} use_impedance={robot.use_impedance}", flush=True
    )
    return robot


def require_position(robot):
    if robot.action_mode != "joint" or robot.use_impedance is not False:
        raise SystemExit("양팔 관절 위치 제어 설정이 아닙니다. 실기 연결 전에 중단합니다.")


def main(argv=None):
    args = parse_args(argv)
    if not args.config.is_file():
        raise SystemExit(f"UPC 녹화 저장소 루트에서 설정 경로를 확인하세요. {args.config}")
    settings = yaml.safe_load(args.config.read_text())
    if args.real and settings.get("executor", {}).get("allow_real") is not True:
        raise SystemExit(f"실기 미허용. 현장 승인 및 {args.config}의 executor.allow_real을 확인하세요.")

    if __name__ == "__main__":
        # Keep the LeRobot runtime and its caches in the UPC recording checkout.
        root = Path.cwd()
        if not (root / "env.sh").is_file() or not (root / "rby1_resfit").is_dir():
            raise SystemExit("UPC의 rby1-vla-rl 폴더에서 실행하세요.")
        os.umask(0o077)
        runtime = root / "runs" / "pi05_upc"
        for name, folder in {
            "XDG_CACHE_HOME": "cache",
            "HF_HOME": "hf",
            "HF_LEROBOT_HOME": "lerobot",
            "HF_LEROBOT_CALIBRATION": "lerobot/calibration",
            "TORCH_HOME": "torch",
            "TMPDIR": "tmp",
            "MPLCONFIGDIR": "mpl",
            "CUDA_CACHE_PATH": "cuda",
        }.items():
            path = runtime / folder
            path.mkdir(parents=True, exist_ok=True)
            os.environ[name] = str(path)

    if args.address is not None:
        settings["robot"]["address"] = args.address
    robot = position_config(settings, offline=args.check_control)
    if args.move_to_ready is not None:
        enable_ready_pose(robot, args.move_to_ready)
    if args.check_control:
        print("설정 확인 완료. 로봇과 추론 서버에 연결하지 않았습니다.")
        return

    from lerobot_async_inference.robot_client import RobotClientConfig, async_client
    from rby1_resfit.data.qa_episodes import task_prompts
    from rby1_resfit.data.record_with_stages import check_live_devices
    from rby1_resfit.executor.pi05_client import Pi05

    task = task_prompts()[0]
    if settings.get("insert_hand") != "left" or settings.get("task_prompt") != task:
        raise SystemExit("왼손 삽입 설정과 학습 때의 task_prompt를 확인하세요.")
    cfg = RobotClientConfig(
        robot=robot,
        task=task,
        backend="pi05_zmq",
        server_address=f"{args.host}:{args.port}",
        fps=30,
        actions_per_chunk=40,
        chunk_size_threshold=0.5,
        aggregate_fn_name="weighted_average",
    )
    checkpoint = f"pi05_rby1_connector/vlarl87_2gpu_ft_b8/{args.step}"
    # Metadata only. All observations and policy actions belong to LeRobot.
    Pi05(args.host, args.port, timeout_ms=5000, checkpoint_id=checkpoint).ping()
    print(f"서버 확인 완료  {cfg.server_address}  {checkpoint}", flush=True)
    check_live_devices(robot)
    require_position(cfg.robot)
    print(f"RB-Y1  {robot.address}  설정  {args.config.resolve()}\n{task}", flush=True)
    if robot.move_to_ready_on_connect:
        print(
            "그리퍼 호밍 후 몸통·양팔·머리를 준비 자세로 이동합니다. 이동 성공 후 추론을 시작합니다.",
            flush=True,
        )
    else:
        print("실기 제어 시작. 서보가 켜지고 그리퍼가 호밍한 뒤 첫 예측부터 실행합니다.", flush=True)
    # This is the entry point of lerobot-robot-client. Leave its ZMQ transport,
    # observation loop, action queue, control loop and shutdown intact.
    async_client(cfg)


if __name__ == "__main__":
    main()
