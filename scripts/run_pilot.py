import argparse
from contextlib import ExitStack
import csv
from datetime import datetime, timezone
from fractions import Fraction
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import sys
import tempfile
import time

from events import CrossingDetector, selected_frame, timestamp_ms
from fetch_model import sha256_file


ROOT = Path(__file__).resolve().parents[1]
FRAME_FIELDS = ["frame_index", "pts", "time_base", "time_fraction_seconds", "time_seconds",
                "model_timestamp_ms", "in_analysis_window", "pose_detected",
                "left_event_landmarks_valid", "right_event_landmarks_valid", "inference_ms"]
LANDMARK_FIELDS = ["frame_index", "time_seconds", "landmark_index", "x", "y", "z",
                   "visibility", "presence", "world_x", "world_y", "world_z"]
EVENT_FIELDS = ["side", "frame_index", "time_seconds", "previous_frame_index",
                "crossing_interval_start_seconds", "crossing_interval_end_seconds",
                "time_assignment", "reference_status"]


def write_json(path, data):
    payload = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=f".{path.name}.", suffix=".tmp", delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        except BaseException:
            handle.close()
            temporary.unlink()
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def csv_output(stack, path, fields):
    handle = stack.enter_context(path.open("x", encoding="utf-8", newline=""))
    writer = csv.DictWriter(handle, fieldnames=fields)
    writer.writeheader()
    return writer


def validate_config(config):
    if Fraction(config["source_rate"]) <= 0:
        raise ValueError("Source frame rate must be positive")
    sampling = config["sampling"]
    if sampling["warmup_seconds"] < 0:
        raise ValueError("Warmup must be nonnegative")
    if not sampling["factors"] or not sampling["phases"]:
        raise ValueError("At least one factor and phase are required")
    if len(set(sampling["factors"])) != len(sampling["factors"]):
        raise ValueError("Duplicate sampling factors")
    if len(set(sampling["phases"])) != len(sampling["phases"]):
        raise ValueError("Duplicate sampling phases")
    if any(type(k) is not int or k < 1 for k in sampling["factors"]):
        raise ValueError("Factors must be positive integers")
    if any(type(p) is not int or p < 0 for p in sampling["phases"]):
        raise ValueError("Phases must be nonnegative integers")
    if any(not any(p < k for k in sampling["factors"]) for p in sampling["phases"]):
        raise ValueError("A requested phase is invalid for every factor")
    for clip in config["clips"]:
        if not 0 <= clip["start_seconds"] < clip["end_seconds"]:
            raise ValueError("Invalid clip interval")
        if Path(clip["filename"]).name != clip["filename"]:
            raise ValueError("Video filename must not include directories")
        if not clip["id"] or not all(c.isalnum() or c in "_-" for c in clip["id"]):
            raise ValueError("Clip id must contain only letters, digits, underscore or hyphen")
    if len({c["id"] for c in config["clips"]}) != len(config["clips"]):
        raise ValueError("Duplicate clip ids")
    model = config["model"]
    if (model["variant"], model["running_mode"], model["delegate"], model["num_poses"]) != (
            "full", "VIDEO", "CPU", 1):
        raise ValueError("This pilot requires Full / VIDEO / CPU / one pose")
    event = config["event_detector"]
    if event["interpolation"] or event["external_smoothing"]:
        raise ValueError("Interpolation and external smoothing are not implemented")
    if event["minimum_interval_seconds"] < 0 or event["rearm_margin_torso_fraction"] <= 0:
        raise ValueError("Invalid event thresholds")
    for name in ("min_visibility", "min_presence"):
        if not 0 <= event[name] <= 1:
            raise ValueError(f"{name} must be between zero and one")


