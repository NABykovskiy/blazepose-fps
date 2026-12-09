import copy
import csv
from fractions import Fraction
import json
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

import av
import mediapipe as mp
import numpy as np

import run_pilot


def load_config():
    return json.loads((Path(__file__).resolve().parents[1] / "configs/pilot.json").read_text(encoding="utf-8"))


class RunConditionTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config()
        self.clip = dict(id="customshort", filename="synthetic.mp4",
                         start_seconds=0.05, end_seconds=0.12)
        self.config["clips"] = [self.clip]
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.frames = self.make_frames(9)
        self.runners, self.containers = [], []
        self.open_video = self.enterContext(patch.object(av, "open", side_effect=self.open_fake))
        self.image = self.enterContext(patch.object(mp, "Image"))
        self.create = self.enterContext(patch.object(
            mp.tasks.vision.PoseLandmarker, "create_from_options", side_effect=self.create_fake))

    @staticmethod
    def make_frames(count):
        # A nonzero stream origin also exercises normalization of raw presentation times.
        return [SimpleNamespace(pts=60000 + i * 1001, time_base=Fraction(1, 60000),
                                to_ndarray=Mock(return_value=np.zeros((2, 2, 3), dtype=np.uint8)))
                for i in range(count)]

    def open_fake(self, path):
        self.assertEqual(path, str(self.root / "synthetic.mp4"))
        stream = SimpleNamespace(average_rate=Fraction(60000, 1001), start_time=60000,
                                 time_base=Fraction(1, 60000), width=2, height=2,
                                 frames=len(self.frames),
                                 codec_context=SimpleNamespace(thread_count=0, name="synthetic"))
        container = MagicMock()
        container.__enter__.return_value = container
        container.streams.video = [stream]
        container.decode.return_value = iter(self.frames)
        self.containers.append(container)
        return container

    def create_fake(self, options):
        self.assertEqual(options.running_mode, mp.tasks.vision.RunningMode.VIDEO)
        self.assertEqual(options.base_options.delegate, mp.tasks.BaseOptions.Delegate.CPU)
        self.assertEqual(options.base_options.model_asset_path, str(self.root / "fake.task"))
        runner = MagicMock()
        runner.__enter__.return_value = runner
        runner.detect_for_video.return_value = SimpleNamespace(pose_landmarks=[])
        self.runners.append(runner)
        return runner

    def run_case(self, factor=1, phase=0):
        self.output = self.root / f"condition_{len(self.runners)}"
        return run_pilot.run_condition(self.root / "synthetic.mp4", self.root / "fake.task",
                                       self.clip, self.config, factor, phase, self.output)

    def rows(self, name):
        with (self.output / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = {"frames": run_pilot.FRAME_FIELDS, "landmarks": run_pilot.LANDMARK_FIELDS,
                      "events": run_pilot.EVENT_FIELDS}
            self.assertEqual(reader.fieldnames, fields[name])
            return list(reader)

    def submitted_ms(self):
        return [call.args[1] for call in self.runners[-1].detect_for_video.call_args_list]

    def assert_closed(self):
        for resource in self.runners + self.containers:
            resource.__enter__.assert_called_once_with()
            resource.__exit__.assert_called_once()

    def test_exact_source_timeline_and_no_pose_rows(self):
        summary = self.run_case()
        rows = self.rows("frames")
        self.assertEqual([int(r["frame_index"]) for r in rows], list(range(8)))
        for index, row in enumerate(rows):
            self.assertEqual(int(row["pts"]), 60000 + index * 1001)
            self.assertEqual(row["time_base"], "1/60000")
            self.assertEqual(Fraction(row["time_fraction_seconds"]), Fraction(index * 1001, 60000))
            self.assertEqual(float(row["time_seconds"]), float(Fraction(index * 1001, 60000)))
            for field in ("pose_detected", "left_event_landmarks_valid", "right_event_landmarks_valid"):
                self.assertEqual(row[field], "0")
            self.frames[index].to_ndarray.assert_called_once_with(format="rgb24")
        expected_ms = [0, 17, 33, 50, 67, 83, 100, 117]
        self.assertEqual(self.submitted_ms(), expected_ms)
        self.assertEqual([int(r["model_timestamp_ms"]) for r in rows], expected_ms)
        self.assertEqual([int(r["in_analysis_window"]) for r in rows], [0, 0, 0, 1, 1, 1, 1, 1])
        self.assertEqual((summary["submitted_frames"], summary["analysis_frames"]), (8, 5))
        self.assertEqual(summary["input_fps_fraction"], "60000/1001")
        for field in ("analysis_pose_frames", "left_valid_frames", "right_valid_frames",
                      "left_events", "right_events"):
            self.assertEqual(summary[field], 0)
        self.assertEqual(self.rows("landmarks"), [])
        self.assertEqual(self.rows("events"), [])
        self.assertEqual(json.loads((self.output / "summary.json").read_text()), summary)
        metadata = json.loads((self.output / "source_metadata.json").read_text())
        self.assertEqual(metadata["average_rate"], "60000/1001")
        self.assertEqual(self.image.call_count, 8)
        self.frames[8].to_ndarray.assert_not_called()
        self.assert_closed()

    def test_short_warmup_and_nonzero_phase_keep_source_indices_and_time(self):
        self.clip["start_seconds"] = 0.1
        self.config["sampling"]["warmup_seconds"] = 0.05
        summary = self.run_case(factor=3, phase=1)
        rows = self.rows("frames")
        self.assertEqual([int(r["frame_index"]) for r in rows], [4, 7])
        self.assertEqual([int(r["in_analysis_window"]) for r in rows], [0, 1])
        self.assertEqual(self.submitted_ms(), [67, 117])  # Not rebased to the first retained frame.
        self.assertEqual((summary["submitted_frames"], summary["analysis_frames"]), (2, 1))
        self.assertEqual((summary["factor"], summary["phase"]), (3, 1))
        self.assertEqual(summary["input_fps_fraction"], "20000/1001")
        for index, frame in enumerate(self.frames):
            self.assertEqual(frame.to_ndarray.call_count, int(index in (4, 7)))

    def test_one_second_warmup_and_exact_half_open_boundaries(self):
        self.frames = self.make_frames(76)
        self.clip.update(start_seconds=1.2012, end_seconds=1.25125)  # Exactly frames 72 and 75.
        self.run_case()
        rows = self.rows("frames")
        self.assertEqual([int(r["frame_index"]) for r in rows], list(range(13, 75)))
        self.assertEqual([int(r["frame_index"]) for r in rows if r["in_analysis_window"] == "1"],
                         [72, 73, 74])
        self.assertEqual(self.submitted_ms()[0], 217)
        self.assertEqual(self.submitted_ms()[-1], 1235)
        self.frames[12].to_ndarray.assert_not_called()
        self.frames[75].to_ndarray.assert_not_called()

    def test_each_condition_owns_a_fresh_closed_runner(self):
        self.run_case(factor=2, phase=0)
        self.assert_closed()
        self.run_case(factor=2, phase=1)
        self.assertEqual(self.create.call_count, 2)
        self.assertEqual(self.open_video.call_count, 2)
        self.assertIsNot(self.runners[0], self.runners[1])
        self.assertEqual(self.runners[0].detect_for_video.call_args_list[0].args[1], 0)
        self.assertEqual(self.runners[1].detect_for_video.call_args_list[0].args[1], 17)
        self.assert_closed()

    def assert_run_fails(self, message):
        with self.assertRaisesRegex(ValueError, message):
            self.run_case()
        self.assert_closed()
        self.assertFalse((self.output / "summary.json").exists())

    def test_mismatched_pts_fails_without_success_summary(self):
        self.frames[4].pts += 1
        self.assert_run_fails("constant-rate timeline")

    def test_truncation_fails_even_with_analysis_frames(self):
        self.frames = self.frames[:8]  # Last frame is inside the window; no end coverage.
        self.assert_run_fails("does not cover")
        self.assertEqual(len(self.rows("frames")), 8)

    def test_missing_pts_fails(self):
        self.frames[2].pts = None
        self.assert_run_fails("no presentation timestamp")


class ValidateConfigTests(unittest.TestCase):
    def test_pilot_and_integer_nonzero_phases_are_valid(self):
        config = load_config()
        self.assertIsNone(run_pilot.validate_config(config))
        config["sampling"].update(factors=[2, 3], phases=[0, 1, 2], warmup_seconds=0)
        self.assertIsNone(run_pilot.validate_config(config))

    def test_invalid_configuration_is_rejected(self):
        base = load_config()
        cases = [
            (("source_rate",), "0"), (("source_rate",), "-60000/1001"),
            (("sampling", "warmup_seconds"), -0.01),
            (("sampling", "factors"), []), (("sampling", "phases"), []),
            (("sampling", "factors"), [1, 1]), (("sampling", "phases"), [0, 0]),
            (("sampling", "factors"), [0]), (("sampling", "factors"), [1.0]),
            (("sampling", "factors"), [True]), (("sampling", "phases"), [-1]),
            (("sampling", "phases"), [0.0]), (("sampling", "phases"), [False]),
            (("sampling", "phases"), [12]),
            (("clips", 0, "start_seconds"), -1), (("clips", 0, "end_seconds"), 12),
            (("clips", 0, "filename"), "../video.mp4"), (("clips", 0, "id"), "bad/id"),
            (("clips", 0, "id"), ""), (("clips",), [base["clips"][0]] * 2),
            (("model", "variant"), "lite"), (("model", "running_mode"), "IMAGE"),
            (("model", "delegate"), "GPU"), (("model", "num_poses"), 2),
            (("event_detector", "interpolation"), True),
            (("event_detector", "external_smoothing"), True),
            (("event_detector", "minimum_interval_seconds"), -1),
            (("event_detector", "rearm_margin_torso_fraction"), 0),
            (("event_detector", "min_visibility"), -0.1),
            (("event_detector", "min_presence"), 1.1),
        ]
        for path, value in cases:
            with self.subTest(path=path, value=value):
                config = copy.deepcopy(base)
                target = config
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                with self.assertRaises(ValueError):
                    run_pilot.validate_config(config)


class RunnerLayoutTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for folder in ("scripts", "tests", "configs", "annotations", "models", "videos"):
            (self.root / folder).mkdir()
        config = load_config()
        config["sampling"].update(factors=[1], phases=[0])
        config["clips"] = [config["clips"][0]]
        model = self.root / "models/pose_landmarker_full.task"
        model.write_bytes(b"synthetic model")
        assets = {"model": {"size_bytes": model.stat().st_size,
                            "sha256": run_pilot.sha256_file(model)},
                  "implementation": {}, "dataset": {"terms": "synthetic"}}
        (self.root / "configs/pilot.json").write_text(json.dumps(config), encoding="utf-8")
        (self.root / "configs/assets.json").write_text(json.dumps(assets), encoding="utf-8")
        (self.root / "videos" / config["clips"][0]["filename"]).write_bytes(b"synthetic video")
        self.expected = {"pilot.json": "configs/pilot.json", "assets.json": "configs/assets.json"}
        for relative in ("scripts/run_pilot.py", "scripts/events.py", "tests/test_runner.py",
                         "tests/__init__.py", "requirements.txt", "requirements-lock.txt",
                         "annotations/reference_candidates.csv"):
            (self.root / relative).write_text(relative + "\n", encoding="utf-8")
            self.expected[Path(relative).name] = relative
        for relative in ("configs/private.local.json", "scripts/debug.local.py", "unrelated.json", ".env"):
            (self.root / relative).write_text("do not snapshot\n", encoding="utf-8")
        self.enterContext(patch.object(run_pilot, "ROOT", self.root))
        self.enterContext(patch.object(run_pilot.sys, "argv", ["run_pilot.py", "--video-dir", str(self.root / "videos")]))
        self.enterContext(patch.object(run_pilot.importlib.metadata, "distributions", return_value=[]))
        self.runner = self.enterContext(patch.object(run_pilot, "run_condition", return_value={"status": "complete"}))
        self.enterContext(patch("sys.stdout", new_callable=StringIO))

    def test_defaults_and_flat_snapshot_preserve_project_locations(self):
        run_pilot.main()
        output, = (self.root / "results").iterdir()
        manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["status"], "complete")
        self.assertEqual(manifest["source_locations"], self.expected)
        self.assertEqual(set(manifest["source_sha256"]), set(self.expected))
        self.assertEqual({p.name for p in (output / "source").iterdir()}, set(self.expected))
        for name, relative in self.expected.items():
            self.assertEqual((output / "source" / name).read_bytes(), (self.root / relative).read_bytes())
            self.assertEqual(manifest["source_sha256"][name], run_pilot.sha256_file(self.root / relative))
        self.runner.assert_called_once()
        self.assertEqual(self.runner.call_args.args[1], self.root / "models/pose_landmarker_full.task")

    def test_duplicate_snapshot_basenames_are_rejected_before_copying(self):
        (self.root / "tests/events.py").write_text("collision\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate source basenames"):
            run_pilot.main()
        self.runner.assert_not_called()
        output, = (self.root / "results").iterdir()
        self.assertEqual(list((output / "source").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
