"""Build a private camera mapping from operator-identified, connected serials."""

import argparse
import os
from pathlib import Path

import yaml

from ..data.record_with_stages import cameras_arg
from ..executor.pi05_client import CAMERAS

CONFIGS = Path(__file__).resolve().parents[1] / "configs"


def save_mapping(output, mapping, connected):
    if set(mapping) != set(CAMERAS) or not set(mapping.values()) <= set(connected):
        raise ValueError("Identify all three connected cameras")
    cfg = yaml.safe_load((CONFIGS / "robot.yaml").read_text())
    for name, serial in mapping.items():
        cfg["cameras"][name]["serial"] = serial
    cameras_arg(cfg, allow_placeholder=False)
    if not output.name.endswith(".local.yaml"):
        raise ValueError("Use a git-ignored *.local.yaml file")
    with open(output, "x", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        yaml.safe_dump(cfg, stream, sort_keys=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, default=CONFIGS / "robot.local.yaml")
    args = p.parse_args()
    import pyrealsense2 as rs

    devices = [
        d.get_info(rs.camera_info.serial_number) for d in rs.context().query_devices()
    ]
    print(
        f"Found {len(devices)} RealSense devices. Enter serials by physical location."
    )
    save_mapping(args.output, {k: input(k + " > ").strip() for k in CAMERAS}, devices)
    print(f"Saved {args.output}. Check the three views in the pilot.")


if __name__ == "__main__":
    main()
