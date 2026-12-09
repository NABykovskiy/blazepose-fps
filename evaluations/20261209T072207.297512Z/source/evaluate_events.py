import argparse
import ast
import csv
import hashlib
from datetime import datetime, timezone
from fractions import Fraction
import json
from pathlib import Path
import shutil
import statistics

from audit_results import audit_run, require, rows
from fetch_model import sha256_file


ROOT = Path(__file__).resolve().parents[1]
SIDES = ("left", "right")


def inference_signature(run):
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    config = manifest["effective_config"]
    tree = ast.parse((run / "source/run_pilot.py").read_text(encoding="utf-8"))
    nodes = [node for node in tree.body
             if (isinstance(node, ast.Assign)
                 and not (len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                          and node.targets[0].id == "ROOT"))
             or isinstance(node, ast.FunctionDef) and node.name in ("run_condition", "csv_output")]
    require({node.name for node in nodes if isinstance(node, ast.FunctionDef)} == {"run_condition", "csv_output"},
            "Unknown runner implementation")
    implementation = "\n".join(ast.dump(node, include_attributes=False) for node in nodes)
    packages = sorted(line.strip().lower() for line in (run / "requirements-lock.txt").read_text(encoding="utf-8").splitlines()
                      if line.strip())
    return {"model_sha256": manifest["model"]["sha256"], "model": config["model"],
            "event_detector": {k: v for k, v in config["event_detector"].items() if k != "parameters_status"},
            "source_rate": str(Fraction(config["source_rate"])),
            "warmup_seconds": str(Fraction(str(config["sampling"]["warmup_seconds"]))),
            "phase_anchor": config["sampling"]["phase_anchor"],
            "runner_condition_sha256": hashlib.sha256(implementation.encode("utf-8")).hexdigest(),
            "events_sha256": sha256_file(run / "source/events.py"),
            "python": manifest["python"], "platform": manifest["platform"], "machine": manifest["machine"],
            "implementation": manifest["implementation"], "packages": packages}


def register_compatibility(known, clip_ids, signature):
    for clip_id in clip_ids:
        require(clip_id not in known or known[clip_id] == signature,
                f"Incompatible inference settings or implementation for {clip_id}; evaluate runs separately")
        known[clip_id] = signature


def interval_errors(time, reference):
    start, end = reference["start"], reference["end"]
    return max(start - time, Fraction(0), time - end), max(abs(time - start), abs(time - end))


def match_events(references, predictions, tolerance):
    require(tolerance >= 0, "Negative matching tolerance")
    require(all(a["end"] < b["start"] for a, b in zip(references, references[1:])),
            "References must be ordered and nonoverlapping for one side")
    require(all(a["time"] <= b["time"] for a, b in zip(predictions, predictions[1:])),
            "Predictions must be chronological for one side")
    grid = [[(0, Fraction(0), ()) for _ in range(len(predictions) + 1)]
            for _ in range(len(references) + 1)]
    for i, reference in enumerate(references, 1):
        for j, prediction in enumerate(predictions, 1):
            options = [grid[i - 1][j], grid[i][j - 1]]
            distance, _ = interval_errors(prediction["time"], reference)
            if distance <= tolerance:
                count, cost, pairs = grid[i - 1][j - 1]
                options.append((count + 1, cost + distance, pairs + ((i - 1, j - 1),)))
            grid[i][j] = min(options, key=lambda item: (-item[0], item[1], item[2]))
    return list(grid[-1][-1][2])


def merge_intervals(intervals):
    merged = []
    for start, end in sorted(intervals):
        require(start <= end, "Reversed exclusion interval")
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def eligible_interval(start, end, domain):
    return (domain["start"] <= start <= end < domain["end"]
            and not any(start <= b and a <= end for a, b in domain["masks"]))


def make_domain(references, exclusions, start, end, guard):
    require(guard >= 0 and start + guard < end - guard, "Guard empties analysis window")
    domain = {"start": start + guard, "end": end - guard,
              "masks": merge_intervals([(r["start"] - guard, r["end"] + guard) for r in exclusions])}
    excluded = set()
    while True:
        newly_excluded = {r["id"] for r in references if r["id"] not in excluded
                          and not eligible_interval(r["start"], r["end"], domain)}
        if not newly_excluded:
            break
        excluded.update(newly_excluded)
        domain["masks"] = merge_intervals(domain["masks"] + [
            (r["start"] - guard, r["end"] + guard) for r in references if r["id"] in newly_excluded])
    duration = domain["end"] - domain["start"]
    duration -= sum((max(Fraction(0), min(b, domain["end"]) - max(a, domain["start"]))
                     for a, b in domain["masks"]), Fraction(0))
    domain["duration"] = duration
    return domain, [r for r in references if r["id"] not in excluded], [r for r in references if r["id"] in excluded]


