import argparse
from collections import Counter
import csv
from fractions import Fraction
import hashlib
import json
from pathlib import Path

from events import timestamp_ms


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
        require(len(frames) == summary["submitted_frames"], f"Frame count mismatch: {condition}")
        indices = [int(f["frame_index"]) for f in frames]
        require(len(set(indices)) == len(indices), f"Duplicate input frames: {condition}")
        require(all(b - a == factor for a, b in zip(indices, indices[1:])),
                f"Missing sampled input frames: {condition}")
        analyzed = [f for f in frames if f["in_analysis_window"] == "1"]
        require(len(analyzed) == summary["analysis_frames"], f"Analysis count mismatch: {condition}")
        expected_indices = [n for n in range(int(Fraction(str(clip["end_seconds"])) * rate) + 1)
                            if Fraction(str(clip["start_seconds"])) <= Fraction(n) / rate <
                            Fraction(str(clip["end_seconds"])) and n % factor == phase]
        require([int(f["frame_index"]) for f in analyzed] == expected_indices,
                f"Analysis time grid mismatch: {condition}")
        point_counts = Counter(int(p["frame_index"]) for p in landmarks)
        points = {(int(p["frame_index"]), int(p["landmark_index"])): p for p in landmarks}
        require(len(points) == len(landmarks), f"Duplicate landmark rows: {condition}")
        frame_map = {int(f["frame_index"]): f for f in frames}
        require(set(point_counts).issubset(frame_map), f"Orphan landmark rows: {condition}")
        for frame in frames:
            index = int(frame["frame_index"])
            exact_time = Fraction(frame["time_fraction_seconds"])
            require(exact_time == Fraction(index) / rate, f"Wrong source timestamp: {condition}")
            require(int(frame["model_timestamp_ms"]) == timestamp_ms(exact_time),
                    f"Wrong model timestamp: {condition}")
            require(index % factor == phase, f"Wrong sampling phase: {condition}")
            count = point_counts.get(index, 0)
            require(count == (33 if frame["pose_detected"] == "1" else 0),
                    f"Unexpected landmark count: {condition}, frame {index}")
        require(sum(int(f["pose_detected"]) for f in analyzed) == summary["analysis_pose_frames"],
                f"Pose detection count mismatch: {condition}")
        for side in ("left", "right"):
            require(sum(int(f[f"{side}_event_landmarks_valid"]) for f in analyzed) ==
                    summary[f"{side}_valid_frames"], f"Validity count mismatch: {condition}")
            require(sum(e["side"] == side for e in events) == summary[f"{side}_events"],
                    f"Event count mismatch: {condition}")
        for event in events:
            index, before = int(event["frame_index"]), int(event["previous_frame_index"])
            require(index - before == factor, f"Event bridges missing data: {condition}")
            side = event["side"]
            shoulder, wrist = (11, 15) if side == "left" else (12, 16)
            for i in (before, index):
                require(frame_map[i]["in_analysis_window"] == "1", f"Boundary event: {condition}")
                require(frame_map[i][f"{side}_event_landmarks_valid"] == "1",
                        f"Invalid event landmarks: {condition}")
            delta_before = float(points[before, shoulder]["y"]) - float(points[before, wrist]["y"])
            delta_after = float(points[index, shoulder]["y"]) - float(points[index, wrist]["y"])
            require(delta_before < 0 <= delta_after, f"Event is not an upward crossing: {condition}")
            require(event["time_seconds"] == frame_map[index]["time_seconds"],
                    f"Wrong event timestamp: {condition}")
        report["checks"].append({"condition": condition, "frames": len(frames),
                                  "landmark_rows": len(landmarks), "events": len(events),
                                  "status": "passed"})
    report["status"] = "passed"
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
