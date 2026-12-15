"""Read-only SDK connection: no power, servo, enable, command stream or tool flange calls.

SDK `Robot.disconnect` only clears the client's connection flag (rby1-sdk/src/robot.cpp:748-754).
Tool flange power is cut only by the plugin's `Rby1.disconnect`
(rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/rby1.py:409-413), which nothing here calls.
"""

from contextlib import contextmanager


@contextmanager
def connect_reader(address):
    import rby1_sdk as sdk
    from lerobot_robot_rby1.model_probe import detect_model_and_version

    if detect_model_and_version(address, 3.0) != ("m", "1.2"):
        raise RuntimeError("Require Model M 1.2")
    robot = sdk.create_robot(address, "m")
    try:
        if not robot.connect(max_retries=1, timeout_ms=1000):
            raise ConnectionError("Robot unavailable")
        yield robot
    finally:
        robot.disconnect()
