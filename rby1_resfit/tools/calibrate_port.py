"""Derive the port frame from paired, previously recorded Model M joint samples."""

import argparse
from pathlib import Path

import numpy as np

from rby1_resfit.executor.kinematics import ModelM, calibrate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pairs", type=Path, help="NPZ with approach_q and inserted_q, each [N,26] radians")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with np.load(args.pairs, allow_pickle=False) as data:
        port = calibrate(ModelM(), data["approach_q"], data["inserted_q"])
    port.save(args.output)
    print(f"Port +Z in base {port.axes[:, 2]}, depth {port.depth:.6f} m, id {port.id}")


if __name__ == "__main__":
    main()