def run_condition(video_path, model_path, clip, config, factor, phase, output):
    import av
    import mediapipe as mp

    output.mkdir()
    rate = Fraction(config["source_rate"])
    start = Fraction(str(clip["start_seconds"]))
    end = Fraction(str(clip["end_seconds"]))
    warmup_start = max(Fraction(0), start - Fraction(str(config["sampling"]["warmup_seconds"])))
    model_config = config["model"]
    options = mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model_path),
                                         delegate=mp.tasks.BaseOptions.Delegate.CPU),
        running_mode=mp.tasks.vision.RunningMode.VIDEO,
        num_poses=1,
        min_pose_detection_confidence=model_config["min_pose_detection_confidence"],
        min_pose_presence_confidence=model_config["min_pose_presence_confidence"],
        min_tracking_confidence=model_config["min_tracking_confidence"],
        output_segmentation_masks=model_config["output_segmentation_masks"],
    )
    counts = dict(submitted_frames=0, analysis_frames=0, analysis_pose_frames=0,
                  left_valid_frames=0, right_valid_frames=0, left_events=0, right_events=0)
    inference_times = []
    previous_ms = None
    saw_interval_end = False
    clock = time.perf_counter()
    with ExitStack() as stack:
        frames_csv = csv_output(stack, output / "frames.csv", FRAME_FIELDS)
        points_csv = csv_output(stack, output / "landmarks.csv", LANDMARK_FIELDS)
        events_csv = csv_output(stack, output / "events.csv", EVENT_FIELDS)
        container = stack.enter_context(av.open(str(video_path)))
        stream = container.streams.video[0]
        if stream.average_rate != rate:
            raise ValueError(f"Unexpected encoded frame rate: {stream.average_rate}")
        stream.codec_context.thread_count = 1
        origin = Fraction(stream.start_time or 0) * stream.time_base
        source_metadata = dict(width=stream.width, height=stream.height,
                               average_rate=str(stream.average_rate),
                               time_base=str(stream.time_base), start_time=stream.start_time,
                               declared_frames=stream.frames, codec=stream.codec_context.name)
        detector = CrossingDetector(config["event_detector"], stream.width / stream.height)
        runner = stack.enter_context(mp.tasks.vision.PoseLandmarker.create_from_options(options))
        for index, frame in enumerate(container.decode(stream)):
            if frame.pts is None:
                raise ValueError("Source frame has no presentation timestamp")
            seconds = Fraction(frame.pts) * frame.time_base - origin
            if seconds != Fraction(index, 1) / rate:
                raise ValueError("Source timestamps differ from the verified constant-rate timeline")
            if seconds >= end:
                saw_interval_end = True
                break
            if seconds < warmup_start or not selected_frame(index, factor, phase):
                continue
            model_ms = timestamp_ms(seconds)
            if previous_ms is not None and model_ms <= previous_ms:
                raise ValueError("Model timestamps are not strictly increasing")
            previous_ms = model_ms
            image = mp.Image(image_format=mp.ImageFormat.SRGB,
                             data=frame.to_ndarray(format="rgb24"))
            began = time.perf_counter()
            result = runner.detect_for_video(image, model_ms)
            elapsed_ms = (time.perf_counter() - began) * 1000
            inference_times.append(elapsed_ms)
            counts["submitted_frames"] += 1
            pose = None
            if result.pose_landmarks:
                pose = [dict(x=p.x, y=p.y, z=p.z, visibility=p.visibility, presence=p.presence)
                        for p in result.pose_landmarks[0]]
                world = result.pose_world_landmarks[0]
                for i, (p, w) in enumerate(zip(pose, world, strict=True)):
                    points_csv.writerow(dict(frame_index=index, time_seconds=float(seconds),
                                             landmark_index=i, **p, world_x=w.x,
                                             world_y=w.y, world_z=w.z))
            events, valid = detector.update(index, float(seconds), pose)
            analyzed = seconds >= start
            if analyzed:
                counts["analysis_frames"] += 1
                counts["analysis_pose_frames"] += int(pose is not None)
                for side in ("left", "right"):
                    counts[f"{side}_valid_frames"] += int(valid[side])
                for event in events:
                    if event["crossing_interval_start_seconds"] >= float(start):
                        events_csv.writerow(event)
                        counts[f"{event['side']}_events"] += 1
            frames_csv.writerow(dict(
                frame_index=index, pts=frame.pts, time_base=str(frame.time_base),
                time_fraction_seconds=str(seconds), time_seconds=float(seconds),
                model_timestamp_ms=model_ms, in_analysis_window=int(analyzed),
                pose_detected=int(pose is not None),
                left_event_landmarks_valid=int(valid["left"]),
                right_event_landmarks_valid=int(valid["right"]), inference_ms=elapsed_ms))
    if not saw_interval_end or not counts["analysis_frames"]:
        raise ValueError("Video does not cover the requested analysis interval")
    summary = dict(clip_id=clip["id"], factor=factor, phase=phase,
                   input_fps_fraction=str(rate / factor), input_fps=float(rate / factor),
                   analysis_start_seconds=float(start), analysis_end_seconds=float(end),
                   **counts, inference_median_ms=statistics.median(inference_times),
                   total_wall_seconds=time.perf_counter() - clock,
                   accuracy_evaluated=False, status="complete")
    write_json(output / "summary.json", summary)
    write_json(output / "source_metadata.json", source_metadata)
    return summary


