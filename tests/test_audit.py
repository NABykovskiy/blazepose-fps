import csv
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import audit_results
from events import CrossingDetector, timestamp_ms
from run_pilot import EVENT_FIELDS, FRAME_FIELDS, LANDMARK_FIELDS


CONFIG = {
    "min_visibility": 0.5,
    "min_presence": 0.5,
    "rearm_margin_torso_fraction": 0.05,
    "minimum_interval_seconds": 0.2,
    "time_assignment": "first_retained_frame_at_or_above_shoulder",
}


def pose(left_y=0.6, right_y=0.6):
    points = [dict(x=0.5, y=0.5, z=0.0, visibility=1.0, presence=1.0)
              for _ in range(33)]
    points[11]["y"] = points[12]["y"] = 0.4
    points[23]["y"] = points[24]["y"] = 0.7
    points[15]["y"], points[16]["y"] = left_y, right_y
    return points


def write_csv(path, fields, records):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)


class AuditTests(unittest.TestCase):
    def make_run(self, poses, *, start=0, end=None, warmup=0, rate="10", factor=1,
                 phase=0, minimum_interval=0.2, width=640, height=480):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.condition = f"synthetic_k{factor:02d}_p{phase:02d}"
        self.folder = self.root / self.condition
        self.folder.mkdir()
        source = self.root / "source"
        source.mkdir()
        detector_source = Path(audit_results.__file__).with_name("events.py").read_bytes()
        (source / "events.py").write_bytes(detector_source)
        source_hash = hashlib.sha256(detector_source).hexdigest()
        rate = Fraction(rate)
        end = float(Fraction(len(poses)) / rate) if end is None else end
        clip = dict(id="synthetic", start_seconds=start, end_seconds=end)
        config = dict(source_rate=str(rate), clips=[clip],
                      sampling=dict(warmup_seconds=warmup, factors=[factor], phases=[phase]),
                      event_detector={**CONFIG, "minimum_interval_seconds": minimum_interval})
        self.metadata = dict(width=width, height=height)
        detector = CrossingDetector(config["event_detector"], width / height)
        self.frames, self.landmarks, self.events = [], [], []
        start, end = Fraction(str(start)), Fraction(str(end))
        warmup_start = max(Fraction(0), start - Fraction(str(warmup)))
        for index, points in enumerate(poses):
            seconds = Fraction(index) / rate
            if not warmup_start <= seconds < end or index % factor != phase:
                continue
            emitted, valid = detector.update(index, float(seconds), points)
            analyzed = seconds >= start
            self.frames.append(dict(
                frame_index=index, pts=index, time_base=str(1 / rate),
                time_fraction_seconds=str(seconds), time_seconds=float(seconds),
                model_timestamp_ms=timestamp_ms(seconds), in_analysis_window=int(analyzed),
                pose_detected=int(points is not None),
                left_event_landmarks_valid=int(valid["left"]),
                right_event_landmarks_valid=int(valid["right"]), inference_ms=1.0))
            if points is not None:
                self.landmarks.extend(dict(frame_index=index, time_seconds=float(seconds),
                                           landmark_index=i, **point,
                                           world_x=0.0, world_y=0.0, world_z=0.0)
                                      for i, point in enumerate(points))
            if analyzed:
                self.events.extend(event for event in emitted
                                   if event["crossing_interval_start_seconds"] >= float(start))
        self.summary = dict(clip_id="synthetic", factor=factor, phase=phase)
        self.manifest = dict(run_id="synthetic_run", status="complete", effective_config=config,
                             source_sha256={"events.py": source_hash},
                             completed_conditions=[self.summary])
        # Use the actual CSV round trip, just like an audit of a saved run.
        self.save()
        self.frames = audit_results.rows(self.folder / "frames.csv")
        self.landmarks = audit_results.rows(self.folder / "landmarks.csv")
        self.events = audit_results.rows(self.folder / "events.csv")

    def save(self):
        # Consistent counts force tampering detection to rely on the grid or replay.
        analyzed = [f for f in self.frames if str(f["in_analysis_window"]) == "1"]
        self.summary.update(submitted_frames=len(self.frames), analysis_frames=len(analyzed),
                            analysis_pose_frames=sum(int(f["pose_detected"]) for f in analyzed))
        for side in ("left", "right"):
            self.summary[f"{side}_valid_frames"] = sum(
                int(f[f"{side}_event_landmarks_valid"]) for f in analyzed)
            self.summary[f"{side}_events"] = sum(e["side"] == side for e in self.events)
        write_csv(self.folder / "frames.csv", FRAME_FIELDS, self.frames)
        write_csv(self.folder / "landmarks.csv", LANDMARK_FIELDS, self.landmarks)
        write_csv(self.folder / "events.csv", EVENT_FIELDS, self.events)
        write_csv(self.root / "summary.csv", list(self.summary), [self.summary])
        (self.folder / "summary.json").write_text(json.dumps(self.summary), encoding="utf-8")
        (self.folder / "source_metadata.json").write_text(json.dumps(self.metadata), encoding="utf-8")
        (self.root / "manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")

    def assert_passes(self):
        report = audit_results.audit_run(self.root)
        self.assertEqual(report["run_id"], "synthetic_run")
        self.assertEqual(report["status"], "passed")
        self.assertFalse(report["accuracy_evaluated"])
        self.assertTrue(report["detector_replayed"])
        self.assertEqual(report["checks"], [dict(condition=self.condition, frames=len(self.frames),
                                                landmark_rows=len(self.landmarks),
                                                events=len(self.events), status="passed")])

    def assert_rejected(self, message):
        with self.assertRaisesRegex(ValueError, message):
            audit_results.audit_run(self.root)

    def test_complete_events_and_backward_compatible_report(self):
        self.make_run([pose(), pose(0.3, 0.3), pose(0.3, 0.3)])
        self.assertEqual([e["side"] for e in self.events], ["left", "right"])
        self.assert_passes()

    def test_omitted_predictions_with_adjusted_counts(self):
        for omitted in (1, 2):
            with self.subTest(omitted=omitted):
                self.make_run([pose(), pose(0.3, 0.3)])
                del self.events[:omitted]
                self.save()
                self.assert_rejected("Detector event replay mismatch")

    def test_every_event_field_is_checked(self):
        self.make_run([pose(), pose(0.3)])
        original = self.events[0].copy()
        for field in EVENT_FIELDS:
            with self.subTest(field=field):
                self.events[0] = {**original, field: original[field] + "_changed"}
                self.save()
                self.assert_rejected("Detector event replay mismatch")

    def test_event_order_and_duplicates_are_checked(self):
        for duplicate in (False, True):
            with self.subTest(duplicate=duplicate):
                self.make_run([pose(), pose(0.3, 0.3)])
                if duplicate:
                    self.events.append(self.events[0].copy())
                else:
                    self.events.reverse()
                self.save()
                self.assert_rejected("Detector event replay mismatch")

    def test_warmup_and_boundary_emissions_suppress_later_crossings(self):
        for start in (0.1, 0.2):
            with self.subTest(start=start):
                self.make_run([pose(), pose(0.3), pose(), pose(0.3), pose(), pose(0.3)],
                              start=start, warmup=0.2, minimum_interval=0.25)
                # The unexported .1 event suppresses .3; only .5 is exported.
                self.assertEqual([e["frame_index"] for e in self.events], ["5"])
                self.assert_passes()

    def test_warmup_arming_is_preserved_into_analysis(self):
        self.make_run([pose(), pose(0.401), pose(0.3)], start=0.1, warmup=0.1)
        self.assertEqual([e["frame_index"] for e in self.events], ["2"])
        self.assertEqual(self.events[0]["previous_frame_index"], "1")
        self.assert_passes()

    def test_missing_pose_and_low_confidence_reset_detector(self):
        for confidence in (None, "visibility", "presence"):
            with self.subTest(confidence=confidence):
                hidden = None if confidence is None else pose()
                if hidden is not None:
                    hidden[15][confidence] = 0.1
                self.make_run([pose(), hidden, pose(0.3), pose(), pose(0.3)])
                self.assertEqual(self.frames[1]["left_event_landmarks_valid"], "0")
                self.assertEqual([e["frame_index"] for e in self.events], ["4"])
                self.assert_passes()

    def test_hysteresis_uses_source_aspect_ratio(self):
        poses = [pose(0.43), pose(0.3)]
        for points in poses:
            points[23]["x"] = points[24]["x"] = 0.8
        self.make_run(poses, width=800, height=200)
        self.assertEqual(self.events, [])  # Not far enough below to arm at aspect 4.
        self.assert_passes()
        self.metadata["width"] = 200  # Aspect 1 would arm and emit a crossing.
        self.save()
        self.assert_rejected("Detector event replay mismatch")

    def test_unarmed_sign_change_is_not_an_event(self):
        self.make_run([pose(0.401), pose(0.3)])
        self.assertEqual(self.events, [])
        self.assert_passes()
        self.events.append(dict(side="left", frame_index=1, time_seconds=0.1,
                                previous_frame_index=0, crossing_interval_start_seconds=0.0,
                                crossing_interval_end_seconds=0.1,
                                time_assignment=CONFIG["time_assignment"],
                                reference_status="automatic_candidate_not_ground_truth"))
        self.save()
        self.assert_rejected("Detector event replay mismatch")

    def test_fractional_rate_nonzero_phase_and_clamped_warmup(self):
        poses = [pose() for _ in range(9)]
        poses[7] = pose(0.3)
        self.make_run(poses, rate="60000/1001", factor=3, phase=1,
                      start=0.05, end=0.15, warmup=0.2)
        self.assertEqual([f["frame_index"] for f in self.frames], ["1", "4", "7"])
        self.assertEqual([e["frame_index"] for e in self.events], ["7"])
        self.assertEqual(self.events[0]["time_seconds"], str(float(Fraction(7 * 1001, 60000))))
        self.assert_passes()

    def test_landmark_indices_must_be_exactly_zero_through_32(self):
        for bad_index in (-1, 33, 1):
            with self.subTest(bad_index=bad_index):
                self.make_run([pose(), pose()])
                self.landmarks[0]["landmark_index"] = str(bad_index)
                self.save()
                self.assert_rejected("Landmark indices|Duplicate landmark rows")

    def test_validity_flags_are_replayed_in_warmup_and_analysis(self):
        for index in (0, 1):
            with self.subTest(index=index):
                self.make_run([pose(), pose(), pose()], start=0.1, warmup=0.1)
                self.frames[index]["left_event_landmarks_valid"] = "0"
                self.save()
                self.assert_rejected("Detector validity mismatch")

    def test_truncated_warmup_with_adjusted_counts_is_rejected(self):
        for removed in (1, 2):
            with self.subTest(removed=removed):
                self.make_run([pose() for _ in range(5)], start=0.2, warmup=0.2)
                self.frames = self.frames[removed:]
                self.landmarks = [p for p in self.landmarks if int(p["frame_index"]) >= removed]
                self.save()
                self.assert_rejected("Retained time grid mismatch")

    def test_frozen_detector_mismatch_is_rejected_before_replay(self):
        self.make_run([pose(), pose(0.3)])
        # Valid archived hash but incompatible source. It must never be executed.
        archived = b"raise RuntimeError('archived code must not execute')\n"
        (self.root / "source" / "events.py").write_bytes(archived)
        self.manifest["source_sha256"]["events.py"] = hashlib.sha256(archived).hexdigest()
        self.save()
        with patch.object(audit_results, "CrossingDetector") as detector:
            self.assert_rejected("Current events.py does not match frozen detector source")
            detector.assert_not_called()

    def test_missing_detector_manifest_hash_is_rejected(self):
        self.make_run([pose()])
        del self.manifest["source_sha256"]["events.py"]
        self.save()
        self.assert_rejected("Current events.py does not match frozen detector source")

    def test_changed_source_snapshot_is_still_rejected(self):
        self.make_run([pose()])
        (self.root / "source" / "events.py").write_text("# changed\n", encoding="utf-8")
        self.assert_rejected("Source snapshot changed: events.py")


if __name__ == "__main__":
    unittest.main()