def score_matches(references, predictions, pairs):
    tp = len(pairs)
    fp, fn = len(predictions) - tp, len(references) - tp
    errors = [interval_errors(predictions[j]["time"], references[i]) for i, j in pairs]
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None,
        "mean_min_abs_error_ms": float(statistics.mean(e[0] for e in errors) * 1000) if errors else None,
        "mean_max_abs_error_ms": float(statistics.mean(e[1] for e in errors) * 1000) if errors else None,
        "median_min_abs_error_ms": float(statistics.median(e[0] for e in errors) * 1000) if errors else None,
        "median_max_abs_error_ms": float(statistics.median(e[1] for e in errors) * 1000) if errors else None,
    }


def load_reference(data):
    clips = {}
    for clip in data["clips"]:
        require(clip["clip_id"] not in clips, "Duplicate reference clip")
        source = clip["source"]
        rate = Fraction(source["frame_rate"])
        start = Fraction(source["analysis_start_seconds"])
        end = Fraction(source["analysis_end_seconds_exclusive"])
        require(rate > 0 and 0 <= start < end, "Invalid reference timeline")
        converted = {"source": source, "rate": rate, "start": start, "end": end}
        ids = set()
        for group in ("events", "exclusions"):
            converted[group] = []
            for row in clip[group]:
                require(row["id"] not in ids and row["side"] in SIDES, "Duplicate ID or invalid side")
                ids.add(row["id"])
                require(type(row["start_frame"]) is int and type(row["end_frame"]) is int,
                        "Reference frame bounds must be integers")
                a, b = Fraction(row["start_frame"]) / rate, Fraction(row["end_frame"]) / rate
                require(start <= a <= b < end, "Reference outside analysis window")
                require(str(a) == row["start_time_fraction_seconds"] and str(b) == row["end_time_fraction_seconds"],
                        "Reference frame/time mismatch")
                converted[group].append({**row, "start": a, "end": b})
            converted[group].sort(key=lambda r: (r["start"], r["id"]))
        for side in SIDES:
            refs = [r for r in converted["events"] if r["side"] == side]
            require(all(a["end"] < b["start"] for a, b in zip(refs, refs[1:])),
                    "Overlapping same-side reference intervals")
        clips[clip["clip_id"]] = converted
    return clips


def write_csv(path, records, fields=None):
    with path.open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields or list(records[0]))
        writer.writeheader()
        writer.writerows(records)