def main():
    parser = argparse.ArgumentParser(description="Run the saved BlazePose FPS technical pilot.")
    parser.add_argument("--video-dir", type=Path, required=True)
    parser.add_argument("--config", type=Path, default=ROOT / "configs/pilot.json")
    parser.add_argument("--model", type=Path, default=ROOT / "models" / "pose_landmarker_full.task")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "results")
    parser.add_argument("--clip", action="append", help="Override enabled clips by id; repeatable.")
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    validate_config(config)
    assets = json.loads((ROOT / "configs/assets.json").read_text(encoding="utf-8"))
    asset = assets["model"]
    if args.model.stat().st_size != asset["size_bytes"] or sha256_file(args.model) != asset["sha256"]:
        raise ValueError("Model does not match the pinned artifact")
    clips = [c for c in config["clips"] if c["id"] in args.clip] if args.clip else [
        c for c in config["clips"] if c["pilot_enabled"]]
    if args.clip and set(args.clip) != {c["id"] for c in clips}:
        raise ValueError("Unknown clip id")
    if not clips:
        raise ValueError("No clips selected")
    video_sources = {c["id"]: dict(filename=c["filename"],
                                 sha256=sha256_file(args.video_dir / c["filename"]),
                                 bytes=(args.video_dir / c["filename"]).stat().st_size)
                     for c in clips}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    output = args.output_dir / stamp
    output.mkdir(parents=True, exist_ok=False)
    source_dir = output / "source"
    source_dir.mkdir()
    files = sorted(p for folder, pattern in (("scripts", "*.py"), ("tests", "*.py"), ("configs", "*.json"))
                   for p in (ROOT / folder).glob(pattern) if p.is_file() and ".local." not in p.name)
    files += [ROOT / "requirements.txt", ROOT / "requirements-lock.txt",
              ROOT / "annotations/reference_candidates.csv"]
    if len({p.name.casefold() for p in files}) != len(files):
        raise ValueError("Duplicate source basenames in flat snapshot")
    source_locations = {p.name: p.relative_to(ROOT).as_posix() for p in files}
    for file in files:
        shutil.copyfile(file, source_dir / file.name)
    write_json(output / "config.json", config)
    write_json(output / "environment-local.json", dict(video_directory=str(args.video_dir.resolve()),
                                                       interpreter=sys.executable))
    packages = sorted(f"{d.metadata['Name']}=={d.version}" for d in importlib.metadata.distributions())
    (output / "requirements-lock.txt").write_text("\n".join(packages) + "\n", encoding="utf-8")
    manifest = dict(
        run_id=stamp, status="running", study_status=config["status"],
        python=platform.python_version(), platform=platform.platform(), machine=platform.machine(),
        model=asset, source_videos=video_sources, effective_config=config,
        implementation=assets["implementation"], dataset_terms=assets["dataset"]["terms"],
        source_sha256={p.name: sha256_file(p) for p in source_dir.iterdir()},
        source_locations=source_locations,
        sampling_scope="Configured phases only; no phase-robustness conclusions from phase zero.",
        timestamp_conversion="Exact presentation time in CSV; nearest integer millisecond, ties up, for API.",
        boundary_policy="Half-open analysis window; events require both bracketing samples inside it.",
        reference_status=config["reference"], completed_conditions=[])
    write_json(output / "manifest.json", manifest)
    print(f"RUN_DIRECTORY={output}", flush=True)
    try:
        for clip in clips:
            for factor in config["sampling"]["factors"]:
                for phase in config["sampling"]["phases"]:
                    if phase >= factor:
                        continue
                    condition_id = f"{clip['id']}_k{factor:02d}_p{phase:02d}"
                    manifest["active_condition"] = condition_id
                    write_json(output / "manifest.json", manifest)
                    summary = run_condition(args.video_dir / clip["filename"], args.model,
                                            clip, config, factor, phase, output / condition_id)
                    manifest["completed_conditions"].append(summary)
                    write_json(output / "manifest.json", manifest)
                    print(json.dumps(summary), flush=True)
        with (output / "summary.csv").open("x", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(manifest["completed_conditions"][0]))
            writer.writeheader()
            writer.writerows(manifest["completed_conditions"])
        manifest["status"] = "complete"
        manifest.pop("active_condition", None)
    except BaseException as error:
        manifest["status"] = "failed"
        manifest["error_type"] = type(error).__name__
        raise
    finally:
        write_json(output / "manifest.json", manifest)


if __name__ == "__main__":
    main()
