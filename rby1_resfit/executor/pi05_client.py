"""Frozen OpenPI inference for the connector checkpoint, without a robot connection."""

import io
import time
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Network

import numpy as np
from PIL import Image

CAMERAS = ("front", "left", "right")
JOINTS = tuple(f"{side}_arm_{i}" for side in ("right", "left") for i in range(7)) + (
    "right_gripper_0",
    "left_gripper_0",
)
PREFIX = 20


def rgb(image):
    pixels = np.asarray(image)
    if pixels.ndim != 3 or min(pixels.shape) < 1:
        raise ValueError("Expected RGB image")
    if pixels.shape[0] == 3 and pixels.shape[-1] != 3:
        pixels = pixels.transpose(1, 2, 0)
    if pixels.shape[-1] != 3:
        raise ValueError("Expected three RGB channels")
    if pixels.dtype.kind == "f" and pixels.min() >= 0 and pixels.max() <= 1:
        pixels = np.rint(255 * pixels).astype(np.uint8)
    if pixels.dtype != np.uint8:
        raise ValueError("Expected uint8 or normalized RGB")
    return np.ascontiguousarray(pixels)


def wrist(images):
    frame = Image.fromarray(rgb(images["left"])).resize((84, 84), Image.Resampling.BILINEAR)
    return np.asarray(frame).transpose(2, 0, 1).copy()


def _encode(array):
    if not isinstance(array, np.ndarray):
        raise TypeError("Expected numpy array")
    buf = io.BytesIO()
    np.save(buf, array, allow_pickle=False)
    return {"__ndarray_class__": True, "as_npy": buf.getvalue()}


def _decode(obj):
    if obj.get("__ndarray_class__") is True:
        return np.lib.format.read_array(io.BytesIO(obj["as_npy"]), allow_pickle=False)
    return obj


@dataclass(frozen=True)
class Pi05:
    host: str = "127.0.0.1"
    port: int = 5555
    timeout_ms: int = 30000
    checkpoint_id: str = ""

    def __post_init__(self):
        address = IPv4Address(self.host)
        if not any(
            address in IPv4Network(net)
            for net in ("127.0.0.0/8", "192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")
        ):
            raise ValueError("Use a loopback or private IPv4 address on the trusted robot network")
        if (
            type(self.port) is not int
            or not 1 <= self.port <= 65535
            or type(self.timeout_ms) is not int
            or self.timeout_ms <= 0
        ):
            raise ValueError("Invalid port or timeout")

    def _request(self, request):
        import msgpack
        import zmq

        with zmq.Context.instance().socket(zmq.REQ) as socket:
            socket.linger = 0
            socket.sndtimeo = socket.rcvtimeo = self.timeout_ms
            socket.maxmsgsize = 4 * 1024 * 1024
            socket.connect(f"tcp://{self.host}:{self.port}")
            try:
                socket.send(msgpack.packb(request, default=_encode, use_bin_type=True))
                reply = socket.recv()
            except zmq.Again as exc:
                raise TimeoutError("π0.5 request timed out") from exc
        return msgpack.unpackb(reply, object_hook=_decode, raw=False)

    def ping(self):
        if self._request({"endpoint": "ping"}) is not True:
            raise ConnectionError("Invalid π0.5 ping response")
        if self.checkpoint_id and self._request({"endpoint": "checkpoint"}) != {
            "checkpoint_id": self.checkpoint_id
        }:
            raise ConnectionError("Wrong or unidentified π0.5 checkpoint")

    def __call__(self, state, images, prompt):
        obs = {"observation/state": state, "prompt": prompt}
        for name in CAMERAS:
            obs[f"observation/{name}_image"] = rgb(images[name])
        data = {"observation": obs}
        if self.checkpoint_id:
            data["checkpoint_id"] = self.checkpoint_id
        reply = self._request({"endpoint": "get_action", "data": data})
        if not isinstance(reply, dict) or "actions" not in reply or "error" in reply:
            raise RuntimeError("Invalid π0.5 get_action response")
        if self.checkpoint_id and reply.get("checkpoint_id") != self.checkpoint_id:
            raise RuntimeError("Frozen policy changed or missing checkpoint ID")
        return reply["actions"]


class ChunkPolicy:
    """Consume 0..19 of each 40-step prediction. Reset on entering alignment."""

    def __init__(self, infer, prompt):
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Need a nonempty task prompt")
        self.infer, self.prompt = infer, prompt
        self.reset()

    def reset(self):
        self.actions = None
        self.index = 0
        self.latency = 0.0

    def action(self, state, images):
        state = np.asarray(state, dtype=np.float32)
        if state.shape != (16,) or not np.isfinite(state).all():
            raise ValueError("Expected a finite 16D state")
        self.latency = 0.0
        if self.index % PREFIX == 0:
            self.actions = None
            start = time.monotonic()
            chunk = np.asarray(self.infer(state.copy(), images, self.prompt), dtype=np.float32)
            self.latency = time.monotonic() - start
            if chunk.shape != (40, 16) or not np.isfinite(chunk).all():
                raise ValueError("Connector π0.5 must return finite [40,16] absolute actions")
            # The flow output can overshoot the gripper range slightly; the plugin clips it the same way
            # before sending (lerobot_robot_rby1/gripper.py:181), so a_base matches the command (ADR-046).
            chunk[:, 14:] = np.clip(chunk[:, 14:], 0.0, 1.0)
            self.actions = chunk[:PREFIX].copy()
        a = self.actions[self.index % PREFIX].copy()
        self.index += 1
        return a