def evaluate_run(run, references, protocol):
    audit = audit_run(run)
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    config = manifest["effective_config"]
    primary = Fraction(protocol["primary_tolerance_seconds"])
    tolerances = [primary] + [Fraction(t) for t in protocol["sensitivity_tolerances_seconds"]]
    guard = Fraction(protocol["guard_seconds"])
    require(len(set(tolerances)) == len(tolerances) and min(tolerances) >= 0 and guard >= max(tolerances),
            "Require unique nonnegative tolerances and guard >= every tolerance")
    require(protocol["time_assignment"] == config["event_detector"]["time_assignment"],
            "Unexpected detector time assignment")
    metrics, details, exclusions, eligibility, input_hashes = [], [], [], [], {}
    for path in (run / "manifest.json", run / "config.json", run / "summary.csv", run / "requirements-lock.txt"):
        input_hashes[path.name] = sha256_file(path)
    for summary in manifest["completed_conditions"]:
        clip_id = summary["clip_id"]
        factor, phase = summary["factor"], summary["phase"]
        condition = f"{clip_id}_k{factor:02d}_p{phase:02d}"
        base = {"run_id": manifest["run_id"], "condition": condition, "clip_id": clip_id,
                "factor": factor, "phase": phase, "input_fps": summary["input_fps"],
                "input_fps_fraction": summary["input_fps_fraction"]}
        folder = run / condition
        for name in ("events.csv", "frames.csv", "landmarks.csv", "summary.json", "source_metadata.json"):
            input_hashes[f"{condition}/{name}"] = sha256_file(folder / name)
        if clip_id not in references:
            eligibility.append({**base, "status": "not_evaluated_no_reviewed_reference"})
            continue
        ref = references[clip_id]
        require(manifest["source_videos"][clip_id]["sha256"] == ref["source"]["sha256"],
                "Reference video hash does not match inference source")
        require(Fraction(config["source_rate"]) == ref["rate"], "Reference frame rate mismatch")
        require(Fraction(str(summary["analysis_start_seconds"])) == ref["start"]
                and Fraction(str(summary["analysis_end_seconds"])) == ref["end"],
                "Reference analysis window mismatch")
        raw = rows(folder / "events.csv")
        predictions = [{**r, "id": f"P{i:03d}", "time": Fraction(int(r["frame_index"])) / ref["rate"]}
                       for i, r in enumerate(raw, 1)]
        require(len({(r["side"], r["frame_index"]) for r in predictions}) == len(predictions),
                "Duplicate prediction")
        require(all(abs(float(r["time"]) - float(r["time_seconds"])) < 1e-9 for r in predictions),
                "Prediction frame/time mismatch")
        side_data = {}
        for side in SIDES:
            all_refs = [r for r in ref["events"] if r["side"] == side]
            all_preds = sorted([r for r in predictions if r["side"] == side], key=lambda r: r["time"])
            masks = [r for r in ref["exclusions"] if r["side"] == side]
            domain, kept_refs, removed_refs = make_domain(all_refs, masks, ref["start"], ref["end"], guard)
            kept_preds = [r for r in all_preds if eligible_interval(r["time"], r["time"], domain)]
            removed_preds = [r for r in all_preds if not eligible_interval(r["time"], r["time"], domain)]
            side_data[side] = (kept_refs, kept_preds, len(removed_refs), len(removed_preds), domain)
            for kind, records in (("reference", removed_refs), ("prediction", removed_preds)):
                for row in records:
                    exclusions.append({**base, "side": side, "kind": kind, "id": row["id"],
                                       "start_time_fraction_seconds": str(row.get("start", row.get("time"))),
                                       "end_time_fraction_seconds": str(row.get("end", row.get("time"))),
                                       "reason": "fixed_annotation_only_guarded_domain"})
            eligibility.append({**base, "side": side, "status": "exploratory_evaluated",
                                "eligible_reference_ids": [r["id"] for r in kept_refs],
                                "excluded_reference_ids": [r["id"] for r in removed_refs],
                                "evaluated_duration_seconds": float(domain["duration"]),
                                "evaluated_duration_fraction_seconds": str(domain["duration"]),
                                "domain_start": str(domain["start"]), "domain_end_exclusive": str(domain["end"]),
                                "closed_masks": [[str(a), str(b)] for a, b in domain["masks"]]})
        for tolerance in tolerances:
            total_refs, total_preds, total_pairs = [], [], []
            for side in SIDES:
                kept_refs, kept_preds, nr, np, domain = side_data[side]
                pairs = match_events(kept_refs, kept_preds, tolerance)
                meta = {**base, "side": side, "tolerance_seconds": float(tolerance),
                        "primary": tolerance == primary}
                metrics.append({**meta, "eligible_references": len(kept_refs),
                                "eligible_predictions": len(kept_preds),
                                "excluded_references": nr, "excluded_predictions": np,
                                "evaluated_side_seconds": float(domain["duration"]),
                                **score_matches(kept_refs, kept_preds, pairs)})
                matched_refs, matched_preds = {i for i, _ in pairs}, {j for _, j in pairs}
                for i, j in pairs:
                    reference, prediction = kept_refs[i], kept_preds[j]
                    lo, hi = interval_errors(prediction["time"], reference)
                    details.append({**meta, "outcome": "TP", "reference_id": reference["id"],
                                    "prediction_id": prediction["id"],
                                    "reference_start": str(reference["start"]), "reference_end": str(reference["end"]),
                                    "prediction_time": str(prediction["time"]),
                                    "min_abs_error_ms": float(lo * 1000), "max_abs_error_ms": float(hi * 1000)})
                for i, reference in enumerate(kept_refs):
                    if i not in matched_refs:
                        details.append({**meta, "outcome": "FN", "reference_id": reference["id"],
                                        "prediction_id": "", "reference_start": str(reference["start"]),
                                        "reference_end": str(reference["end"]), "prediction_time": "",
                                        "min_abs_error_ms": None, "max_abs_error_ms": None})
                for j, prediction in enumerate(kept_preds):
                    if j not in matched_preds:
                        details.append({**meta, "outcome": "FP", "reference_id": "",
                                        "prediction_id": prediction["id"], "reference_start": "",
                                        "reference_end": "", "prediction_time": str(prediction["time"]),
                                        "min_abs_error_ms": None, "max_abs_error_ms": None})
                total_pairs.extend((i + len(total_refs), j + len(total_preds)) for i, j in pairs)
                total_refs.extend(kept_refs)
                total_preds.extend(kept_preds)
            metrics.append({**base, "side": "both", "tolerance_seconds": float(tolerance),
                            "primary": tolerance == primary, "eligible_references": len(total_refs),
                            "eligible_predictions": len(total_preds),
                            "excluded_references": sum(side_data[s][2] for s in SIDES),
                            "excluded_predictions": sum(side_data[s][3] for s in SIDES),
                            "evaluated_side_seconds": float(sum(side_data[s][4]["duration"] for s in SIDES)),
                            **score_matches(total_refs, total_preds, total_pairs)})
    return {"metrics": metrics, "details": details, "exclusions": exclusions,
            "eligibility": eligibility, "audit": audit, "input_sha256": input_hashes}


