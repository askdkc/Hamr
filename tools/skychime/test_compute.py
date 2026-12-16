"""No Metal or production assets needed for the timing-boundary tests."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import compute
import metal
import numpy as np
import run

exr = Mock(side_effect=AssertionError("EXR reader not replaced"))


class ResidentInputs(unittest.TestCase):
    def test_plate_and_exr_are_decoded_before_timing(self):
        image = np.full((2, 3, 3), 18, np.uint8)
        decoded = object()

        def plate(i, j):
            return np.full((2, 3, 3), 18, np.uint8), {}

        def passes(i, j, w, h):
            return exr.File("would_read_from_disk")

        source = Mock(plate=plate, passes=passes)
        source.exr.File.return_value = decoded
        job = (999, 14, 119, 160, 1920, "final")
        data = compute.inputs(source, job, {}, {})
        self.assertIs(data.decoded, decoded)
        source.exr.File.assert_called_once_with("../R06/gi/C14-120.exr")
        source.exr.File.side_effect = AssertionError("EXR reopened")
        source.plate = Mock(side_effect=AssertionError("PNG reopened"))
        self.assertIs(data.passes(14, 119, 1920, 1080), decoded)
        # fx() mutates the plate in place. Repeated timed runs must start clean.
        first = data.plate(14, 119)[0]
        first.fill(0)
        np.testing.assert_array_equal(data.plate(14, 119)[0], image)
        self.assertTrue((image == 18).all())

        gpu = SimpleNamespace(image=np.empty_like(image), process=Mock(), sdr=None, pq=None)
        data.markers = {}
        data.cue = object()
        with patch.object(run, "read_exr", side_effect=AssertionError("read inside timing")):
            run.compute(data, gpu, job)
        gpu.process.assert_called_once_with(14, 119, decoded, data.cue, 0)
        np.testing.assert_array_equal(gpu.image, image)

    def test_cut_14_hand_off(self):
        renderer = Mock()
        run.read_exr(renderer, 14, 120)
        renderer.exr.File.assert_called_once_with("illum/C14-001.exr")
        grid = np.zeros((80, 141, 3), "f")
        bg = np.zeros((941, 1672, 3), np.uint8)
        renderer.inputs.return_value = (bg, bg, {}, {"set": [grid]})
        renderer.layers.return_value = ["set"]
        renderer.heads = {}
        gpu = Mock()
        run.plate(renderer, gpu, 14, 120)
        gpu.layer.assert_called_once_with(grid, bg, None, 0)

    def test_wrong_plane_size_never_reaches_native_code(self):
        part = Mock()
        part.name.return_value = "bounce"
        part.channels = {"bounce": SimpleNamespace(pixels=np.ones((4, 4, 3), np.float16))}
        frame = Mock()
        with self.assertRaisesRegex(ValueError, "Unexpected EXR"):
            metal.Frame.process(frame, 1, 0, SimpleNamespace(parts=[None, None, part]), None, 1)
        frame.lib.process.assert_not_called()


class ExactCheck(unittest.TestCase):
    def test_every_output_is_required(self):
        expected = (np.zeros(3, "u1"), np.zeros(4, "<u2"), np.zeros(4, "f"))
        for idx, label in enumerate(("SDR", "PQ", "exposures")):
            actual = [a.copy() for a in expected]
            actual[idx][-1] = 1
            with self.assertRaisesRegex(ValueError, label):
                compute.check(actual, expected, (0, 1, 0), "metal")
        with self.assertRaises(ValueError):
            compute.check(expected[:2], expected, (0, 1, 0), "metal")

    def test_bad_frame_in_middle_stops_measurement(self):
        values = np.array([1], np.uint8)
        output = (values, values, values)
        jobs = [(i, 1, i, 3, 1920, "final") for i in range(3)]
        with (
            patch.object(compute.Path, "read_text", return_value="[]"),
            patch.object(compute, "inputs"),
            patch.object(compute, "saved", return_value=output),
            patch.object(metal, "Frame"),
            patch.object(
                run,
                "compute",
                side_effect=lambda f, g, j: (values + 1, values, values) if j[0] == 1 else output,
            ),
            self.assertRaisesRegex(ValueError, "SDR"),
        ):
            compute.measure(None, None, jobs, ["metal"], 1, 3, None, [])


if __name__ == "__main__":
    unittest.main()
