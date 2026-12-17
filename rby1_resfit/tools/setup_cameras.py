"""Set only the three serials in robot.yaml, or export a separate *.local.yaml."""

import argparse
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import yaml

from ..data.record_with_stages import DEFAULT_CONFIG, cameras_arg
from ..executor.pi05_client import CAMERAS


def _field(node, name):
    matches = [value for key, value in node.value if key.value == name]
    if len(matches) != 1:
        raise ValueError(f"Expected one YAML field named {name}")
    return matches[0]


def save_mapping(output, mapping, connected=None):
    if set(mapping) != set(CAMERAS):
        raise ValueError("Identify front, left and right cameras")
    if connected is not None and not set(mapping.values()) <= set(connected):
        raise ValueError("Identify all three connected cameras")
    text = DEFAULT_CONFIG.read_bytes().decode("utf-8")
    cfg = yaml.safe_load(text)
    cameras = _field(yaml.compose(text, Loader=yaml.SafeLoader), "cameras")
    edits = []
    for name, serial in mapping.items():
        serial = str(serial).strip()
        cfg["cameras"][name]["serial"] = serial
        node = _field(_field(cameras, name), "serial")
        edits.append((node.start_mark.index, node.end_mark.index, json.dumps(serial)))
    cameras_arg(cfg, allow_placeholder=False)
    # Patch only scalar spans so custom settings, inline comments and formatting survive.
    for start, end, value in sorted(edits, reverse=True):
        text = text[:start] + value + text[end:]
    if yaml.safe_load(text) != cfg:
        raise ValueError("Camera mapping would change unrelated YAML fields")
    output = Path(output).expanduser()
    if output.is_symlink():
        raise ValueError("Choose a regular configuration file")
    if output.resolve() != DEFAULT_CONFIG:
        if not output.name.endswith(".local.yaml"):
            raise ValueError("Use robot.yaml or a new *.local.yaml file")
        with open(output, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
            stream.write(text)
        return

    # Replace the tracked file only after validating the entire new mapping.
    stream = NamedTemporaryFile(dir=output.parent, delete=False)
    tmp = Path(stream.name)
    try:
        with stream:
            stream.write(text.encode("utf-8"))
        tmp.replace(output)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, default=DEFAULT_CONFIG)
    p.add_argument("--from-config", type=Path, help="Copy only camera serials from YAML without opening devices")
    args = p.parse_args()
    if args.from_config:
        previous = yaml.safe_load(args.from_config.expanduser().read_text())["cameras"]
        save_mapping(args.output, {name: previous[name]["serial"] for name in CAMERAS})
    else:
        import pyrealsense2 as rs

        devices = [d.get_info(rs.camera_info.serial_number) for d in rs.context().query_devices()]
        print(f"Found {len(devices)} RealSense devices. Enter serials by physical location.")
        save_mapping(args.output, {k: input(k + " > ").strip() for k in CAMERAS}, devices)
    print(f"Saved {args.output}. Check the three views in the pilot.")
    if args.output.expanduser().resolve() == DEFAULT_CONFIG:
        print("robot.yaml is tracked by Git. Keep device serials out of commits.")


if __name__ == "__main__":
    main()
