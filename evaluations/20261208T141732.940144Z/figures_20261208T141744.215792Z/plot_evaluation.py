import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import statistics

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from evaluate_events import register_compatibility
from fetch_model import sha256_file


METRICS = ("precision", "recall", "f1", "tp", "fp", "fn",
           "mean_min_abs_error_ms", "mean_max_abs_error_ms")


def summarize_phases(records):
    groups, seen = {}, set()
    for row in records:
        if row["side"] != "both":
            continue
        key = (row["clip_id"], int(row["factor"]), float(row["tolerance_seconds"]))
        phase = int(row["phase"])
        if (*key, phase) in seen:
            raise ValueError("Repeated clip/factor/phase/tolerance; do not pool separate runs as phases")
        if not 0 <= phase < key[1]:
            raise ValueError("Invalid sampling phase")
        seen.add((*key, phase))
        groups.setdefault(key, []).append(row)
    summaries = []
    for (clip_id, factor, tolerance), group in sorted(groups.items()):
        phases = sorted(int(r["phase"]) for r in group)
        if len({r["eligible_references"] for r in group}) != 1:
            raise ValueError("Reference count changes across phases")
        summary = {"clip_id": clip_id, "factor": factor, "input_fps": float(group[0]["input_fps"]),
                   "tolerance_seconds": tolerance, "phase_count": len(phases),
                   "phases": ";".join(map(str, phases)), "all_phases_present": phases == list(range(factor)),
                   "eligible_references": int(group[0]["eligible_references"])}
        for metric in METRICS:
            values = [float(r[metric]) for r in group if r[metric] is not None and r[metric] != ""]
            summary[f"{metric}_defined_phases"] = len(values)
            for name, function in (("min", min), ("median", statistics.median), ("max", max)):
                summary[f"{metric}_{name}"] = function(values) if values else None
        summaries.append(summary)
    return summaries


def numbers(rows, key):
    return [float("nan") if r[key] is None else r[key] for r in rows]


