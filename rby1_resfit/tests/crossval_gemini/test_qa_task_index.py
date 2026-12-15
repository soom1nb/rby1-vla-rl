"""D-05/H-01: an episode recorded under the second prompt of a dataset has task_index 1."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from rby1_resfit.data.qa_episodes import read_frames


class QATaskIndex(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "meta").mkdir()
        pd.DataFrame({"task_index": [0, 1]}, index=pd.Index(["old prompt", "final prompt"], name="task")).to_parquet(
            self.root / "meta/tasks.parquet"
        )

    def write(self, task_index):
        n = 3
        folder = self.root / "data/chunk-000"
        folder.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(
            {
                "episode_index": [0] * n,
                "frame_index": np.arange(n),
                "index": np.arange(n),
                "timestamp": np.arange(n) / 30,
                "task_index": task_index,
                "observation.state": [np.zeros(16)] * n,
                "action": [np.zeros(16)] * n,
            }
        ).to_parquet(folder / "file-000.parquet")
        return {"data/chunk_index": 0, "data/file_index": 0, "episode_index": 0, "length": n,
                "dataset_from_index": 0, "tasks": ["final prompt"]}

    def test_the_episode_task_index_is_accepted(self):
        self.assertEqual(len(read_frames(self.root, self.write([1, 1, 1]))), 3)

    def test_a_different_or_changing_task_index_is_refused(self):
        for task_index in ([0, 0, 0], [1, 1, 0]):
            with self.subTest(task_index=task_index), self.assertRaises(ValueError):
                read_frames(self.root, self.write(task_index))


if __name__ == "__main__":
    unittest.main()
