"""Run the RB-Y1 LeRobot pi05_zmq client on the UPC, using the recording configuration."""

import argparse
import os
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
    parser.add_argument("--real", action="store_true", required=True, help="실기 연결 및 정책 제어 시작")
    args = parser.parse_args(argv)
    if args.step < 1 or not 1 <= args.port <= 65535:
        parser.error("체크포인트 번호와 포트를 확인하세요.")
    return args


def main(argv=None):
    args = parse_args(argv)
    if not args.config.is_file():
        raise SystemExit(f"UPC 녹화 저장소 루트에서 설정 경로를 확인하세요. {args.config}")
    settings = yaml.safe_load(args.config.read_text())
    if settings.get("executor", {}).get("allow_real") is not True:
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

    from lerobot_async_inference.robot_client import RobotClientConfig, async_client
    from rby1_resfit.data.qa_episodes import task_prompts
    from rby1_resfit.data.record_with_stages import check_live_devices
    from rby1_resfit.executor.pi05_client import Pi05
    from rby1_resfit.robot.hold_rby1 import rby1_config

    if args.address is not None:
        settings["robot"]["address"] = args.address
    task = task_prompts()[0]
    if settings.get("insert_hand") != "left" or settings.get("task_prompt") != task:
        raise SystemExit("왼손 삽입 설정과 학습 때의 task_prompt를 확인하세요.")
    robot = rby1_config(settings, mock=False)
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
    print(f"RB-Y1  {robot.address}  설정  {args.config.resolve()}\n{task}", flush=True)
    print("실기 제어 시작. 서보가 켜지고 그리퍼가 호밍한 뒤 첫 예측부터 실행합니다.", flush=True)
    # This is the entry point of lerobot-robot-client. Leave its ZMQ transport,
    # observation loop, action queue, control loop and shutdown intact.
    async_client(cfg)


if __name__ == "__main__":
    main()
