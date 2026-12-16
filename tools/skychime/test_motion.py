"""Checks for the CPU/GPU boundary, stale clips and dispatch profiling."""

import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

import gpu_profile
import motion
import numpy as np
import run


class Tracks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "motion.zip"
        self.job = (202, 3, 21, 40, 1920, "final")
        self.data = b"fake track"
        self.key = dict(job=self.job, titles=[], sha256=sha256(self.data).hexdigest())
        self.header = dict(version=motion.VERSION, sources=["ink hash"], keys={"202": self.key})

    def load(self):
        with ZipFile(self.file, "x") as z:
            z.writestr("manifest.json", json.dumps(self.header))
            z.writestr("202", self.data)
        with patch.object(motion, "dependencies", return_value=["ink hash"]):
            return motion.Clip(self.file, Path("."))

    def test_timing_and_art_have_to_match(self):
        self.header["sources"] = ["obsolete"]
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            self.load()

    def test_corruption_rejected(self):
        self.data += b"!"
        with self.assertRaisesRegex(ValueError, "Damaged"):
            self.load()

    def test_cached_mode_never_calls_cpu_rig_or_schedule(self):
        clip = self.load()
        lib = Mock()
        lib.importKey.return_value = 101
        f = SimpleNamespace(markers={}, motion=clip)
        key = run.cue(f, lib, self.job)
        self.assertEqual(key.handle, 101)
        lib.makeCue.assert_not_called()
        lib.importKey.assert_called_once_with(self.data, len(self.data), 3, 21)
        with self.assertRaisesRegex(ValueError, "timing"):
            run.cue(f, lib, (202, 3, 22, 40, 1920, "final"))

    def test_original_art_reused_before_gpu_morph(self):
        ink = np.zeros((941, 1672, 3), "u1")
        mask = np.zeros(ink.shape[:2], "u1")
        grid = np.zeros((80, 141, 3), "f")
        f = Mock()
        f.inputs.return_value = ink, ink, {"cast": mask}, {"set": [grid], "cast": [grid]}
        f.layers.return_value = ["set", "cast"]
        f.heads = {3}
        gpu = Mock()
        run.plate(f, gpu, 3, 0)
        f.face.act.assert_not_called()
        self.assertIs(gpu.layer.call_args.args[1], ink)
        self.assertEqual(gpu.layer.call_args.args[-1], 1)


class Timing(unittest.TestCase):
    def test_repeated_dispatches_are_accumulated(self):
        def read(handle, names, times):
            names[0] = names[1] = b"project"
            times[0], times[1], times[2] = 100000, 200000, 500000
            return 2

        g = Mock()
        g.lib.profileRead.side_effect = read
        values, span = gpu_profile.samples(g)
        self.assertAlmostEqual(values["project"], 0.3)
        self.assertEqual(span, 0.5)


if __name__ == "__main__":
    unittest.main()