def main():
    parser = argparse.ArgumentParser(description="Evaluate FPS event timing against reviewed intervals with fixed uncertainty exclusions.")
    parser.add_argument("run_directories", nargs="+", type=Path)
    parser.add_argument("--reference", type=Path, default=ROOT / "annotations/reference_v1.json")
    parser.add_argument("--protocol", type=Path, default=ROOT / "configs/evaluation_protocol.json")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "evaluations")
    args = parser.parse_args()
    protocol = json.loads(args.protocol.read_text(encoding="utf-8"))
    data = json.loads(args.reference.read_text(encoding="utf-8"))
    require(data["protocol_id"] == protocol["protocol_id"], "Reference/protocol ID mismatch")
    require(data["provenance_sha256"]["protocol"] == sha256_file(args.protocol), "Frozen reference/protocol hash mismatch")
    references = load_reference(data)
    require(len({p.resolve() for p in args.run_directories}) == len(args.run_directories), "Duplicate run directory")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    output = args.output_dir / stamp
    output.mkdir(parents=True, exist_ok=False)
    manifest = {"evaluation_id": stamp, "status": "running", "reference_status": data["status"],
                "reference_sha256": sha256_file(args.reference), "protocol_sha256": sha256_file(args.protocol),
                "accuracy_scope": "exploratory_conditional_on_reviewed_intervals_and_guarded_domain",
                "limitations": protocol["limitations"], "runs": []}
    snapshot = output / "source"
    snapshot.mkdir()
    for path in [Path(__file__), Path(__file__).with_name("audit_results.py"),
                 Path(__file__).with_name("events.py"), Path(__file__).with_name("fetch_model.py"),
                 Path(__file__).with_name("build_reference.py"), args.reference, args.protocol]:
        shutil.copyfile(path, snapshot / path.name)
    manifest["source_sha256"] = {p.name: sha256_file(p) for p in snapshot.iterdir()}
    print(f"EVALUATION_DIRECTORY={output}", flush=True)
    try:
        records = {name: [] for name in ("metrics", "details", "exclusions", "eligibility")}
        conditions, compatibility = set(), {}
        for run in args.run_directories:
            result = evaluate_run(run, references, protocol)
            signature = inference_signature(run)
            register_compatibility(compatibility, {r["clip_id"] for r in result["eligibility"]}, signature)
            for item in result["eligibility"]:
                key = (item["run_id"], item["condition"], item.get("side"))
                require(key not in conditions, "Repeated run/condition/side")
                conditions.add(key)
            manifest["runs"].append({"run_id": result["audit"]["run_id"], "audit": result["audit"],
                                     "inference_signature": signature, "input_sha256": result["input_sha256"]})
            for name in records:
                records[name].extend(result[name])
        for name in ("metrics", "details", "exclusions"):
            if records[name]:
                write_csv(output / f"{name}.csv", records[name])
        (output / "eligibility.json").write_text(json.dumps(records["eligibility"], indent=2) + "\n", encoding="utf-8")
        primary = [r for r in records["metrics"] if r["primary"] and r["side"] == "both"]
        (output / "primary_results.json").write_text(json.dumps(primary, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        manifest["status"] = "complete"
        manifest["evaluated_conditions"] = len(primary)
        manifest["not_evaluated_conditions"] = sum(r["status"] == "not_evaluated_no_reviewed_reference"
                                                   for r in records["eligibility"])
        manifest["output_sha256"] = {p.name: sha256_file(p) for p in output.iterdir() if p.is_file()}
        print(json.dumps({"evaluated_conditions": len(primary), "not_evaluated_conditions": manifest["not_evaluated_conditions"]}))
    except BaseException as error:
        manifest["status"] = "failed"
        manifest["error_type"] = type(error).__name__
        raise
    finally:
        (output / "manifest.json").write_text(json.dumps(manifest, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
