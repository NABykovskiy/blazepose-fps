import argparse
import csv
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import json
from pathlib import Path

import av


FIELDS = [
    "annotation_id", "clip_id", "record_id", "side",
    "interval_start_frame", "interval_end_frame",
    "interval_start_time_fraction_seconds", "interval_end_time_fraction_seconds",
    "interval_start_seconds", "interval_end_seconds", "status", "annotator",
    "human_validated", "note", "evidence_sheets",
]


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_records(data, rate):
    source = data["source"]
    first, last = source["analysis_first_frame"], source["analysis_last_frame"]
    start = Fraction(source["analysis_start_seconds"])
    end = Fraction(source["analysis_end_seconds_exclusive"])
    require(rate > 0 and 0 <= start < end, "Invalid source rate or analysis interval")
    require(Fraction(first - 1) / rate < start <= Fraction(first) / rate,
            "Analysis first frame does not match its timestamp boundary")
    require(Fraction(last) / rate < end <= Fraction(last + 1) / rate,
            "Analysis last frame does not match its timestamp boundary")
    require(data["annotator"] == "AI_assistant" and data["human_validated"] is False
            and data["ground_truth"] is False and data["used_for_accuracy_metrics"] is False,
            "This exporter requires explicitly provisional AI annotations")
    require(source["frame_indices_zero_based"] is True, "Zero-based frames required")
    seen = set()
    for group, status in [("events", "observed_visual_crossing_needs_human_review"),
                          ("uncertain_windows", "unresolved_not_negative")]:
        for record in data[group]:
            require(record["id"] not in seen, "Duplicate record ID")
            seen.add(record["id"])
            require(record["side"] in {"left", "right"}, "Invalid anatomical side")
            require(record["status"] == status, "Unexpected annotation status")
            require(type(record["start_frame"]) is int and type(record["end_frame"]) is int,
                    "Frame bounds must be integers")
            require(first <= record["start_frame"] <= record["end_frame"] <= last,
                    "Record outside analysis window")
        for side in ["left", "right"]:
            ordered = sorted((r for r in data[group] if r["side"] == side),
                             key=lambda r: r["start_frame"])
            require(all(a["end_frame"] < b["start_frame"] for a, b in zip(ordered, ordered[1:])),
                    "Overlapping same-side records within a group")
    for event in data["events"]:
        for window in data["uncertain_windows"]:
            require(event["side"] != window["side"]
                    or event["end_frame"] < window["start_frame"]
                    or window["end_frame"] < event["start_frame"],
                    "Event overlaps a same-side unresolved window")
    for note in data["screening_notes"]:
        require(note["side"] in {"left", "right", "both"}
                and first <= note["start_frame"] <= note["end_frame"] <= last,
                "Invalid screening-note window")