def make_plots(summaries, records, primary, output):
    for clip in sorted({r["clip_id"] for r in summaries}):
        group = sorted([r for r in summaries if r["clip_id"] == clip and r["tolerance_seconds"] == primary],
                       key=lambda r: r["input_fps"])
        if not group:
            continue
        xs = [r["input_fps"] for r in group]
        fig, axes = plt.subplots(1, 2, figsize=(12, 4.6), layout="constrained")
        for metric, color in (("precision", "#2374ab"), ("recall", "#d97925"), ("f1", "#278462")):
            axes[0].plot(xs, numbers(group, f"{metric}_median"), "o-", color=color, label=metric.capitalize())
            axes[0].fill_between(xs, numbers(group, f"{metric}_min"), numbers(group, f"{metric}_max"),
                                 color=color, alpha=0.12)
        axes[0].set(ylabel="Score", ylim=(0, 1.05), title="Median and min-max across sampling phases")
        axes[0].legend(loc="lower right")
        primary_rows = [r for r in records if r["clip_id"] == clip and r["side"] == "both"
                        and float(r["tolerance_seconds"]) == primary]
        for row in primary_rows:
            lo, hi = row["mean_min_abs_error_ms"], row["mean_max_abs_error_ms"]
            if lo not in (None, "") and hi not in (None, ""):
                axes[1].plot([float(row["input_fps"])] * 2, [float(lo), float(hi)],
                             "o-", color="#65748b", alpha=0.45, markersize=3)
        for metric, color, label in (("mean_min_abs_error_ms", "#2374ab", "Median of lower bounds"),
                                      ("mean_max_abs_error_ms", "#d97925", "Median of upper bounds")):
            axes[1].plot(xs, numbers(group, f"{metric}_median"), "o-", color=color, label=label)
        axes[1].set(ylabel="Mean absolute timing error bounds (ms)", ylim=(0, None),
                    title="Matched events only; grey segments = individual phases")
        axes[1].legend(loc="upper left", fontsize=8)
        for ax in axes:
            ax.set(xlabel="Input frame rate (FPS)", xticks=xs)
            ax.set_xticklabels([f"{x:.2f}" for x in xs], rotation=35)
            ax.grid(alpha=0.2)
        counts = ", ".join(f"{r['input_fps']:.2f}: {r['phase_count']}" for r in group)
        fig.suptitle(f"{clip} | tolerance {primary * 1000:g} ms | {group[0]['eligible_references']} eligible events\n"
                     f"Phases per FPS: {counts}\nDescriptive within-clip ranges, not confidence intervals", fontsize=10)
        for extension in ("png", "svg"):
            fig.savefig(output / f"{clip}_primary.{extension}", dpi=180)
        plt.close(fig)

        fig, ax = plt.subplots(figsize=(7, 4.6), layout="constrained")
        for tolerance in sorted({r["tolerance_seconds"] for r in summaries if r["clip_id"] == clip}):
            subset = sorted([r for r in summaries if r["clip_id"] == clip
                             and r["tolerance_seconds"] == tolerance], key=lambda r: r["input_fps"])
            sx = [r["input_fps"] for r in subset]
            line, = ax.plot(sx, numbers(subset, "f1_median"), "o-", label=f"{tolerance * 1000:g} ms")
            ax.fill_between(sx, numbers(subset, "f1_min"), numbers(subset, "f1_max"),
                            color=line.get_color(), alpha=0.12)
        ax.set(xlabel="Input frame rate (FPS)", ylabel="F1", ylim=(0, 1.05), xticks=xs,
               title=f"{clip} | tolerance sensitivity\nMedian and min-max across phases; fixed evaluation domain")
        ax.set_xticklabels([f"{x:.2f}" for x in xs], rotation=35)
        ax.grid(alpha=0.2)
        ax.legend(title="Matching tolerance")
        for extension in ("png", "svg"):
            fig.savefig(output / f"{clip}_tolerances.{extension}", dpi=180)
        plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="Plot evaluated conditions and descriptive within-clip phase ranges.")
    parser.add_argument("evaluation_directory", type=Path)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    source = args.evaluation_directory
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    if manifest["status"] != "complete":
        raise ValueError("Evaluation is incomplete")
    for group, folder in (("output_sha256", source), ("source_sha256", source / "source")):
        for name, digest in manifest[group].items():
            if sha256_file(folder / name) != digest:
                raise ValueError(f"Evaluation hash mismatch: {name}")
    metrics = source / "metrics.csv"
    if not metrics.exists():
        raise ValueError("No evaluated conditions to plot")
    with metrics.open(encoding="utf-8", newline="") as stream:
        records = list(csv.DictReader(stream))
    compatibility = {}
    run_signatures = {r["run_id"]: r.get("inference_signature") for r in manifest["runs"]}
    for run_id in {r["run_id"] for r in records}:
        if not run_signatures.get(run_id):
            raise ValueError("Inference compatibility not recorded; rerun evaluate_events.py")
        register_compatibility(compatibility, {r["clip_id"] for r in records if r["run_id"] == run_id},
                               run_signatures[run_id])
    summaries = summarize_phases(records)
    primary_values = {float(r["tolerance_seconds"]) for r in records if r["primary"] == "True"}
    if len(primary_values) != 1:
        raise ValueError("Expected one primary matching tolerance")
    primary = primary_values.pop()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    output = args.output_dir or source / f"figures_{stamp}"
    output.mkdir(parents=True, exist_ok=False)
    with (output / "phase_summary.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summaries[0]))
        writer.writeheader()
        writer.writerows(summaries)
    make_plots(summaries, records, primary, output)
    shutil.copyfile(Path(__file__), output / "plot_evaluation.py")
    provenance = {"evaluation_id": manifest["evaluation_id"], "status": "complete",
                  "evaluation_manifest_sha256": sha256_file(source / "manifest.json"),
                  "metrics_sha256": sha256_file(metrics),
                  "summary_scope": "Per-clip per-tolerance median/min/max across available sampling phases; not confidence intervals or independent samples",
                  "matplotlib_version": matplotlib.__version__,
                  "output_sha256": {p.name: sha256_file(p) for p in output.iterdir() if p.is_file()}}
    (output / "manifest.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    print(f"FIGURES_DIRECTORY={output}")


if __name__ == "__main__":
    main()
