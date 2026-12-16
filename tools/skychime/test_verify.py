"""CPU-only checks for the saved-output comparison and the Metal buffer boundary."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import cv2 as cv
import metal
import numpy as np
import run


class Comparison(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ref, self.new = Path(tmp.name) / "ref", Path(tmp.name) / "new"
        dimensions = patch.multiple(run, W=8, H=4)
        dimensions.start()
        self.addCleanup(dimensions.stop)
        for folder, png in [(self.ref, run.COMPACT_PNG), (self.new, run.FAST_PNG)]:
            (folder / "SDR").mkdir(parents=True)
            (folder / "PQ").mkdir()
            (folder / "exposures.json").write_text(json.dumps([dict(start=12, peak=77)]))
            self.assertTrue(
                cv.imwrite(str(folder / "SDR/0012.png"), np.zeros((4, 8, 3), "u1"), png)
            )
            np.full(64, 512, "<u2").tofile(folder / "PQ/0012.422")

    def compare(self):
        return run.verify(self.ref, self.new, 1, [(12,)])

    def test_only_png_compression_changes(self):
        self.assertEqual(self.compare(), {})

    def test_one_code_in_last_chroma_sample(self):
        pq = self.new / "PQ/0012.422"
        data = np.fromfile(pq, "<u2")
        data[-1] += 1
        data.tofile(pq)
        self.assertEqual(self.compare(), {"PQ/0012.422": [1, 1]})

    def test_one_sdr_channel_and_report(self):
        path = self.new / "SDR/0012.png"
        image = cv.imread(str(path))
        image[-1, -1, 1] = 1
        self.assertTrue(cv.imwrite(str(path), image))
        (self.new / "exposures.json").write_text('[{"start":12,"peak":78}]')
        self.assertEqual(self.compare(), {"SDR/0012.png": [1, 1], "12": {"start": 12, "peak": 78}})

    def test_missing_job_and_truncated_file(self):
        with self.assertRaises(ValueError):
            run.verify(self.ref, self.new, 1, [(12,), (14,)])
        (self.new / "PQ/0012.422").write_bytes(b"")
        with self.assertRaises(ValueError):
            self.compare()


class Grid(unittest.TestCase):
    def test_narrow_c17_background_is_not_a_masked_cel(self):
        frame = Mock()
        points = np.zeros((80, 141, 3), "f")
        narrow = np.empty((941, 1671, 3), "u1")
        metal.Frame.layer(frame, points, narrow, None, 0)
        self.assertEqual(frame.lib.stageLayer.call_args.args[-1], 1671)
        with self.assertRaises(ValueError):
            metal.Frame.layer(frame, points, narrow, np.zeros((941, 1672), "u1"), 1)
        with self.assertRaises(ValueError):
            metal.Frame.layer(frame, points[:, ::-1], narrow, None, 0)
        frame.lib.stageLayer.assert_called_once()


if __name__ == "__main__":
    unittest.main()
