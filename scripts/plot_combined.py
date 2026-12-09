import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import statistics

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


ROOT = Path(__file__).resolve().parents[1]
CLIPS = (
    ("jazz_d01", "Street Jazz", "evaluations/20261208T141732.940144Z", "#2374ab"),
    ("hiphop_d22", "Hip-Hop d22", "evaluations/20261209T072207.297512Z", "#d97925"),
    ("hiphop_d23", "Hip-Hop d23", "evaluations/20261209T072207.297512Z", "#278462"),
)


def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def summarize(clip_id, source, rows):
    groups = {}
    for row in rows:
        if row["clip_id"] != clip_id or row["side"] != "both":
            continue
        key = (int(row["factor"]), float(row["tolerance_seconds"]))
        groups.setdefault(key, []).append(row)
    summaries = []
    for (factor, tolerance), group in sorted(groups.items()):
        f1 = [float(r["f1"]) for r in group if r["f1"]]
        lo = [float(r["mean_min_abs_error_ms"]) for r in group if r["mean_min_abs_error_ms"]]
        hi = [float(r["mean_max_abs_error_ms"]) for r in group if r["mean_max_abs_error_ms"]]
        if len({r["eligible_references"] for r in group}) != 1:
            raise ValueError(f"Reference count changes across phases for {clip_id} k={factor}")
        if len({r["primary"] for r in group}) != 1:
            raise ValueError(f"Primary flag inconsistent for {clip_id} k={factor}")
        summaries.append({
            "clip_id": clip_id,
            "source_evaluation": source,
            "factor": factor,
            "input_fps": float(group[0]["input_fps"]),
            "input_fps_fraction": group[0]["input_fps_fraction"],
            "tolerance_seconds": tolerance,
            "primary": group[0]["primary"] == "True",
            "phase_count": len(group),
            "eligible_references": int(group[0]["eligible_references"]),
            "f1_median": statistics.median(f1) if f1 else None,
            "f1_min": min(f1) if f1 else None,
            "f1_max": max(f1) if f1 else None,
            "mean_min_abs_error_ms_median": statistics.median(lo) if lo else None,
            "mean_max_abs_error_ms_median": statistics.median(hi) if hi else None,
        })
    return summaries


def main():
    parser = argparse.ArgumentParser(description="Combine per-clip FPS results into one table and figure.")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    cache, summaries, sources = {}, [], {}
    for clip_id, label, source, _ in CLIPS:
        if source not in cache:
            path = ROOT / source / "metrics.csv"
            with path.open(encoding="utf-8", newline="") as stream:
                cache[source] = list(csv.DictReader(stream))
            sources[source] = {"metrics_sha256": sha256_file(path),
                               "manifest_sha256": sha256_file(ROOT / source / "manifest.json")}
        summaries.extend(summarize(clip_id, source, cache[source]))
    if not summaries:
        raise ValueError("No evaluated conditions found")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    output = args.output_dir or ROOT / "evaluations" / f"combined_{stamp}"
    output.mkdir(parents=True, exist_ok=False)
    fields = list(summaries[0])
    with (output / "combined_summary.csv").open("x", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(summaries)

    tolerances = sorted({r["tolerance_seconds"] for r in summaries})
    primary_values = {r["tolerance_seconds"] for r in summaries if r["primary"]}
    if len(primary_values) != 1:
        raise ValueError("Expected exactly one primary matching tolerance")
    primary = primary_values.pop()
    sensitivity_values = [t for t in tolerances if t != primary]
    if not sensitivity_values:
        raise ValueError("Expected a sensitivity tolerance for the second panel")
    sensitivity = min(sensitivity_values)
    fig, axes = plt.subplots(1, 2, figsize=(12.4, 4.8), layout="constrained", sharey=True)
    for ax, tolerance, title in ((axes[0], primary, f"Matching tolerance {primary * 1000:g} ms (primary)"),
                                 (axes[1], sensitivity, f"Matching tolerance {sensitivity * 1000:g} ms")):
        for clip_id, label, source, color in CLIPS:
            group = sorted([r for r in summaries
                            if r["clip_id"] == clip_id and r["tolerance_seconds"] == tolerance],
                           key=lambda r: r["input_fps"])
            if not group:
                continue
            xs = [r["input_fps"] for r in group]
            medians = [r["f1_median"] if r["f1_median"] is not None else float("nan") for r in group]
            ax.plot(xs, medians, "o-", color=color, label=label)
            if any(r["f1_min"] != r["f1_max"] for r in group):
                ax.fill_between(xs, [r["f1_min"] for r in group], [r["f1_max"] for r in group],
                                color=color, alpha=0.12)
        ax.set(xlabel="Input frame rate (FPS)", xlim=(3.5, 63), ylim=(0, 1.05),
               title=title, xticks=[5.0, 9.99, 14.99, 19.98, 29.97, 59.94])
        ax.set_xticklabels(["5.00", "9.99", "14.99", "19.98", "29.97", "59.94"], rotation=35)
        ax.grid(alpha=0.2)
    axes[0].set_ylabel("F1 score")
    axes[0].legend(loc="lower right")
    fig.suptitle("F1 against input frame rate, three dance clips\n"
                 "Street Jazz: median and min-max across sampling phases; hip-hop: single phase 0, "
                 "mostly AI-assisted provisional reference\nDescriptive within-clip results, not confidence intervals",
                 fontsize=10)
    for extension in ("png", "svg"):
        fig.savefig(output / f"combined_f1.{extension}", dpi=180)
    plt.close(fig)

    shutil.copyfile(Path(__file__), output / "plot_combined.py")
    manifest = {
        "created_utc": stamp,
        "scope": "Three-clip descriptive comparison; jazz phase medians, hip-hop single phase",
        "caveat": "Hip-hop reference is mixed-provenance and most hip-hop intervals are AI visual candidates, not human-confirmed labels.",
        "inputs": sources,
        "tolerances_seconds": tolerances,
        "primary_tolerance_seconds": primary,
        "sensitivity_tolerance_seconds": sensitivity,
        "output_sha256": {p.name: sha256_file(p) for p in output.iterdir() if p.is_file()},
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"COMBINED_DIRECTORY={output}")


if __name__ == "__main__":
    main()
