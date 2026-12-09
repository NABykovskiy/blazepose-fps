import argparse
from collections import Counter
import csv
from fractions import Fraction
import hashlib
import json
from pathlib import Path

from events import CrossingDetector, timestamp_ms


def require(condition, message):
    if not condition:
        raise ValueError(message)


def rows(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def audit_run(directory):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    require(manifest["status"] == "complete", "Run is not complete")
    config = manifest["effective_config"]
    rate = Fraction(config["source_rate"])
    report = {"run_id": manifest["run_id"], "checks": [], "accuracy_evaluated": False}
    for name, expected_hash in manifest["source_sha256"].items():
        actual_hash = hashlib.sha256((directory / "source" / name).read_bytes()).hexdigest()
        require(actual_hash == expected_hash, f"Source snapshot changed: {name}")
    # Replay only the local implementation, never executable code from a saved run.
    detector_hash = hashlib.sha256(Path(__file__).with_name("events.py").read_bytes()).hexdigest()
    require(detector_hash == manifest["source_sha256"].get("events.py"),
            "Current events.py does not match frozen detector source")
    summaries = rows(directory / "summary.csv")
    require(len(summaries) == len(manifest["completed_conditions"]), "Summary count mismatch")
    for summary in manifest["completed_conditions"]:
        clip = next(c for c in config["clips"] if c["id"] == summary["clip_id"])
        factor, phase = summary["factor"], summary["phase"]
        condition = f"{clip['id']}_k{factor:02d}_p{phase:02d}"
        folder = directory / condition
        frames = rows(folder / "frames.csv")
        landmarks = rows(folder / "landmarks.csv")
        events = rows(folder / "events.csv")
        metadata = json.loads((folder / "source_metadata.json").read_text(encoding="utf-8"))
        require(metadata["width"] > 0 and metadata["height"] > 0,
                f"Invalid source dimensions: {condition}")
        detector = CrossingDetector(config["event_detector"], metadata["width"] / metadata["height"])
        start = Fraction(str(clip["start_seconds"]))
        end = Fraction(str(clip["end_seconds"]))
        warmup_start = max(Fraction(0), start - Fraction(str(config["sampling"]["warmup_seconds"])))
        require(len(frames) == summary["submitted_frames"], f"Frame count mismatch: {condition}")
        indices = [int(f["frame_index"]) for f in frames]
        require(len(set(indices)) == len(indices), f"Duplicate input frames: {condition}")
        require(all(b - a == factor for a, b in zip(indices, indices[1:])),
                f"Missing sampled input frames: {condition}")
        expected_indices = [n for n in range(int(end * rate) + 1)
                            if warmup_start <= Fraction(n) / rate < end and n % factor == phase]
        require(indices == expected_indices, f"Retained time grid mismatch (including warmup): {condition}")
        analyzed = [f for f in frames if f["in_analysis_window"] == "1"]
        require(len(analyzed) == summary["analysis_frames"], f"Analysis count mismatch: {condition}")
        require([int(f["frame_index"]) for f in analyzed] ==
                [n for n in expected_indices if Fraction(n) / rate >= start],
                f"Analysis time grid mismatch: {condition}")
        point_counts = Counter(int(p["frame_index"]) for p in landmarks)
        points = {(int(p["frame_index"]), int(p["landmark_index"])): p for p in landmarks}
        require(len(points) == len(landmarks), f"Duplicate landmark rows: {condition}")
        require(all(0 <= landmark_index < 33 for _, landmark_index in points),
                f"Landmark indices must be exactly 0..32: {condition}")
        require(set(point_counts).issubset(indices), f"Orphan landmark rows: {condition}")
        expected_events = []
        for frame in frames:
            index = int(frame["frame_index"])
            seconds = Fraction(index) / rate
            require(Fraction(frame["time_fraction_seconds"]) == seconds,
                    f"Wrong source timestamp: {condition}")
            require(frame["time_seconds"] == str(float(seconds)), f"Wrong frame timestamp: {condition}")
            require(int(frame["model_timestamp_ms"]) == timestamp_ms(seconds),
                    f"Wrong model timestamp: {condition}")
            require(index % factor == phase, f"Wrong sampling phase: {condition}")
            require(frame["in_analysis_window"] == str(int(seconds >= start)),
                    f"Wrong analysis flag: {condition}, frame {index}")
            require(frame["pose_detected"] in ("0", "1"), f"Invalid pose flag: {condition}, frame {index}")
            count = point_counts.get(index, 0)
            require(count == (33 if frame["pose_detected"] == "1" else 0),
                    f"Unexpected landmark count: {condition}, frame {index}")
            # Counts, uniqueness and the index range above ensure all 33 points exist.
            pose = [{name: float(points[index, i][name])
                     for name in ("x", "y", "z", "visibility", "presence")}
                    for i in range(33)] if count else None
            emitted, valid = detector.update(index, float(seconds), pose)
            for side in ("left", "right"):
                require(frame[f"{side}_event_landmarks_valid"] == str(int(valid[side])),
                        f"Detector validity mismatch: {condition}, frame {index}, {side}")
            # Unexported warmup/boundary events still affect the refractory interval.
            if seconds >= start:
                expected_events.extend(
                    {name: str(value) for name, value in event.items()}
                    for event in emitted
                    if event["crossing_interval_start_seconds"] >= float(start))
        # Exact CSV serialization also detects omitted or reordered events.
        require(events == expected_events, f"Detector event replay mismatch: {condition}")
        require(sum(int(f["pose_detected"]) for f in analyzed) == summary["analysis_pose_frames"],
                f"Pose detection count mismatch: {condition}")
        for side in ("left", "right"):
            require(sum(int(f[f"{side}_event_landmarks_valid"]) for f in analyzed) ==
                    summary[f"{side}_valid_frames"], f"Validity count mismatch: {condition}")
            require(sum(e["side"] == side for e in events) == summary[f"{side}_events"],
                    f"Event count mismatch: {condition}")
        report["checks"].append({"condition": condition, "frames": len(frames),
                                  "landmark_rows": len(landmarks), "events": len(events),
                                  "status": "passed"})
    report["status"] = "passed"
    report["detector_replayed"] = True
    return report


def main():
    parser = argparse.ArgumentParser(description="Audit saved data consistency, not model accuracy.")
    parser.add_argument("run_directory", type=Path)
    args = parser.parse_args()
    report = audit_run(args.run_directory)
    path = args.run_directory / "audit.json"
    with path.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