def main():
    parser = argparse.ArgumentParser(description="Validate and export provisional AI visual labels; no accuracy metrics.")
    parser.add_argument("annotation", type=Path)
    parser.add_argument("video", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    if args.output_dir.exists():
        parser.error("Output directory already exists; refusing to overwrite")
    root = Path(__file__).resolve().parents[1]
    data = json.loads(args.annotation.read_text(encoding="utf-8"))
    source = data["source"]
    rate = Fraction(source["frame_rate"])
    validate_records(data, rate)
    require(args.video.name == source["filename"], "Source filename mismatch")
    require(args.video.stat().st_size == source["size_bytes"], "Source size mismatch")
    require(sha256(args.video) == source["sha256"], "Source hash mismatch")

    sheets, evidence, covered = [], [], set()
    for batch in data["review"]["evidence_batches"]:
        require(batch["all_sheets_viewed"] is True, "Review batch not marked as viewed")
        manifest_path = root / batch["manifest"]
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        require(manifest["video_filename"] == source["filename"]
                and manifest["pose_predictions_used"] is False
                and manifest["frame_indices_zero_based"] is True,
                "Inconsistent review manifest")
        evidence.append({"path": batch["manifest"], "sha256": sha256(manifest_path),
                         "exporter_sha256": manifest["exporter_sha256"]})
        for sheet in manifest["sheets"]:
            image = manifest_path.parent / sheet["file"]
            frames = {row["frame_index"] for row in sheet["frames"]}
            require(len(frames) == len(sheet["frames"]), "Duplicate frame in review sheet")
            for row in sheet["frames"]:
                require(Fraction(row["time_fraction_seconds"]) == Fraction(row["frame_index"]) / rate,
                        "Review timestamp mismatch")
            relative = image.relative_to(root).as_posix()
            sheets.append((relative, frames))
            evidence.append({"path": relative, "sha256": sha256(image)})
            covered.update(frames)
    analysis = set(range(source["analysis_first_frame"], source["analysis_last_frame"] + 1))
    require(analysis <= covered, "Review images do not cover every analysis frame")
    require(len(analysis) == data["review"]["analysis_frames_screened"], "Screened count mismatch")

    decoded = 0
    with av.open(str(args.video)) as container:
        stream = container.streams.video[0]
        stream.codec_context.thread_count = 1
        require(Fraction(stream.average_rate) == rate, "Decoded source rate mismatch")
        origin = Fraction(stream.start_time or 0) * stream.time_base
        for index, frame in enumerate(container.decode(stream)):
            require(frame.pts is not None, "Missing source presentation timestamp")
            require(Fraction(frame.pts) * frame.time_base - origin == Fraction(index) / rate,
                    "Decoded source timestamp mismatch")
            decoded += 1
            if index >= max(covered):
                break
    require(decoded > max(covered), "Source does not cover the reviewed frames")

    tables = {}
    for group in ["events", "uncertain_windows"]:
        rows = []
        for record in data[group]:
            start, end = Fraction(record["start_frame"]) / rate, Fraction(record["end_frame"]) / rate
            frame_set = set(range(record["start_frame"], record["end_frame"] + 1))
            require(frame_set <= covered, "Missing evidence for a record")
            rows.append({
                "annotation_id": data["annotation_id"], "clip_id": data["clip_id"],
                "record_id": record["id"], "side": record["side"],
                "interval_start_frame": record["start_frame"], "interval_end_frame": record["end_frame"],
                "interval_start_time_fraction_seconds": str(start),
                "interval_end_time_fraction_seconds": str(end),
                "interval_start_seconds": f"{float(start):.12f}",
                "interval_end_seconds": f"{float(end):.12f}",
                "status": record["status"], "annotator": data["annotator"], "human_validated": False,
                "note": record["note"],
                "evidence_sheets": ";".join(path for path, frames in sheets if frames & frame_set),
            })
        tables[group] = rows

    args.output_dir.mkdir(parents=True, exist_ok=False)
    outputs = []
    for group, rows in tables.items():
        path = args.output_dir / f"{group}.csv"
        with path.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        outputs.append({"file": path.name, "sha256": sha256(path), "rows": len(rows)})
    report = {
        "status": "integrity_checks_passed_not_visual_validation",
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "annotation_id": data["annotation_id"],
        "annotation_sha256": sha256(args.annotation),
        "export_script_sha256": sha256(Path(__file__)),
        "source_sha256": source["sha256"],
        "source_rate": str(rate),
        "pyav_version": av.__version__,
        "verified_source_timestamp_frames": decoded,
        "analysis_frames_with_review_images": len(analysis),
        "review_sheet_count": len(sheets),
        "event_count_by_side": {side: sum(r["side"] == side for r in data["events"])
                                for side in ["left", "right"]},
        "uncertain_window_count": len(data["uncertain_windows"]),
        "human_validated": False,
        "accuracy_metrics_computed": False,
        "limitations": "Checks verify hashes, frame/time mapping, bounds, IDs and evidence references; they do not establish the correctness or completeness of visual labels.",
        "outputs": outputs,
        "evidence": evidence,
    }
    with (args.output_dir / "validation.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"status": report["status"], "events": report["event_count_by_side"],
                      "uncertain_windows": report["uncertain_window_count"],
                      "analysis_frames": len(analysis), "review_sheets": len(sheets)}))


if __name__ == "__main__":
    main()
