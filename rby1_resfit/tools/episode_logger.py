"""Frame-aligned video evidence. Never wait for the encoder inside the control loop."""

import json
from contextlib import ExitStack
from queue import Full, Queue
from threading import Thread

import av
import numpy as np

from ..executor.pi05_client import rgb
from ..safety.checks import SystemFault


class EpisodeVideo:
    names = ("front", "left")

    def __init__(self, folder):
        self.folder = folder
        self.jobs = Queue(maxsize=32)
        self.worker = Thread(target=self._encode, name="attempt-video", daemon=True)
        self.error = None
        self.index = []

    def __enter__(self):
        if any((self.folder / (name + ".mp4")).exists() for name in self.names):
            raise FileExistsError(self.folder)
        self.worker.start()
        return self

    def __call__(self, obs, steps):
        if self.error:
            raise SystemFault("Video encoder failed") from self.error
        images = {name: rgb(obs.images[name]).copy() for name in self.names}
        try:
            self.jobs.put_nowait(images)
        except Full as exc:
            raise SystemFault("Video writer cannot keep up") from exc
        self.index.append(
            {"frame": len(self.index), "after_commands": steps, "time": obs.timestamp}
        )

    def _encode(self):
        try:
            with ExitStack() as stack:
                writers = {}
                while (images := self.jobs.get()) is not None:
                    for name, pixels in images.items():
                        if name not in writers:
                            container = stack.enter_context(
                                av.open(str(self.folder / (name + ".mp4")), "w")
                            )
                            stream = container.add_stream("libx264", rate=30)
                            stream.height, stream.width = pixels.shape[:2]
                            stream.pix_fmt = "yuv420p"
                            stream.thread_count = 1
                            stream.options = {
                                "preset": "ultrafast",
                                "tune": "zerolatency",
                            }
                            writers[name] = container, stream
                        container, stream = writers[name]
                        if pixels.shape != (stream.height, stream.width, 3):
                            raise ValueError("Camera shape changed")
                        for packet in stream.encode(
                            av.VideoFrame.from_ndarray(
                                np.ascontiguousarray(pixels), format="rgb24"
                            )
                        ):
                            container.mux(packet)
                for container, stream in writers.values():
                    for packet in stream.encode():
                        container.mux(packet)
        except Exception as exc:  # noqa: BLE001 - propagate worker errors to caller
            self.error = exc

    def __exit__(self, kind, error, tb):
        # collect() has stopped the environment before we drain or flush.
        while self.worker.is_alive():
            try:
                self.jobs.put(None, timeout=0.1)
                break
            except Full:
                continue
        self.worker.join()
        (self.folder / "frames.json").write_text(
            json.dumps(self.index, allow_nan=False)
        )
        if self.error and kind is None:
            raise SystemFault("Failed to finalize videos") from self.error

    def evidence(self, root):
        if self.worker.is_alive() or self.error or not self.index:
            raise SystemFault("Missing video evidence")
        return {
            name + "_video": str((self.folder / (name + ".mp4")).relative_to(root))
            for name in self.names
        }
