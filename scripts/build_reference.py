import argparse
import copy
from fractions import Fraction
import json
from pathlib import Path

from fetch_model import sha256_file


ROOT = Path(__file__).resolve().parents[1]


def build_reference(ai, review, protocol):
    if ai["clip_id"] != review["clip_id"] or ai["source"]["sha256"] != review["source_sha256"]:
        raise ValueError("Annotation and human review refer to different sources")
    if not review["pending"]["original_ai_positive_events_human_reviewed"]:
        raise ValueError("Human confirmation of original candidates is required")
    observations = {r["window_id"]: r for r in review["observations"]}
    if set(observations) != {f"U{i:02d}" for i in range(1, 9)}:
        raise ValueError("This reference recipe requires the eight recorded review decisions")
    if observations["U02"]["event_presence"] != "absent_per_reviewer":
        raise ValueError("U02 decision changed; update the reference recipe explicitly")
    if observations["U03"]["reported_first_crossing_frame"] != 1095:
        raise ValueError("U03 decision changed; update the reference recipe explicitly")
    if protocol["protocol_id"] != "interval_evaluation_v1":
        raise ValueError("Unsupported reference resolution protocol")
    events = [{"id": r["id"], "side": r["side"], "start_frame": r["start_frame"],
               "end_frame": r["end_frame"], "provenance": "ai_candidate_confirmed_by_reviewer",
               "timing_status": "visually_selected_uncertainty_interval", "note": r["note"]}
              for r in ai["events"]]
    events.append({"id": "E20", "side": "left", "start_frame": 1092, "end_frame": 1095,
                   "provenance": "human_report_U03",
                   "timing_status": "provisional_preview_resolution_not_verified_last_below",
                   "note": "User reports crossing from shown frame1095; frame1092 is the preceding preview. This is not a verified full-rate bracket. Guarded evaluation may exclude this event."})
    exclusions = []
    for row in ai["uncertain_windows"]:
        if row["id"] in {"U02", "U03"}:
            continue
        exclusions.append({"id": row["id"], "side": row["side"],
                           "start_frame": row["start_frame"], "end_frame": row["end_frame"],
                           "reason": protocol["reference_resolution"][row["id"]]})
    source = copy.deepcopy(ai["source"])
    rate = Fraction(source["frame_rate"])
    for row in events + exclusions:
        if not source["analysis_first_frame"] <= row["start_frame"] <= row["end_frame"] <= source["analysis_last_frame"]:
            raise ValueError("Reference interval outside the analysis window")
        row["start_time_fraction_seconds"] = str(Fraction(row["start_frame"]) / rate)
        row["end_time_fraction_seconds"] = str(Fraction(row["end_frame"]) / rate)
    return {
        "reference_id": "jazz_d01_reviewed_intervals_v1",
        "status": "exploratory_user_reviewed_ai_assisted_reference",
        "method_description_ru": review["reviewer_confirmation"]["method_description_ru"],
        "independent_blinded_annotation": False,
        "full_rate_timing_verified": False,
        "completeness_independently_validated": False,
        "protocol_id": protocol["protocol_id"],
        "clips": [{"clip_id": ai["clip_id"], "source": source,
                   "events": sorted(events, key=lambda r: (r["start_frame"], r["id"])),
                   "exclusions": exclusions}],
        "limitations": protocol["limitations"],
    }


def main():
    parser = argparse.ArgumentParser(description="Freeze the recorded human-reviewed reference without changing original annotations.")
    parser.add_argument("--ai", type=Path, default=ROOT / "annotations/jazz_d01_ai_v1.json")
    parser.add_argument("--review", type=Path, default=ROOT / "annotations/jazz_d01_human_review_v1.json")
    parser.add_argument("--protocol", type=Path, default=ROOT / "configs/evaluation_protocol.json")
    parser.add_argument("--output", type=Path, default=ROOT / "annotations/reference_v1.json")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Reference already exists; choose a new version rather than overwrite")
    ai, review, protocol = [json.loads(p.read_text(encoding="utf-8"))
                            for p in (args.ai, args.review, args.protocol)]
    if sha256_file(args.ai) != review["ai_annotation"]["sha256"]:
        raise ValueError("Original AI annotation hash differs from the reviewed version")
    reference = build_reference(ai, review, protocol)
    reference["provenance_sha256"] = {"ai_annotation": sha256_file(args.ai),
                                       "human_review": sha256_file(args.review),
                                       "protocol": sha256_file(args.protocol),
                                       "builder": sha256_file(Path(__file__))}
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(reference, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")
    print(f"Saved {args.output}: 20 reference candidates, 6 conservative exclusion windows; not all candidates are eligible after guards.")


if __name__ == "__main__":
    main()
