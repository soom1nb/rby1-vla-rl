"""Offline RB-Y1 M v1.2 geometry. Uses only SDK dynamics, never a robot connection."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.spatial.transform import Rotation

URDF = Path(__file__).resolve().parents[2] / "rby1-sdk/models/rby1m/urdf/model_v1.2.urdf"
DAMPING = 0.01


def finite(value, shape):
    array = np.asarray(value, dtype=np.float64)
    if array.shape != shape or not np.isfinite(array).all():
        raise ValueError(f"Expected finite {shape}, got {array.shape}")
    return array


def rotation(value):
    R = finite(value, (3, 3))
    if not np.allclose(R.T @ R, np.eye(3), atol=1e-6) or np.linalg.det(R) < 0:
        raise ValueError("Expected a proper rotation")
    return R


@dataclass(frozen=True)
class Port:
    origin: np.ndarray  # EE location at mouth of port, in base coordinates
    axes: np.ndarray  # columns x,y,z of port expressed in base
    approach: np.ndarray  # EE rotation at aligned approach, in base
    depth: float

    def __post_init__(self):
        object.__setattr__(self, "origin", finite(self.origin, (3,)))
        for name in ("axes", "approach"):
            object.__setattr__(self, name, rotation(getattr(self, name)))
        if not np.isfinite(self.depth) or self.depth <= 0:
            raise ValueError("Need positive measured insertion depth in metres")

    @property
    def id(self):
        values = np.r_[self.origin, self.axes.ravel(), self.approach.ravel(), self.depth, DAMPING]
        return hashlib.sha256(URDF.read_bytes() + values.astype("<f8").tobytes()).hexdigest()

    def error(self, pose):
        position = self.axes.T @ (pose[:3, 3] - self.origin)
        # Zero orientation error at the demonstrated approach even when EE +z != port +z.
        orientation = self.axes.T @ pose[:3, :3] @ self.approach.T @ self.axes
        return np.r_[position, Rotation.from_matrix(orientation).as_rotvec()].astype(np.float32)

    def save(self, path):
        with Path(path).open("xb") as out:
            np.savez(
                out,
                origin=self.origin,
                axes=self.axes,
                approach=self.approach,
                depth=self.depth,
                calibration_id=self.id,
            )

    @classmethod
    def load(cls, path):
        with np.load(path, allow_pickle=False) as data:
            port = cls(data["origin"], data["axes"], data["approach"], float(data["depth"]))
            if port.id != str(data["calibration_id"]):
                raise ValueError("Calibration, damping or URDF changed")
            return port


class ModelM:
    def __init__(self):
        import rby1_sdk as sdk

        self.model = sdk.Model_M()
        self.left = self.model.left_arm_idx
        self.right = self.model.right_arm_idx
        self.arms = np.r_[self.right, self.left]
        if not np.array_equal(self.arms, np.arange(10, 24)):
            raise ValueError("Unsupported SDK joint order")
        self.dyn = sdk.dynamics.Robot_26(sdk.dynamics.load_robot_from_urdf(str(URDF), "base"))
        self.state = self.dyn.make_state(["base", "ee_left", "ee_right"], self.model.robot_joint_names)

    def target(self, measured, action):
        q = finite(measured, (26,)).copy()
        q[self.arms] = finite(action, (16,))[:14]
        return q

    def fk(self, q, *, right=False):
        self.state.set_q(finite(q, (26,)))
        self.dyn.compute_forward_kinematics(self.state)
        return self.dyn.compute_transformation(self.state, 0, 2 if right else 1).copy()

    def jacobian(self, q):
        pose = self.fk(q)
        J = self.dyn.compute_body_jacobian(self.state, 0, 1)[3:, self.left]
        return pose, J

    def features(self, measured, base, port, rotation_axes=()):
        """Pose error, DLS inverse and port->EE rotation at the frozen base target.

        Without rotation axes the inverse is 7x3 and maps EE-frame translation.
        With k port axes (optional wrist correction, off by default) it is
        7x(3+k): columns 0:3 still take R @ dx, columns 3: take port-axis angles
        directly. One damped solve covers both, so a rotation does not drag the
        EE and a translation keeps the selected angles.
        """
        error = port.error(self.fk(measured))
        if not rotation_axes:
            pose, J = self.jacobian(self.target(measured, base))
            inverse = np.linalg.solve(J @ J.T + DAMPING**2 * np.eye(3), J).T
            R = pose[:3, :3].T @ port.axes
            return error, inverse.astype(np.float32), R.astype(np.float32)
        pose = self.fk(self.target(measured, base))
        J = self.dyn.compute_body_jacobian(self.state, 0, 1)[:, self.left]
        R = pose[:3, :3].T @ port.axes
        stacked = np.vstack((R.T @ J[3:], (R.T @ J[:3])[list(rotation_axes)]))
        solved = np.linalg.solve(stacked @ stacked.T + DAMPING**2 * np.eye(len(stacked)), stacked).T
        inverse = np.hstack((solved[:, :3] @ R.T, solved[:, 3:]))
        return error, inverse.astype(np.float32), R.astype(np.float32)


def calibrate(model, approach_q, inserted_q):
    """Fit port +z from at least five paired mouth -> seated observations."""
    if len(approach_q) < 5 or len(approach_q) != len(inserted_q):
        raise ValueError("Need >=5 pairs of measured q26 poses")
    before = np.stack([model.fk(q) for q in approach_q])
    after = np.stack([model.fk(q) for q in inserted_q])
    if any(p[:, :3, 3].std(axis=0).max() > 0.002 for p in (before, after)):
        raise ValueError("Calibration positions vary by >2 mm on an axis")
    diff = after[:, :3, 3] - before[:, :3, 3]
    axis = diff.mean(axis=0)
    depth = np.linalg.norm(axis)
    if depth < 1e-6 or np.any(diff @ axis <= 0):
        raise ValueError("Degenerate or inconsistent insertion direction")
    z = axis / depth
    ref = Rotation.from_matrix(before[:, :3, :3]).mean().as_matrix()
    x = ref[:, 0] - z * (z @ ref[:, 0])
    if np.linalg.norm(x) < 1e-3:
        x = np.cross(ref[:, 1], z)
    x /= np.linalg.norm(x)
    return Port(before[:, :3, 3].mean(axis=0), np.column_stack((x, np.cross(z, x), z)), ref, depth)
