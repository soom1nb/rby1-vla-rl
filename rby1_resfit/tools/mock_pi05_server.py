"""Mock π0.5 server: the official openpi ZMQ server class with a fake policy instead of weights.

Run it with the openpi environment so the socket, message format and input transform are the
official ones (rby1-openpi/src/openpi/serving/zmq_policy_server.py, policies/rby1_policy.py):

  [개발PC] cd ~/rby1-vla-rl
  rby1-openpi/.venv/bin/python rby1_resfit/tools/mock_pi05_server.py --port 5555 --checkpoint-id mock-only

Replies match the real policy: {"actions": float32 [40, 16] absolute targets, "policy_timing": {"infer_ms"}}
plus "checkpoint_id" when the request names one.
"""

import argparse
import time

import numpy as np

HORIZON = 40  # pi05_rby1_connector action_horizon (rby1-openpi/src/openpi/training/config.py:659)


def fake_chunk(state: np.ndarray) -> np.ndarray:
    """Deterministic absolute targets near the request state. Grippers stay at the state value."""
    k = np.arange(1, HORIZON + 1, dtype=np.float32)[:, None]
    actions = np.tile(np.asarray(state, dtype=np.float32), (HORIZON, 1))
    actions[:, :14] += np.float32(0.002) * np.sin(np.float32(0.1) * k + np.arange(14, dtype=np.float32))
    return actions.astype(np.float32)


class FakePolicy:
    """Checks the observation with the official RBY1Inputs, then returns fake_chunk(state)."""

    def infer(self, obs: dict) -> dict:
        from openpi.policies.rby1_policy import ACTION_DIM, RBY1Inputs

        start = time.monotonic()
        inputs = RBY1Inputs()(obs)
        state = np.asarray(inputs["state"])
        if state.shape != (ACTION_DIM,) or not np.isfinite(state).all():
            raise ValueError("observation/state must be 16 finite values")
        for name, image in inputs["image"].items():
            if image.dtype != np.uint8 or image.ndim != 3 or image.shape[-1] != 3:
                raise ValueError(f"{name} must be an HxWx3 uint8 image")
        if not isinstance(obs.get("prompt"), str) or not obs["prompt"].strip():
            raise ValueError("prompt is required")
        return {"actions": fake_chunk(state), "policy_timing": {"infer_ms": (time.monotonic() - start) * 1000}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5555)
    parser.add_argument("--timeout-ms", type=int, default=30000)
    parser.add_argument("--checkpoint-id", default="mock-only")
    args = parser.parse_args()
    from openpi.serving.zmq_policy_server import Pi05ZMQPolicyServer

    Pi05ZMQPolicyServer(FakePolicy(), args.host, args.port, args.timeout_ms, args.checkpoint_id).run()


if __name__ == "__main__":
    main()
