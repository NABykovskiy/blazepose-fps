import hashlib
import json
from fractions import Fraction
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RATE = Fraction(60000, 1001)

HUMAN_HASHES = {
    "hiphop_d22_review_request_01.json": "3f8d476346d490a841bcef97df2911e8c4a027b3228a132b16e79e66a25decf1",
    "hiphop_d22_review_request_02.json": "5f1be616bf161a48b3ec5b08c04d92ac294a78250d3bd413656355011f479060",
    "hiphop_d22_review_request_03.json": "22c5238acbe9ac46609554702b689acb50a99d5104f21810a4b97d049b391981",
    "hiphop_d22_review_request_04.json": "00e769523816d7cb5973fce77c3f39898667d072decd4bb1bf5468742734157a",
    "hiphop_d22_review_request_05.json": "8f0e928194eeac6914849f83221851a9ea922ca17e30664efbf43cb9259ea42e",
    "hiphop_d22_review_request_06.json": "102402a8467e0bb26b61f5738e4ec0ed4cc817e825a33fea87d3cbde83e617fc",
}

D22_SOURCES = {
    "hiphop_d22": {
        "filename": "gMH_sFM_c01_d22_mMH3_ch04.mp4",
        "size_bytes": 61027514,
        "sha256": "2590736627aac52ad0a7d52beff8b2a019051b9fccd6a8abc7edfb5cbf324827",
        "frame_rate": "60000/1001",
        "frame_indices_zero_based": True,
        "time_origin": "first_original_video_frame",
        "time_formula_seconds": "frame_index * 1001 / 60000",
        "analysis_start_seconds": "6",
        "analysis_end_seconds_exclusive": "30",
        "analysis_first_frame": 360,
        "analysis_last_frame": 1798,
    },
    "hiphop_d23": {
        "filename": "gMH_sFM_c01_d23_mMH3_ch11.mp4",
        "size_bytes": 63536799,
        "sha256": "de6a2652b6290d2be9de275df2c2d325e7c473d202fba00cac5e6b21f53305d4",
        "frame_rate": "60000/1001",
        "frame_indices_zero_based": True,
        "time_origin": "first_original_video_frame",
        "time_formula_seconds": "frame_index * 1001 / 60000",
        "analysis_start_seconds": "10",
        "analysis_end_seconds_exclusive": "34",
        "analysis_first_frame": 600,
        "analysis_last_frame": 2037,
    },
}

# (id, side, start, end, provenance, timing_status, note)
D22_EVENTS = [
    ("H22-01", "left", 475, 476, "human_reported_adjacent_frame_bracket",
     "exact_bracket_reported_by_human", "Frames 468-475 below, 476-486 above; reported last-below 475."),
    ("H22-02", "right", 479, 480, "human_reported_adjacent_frame_bracket",
     "exact_bracket_reported_by_human", "Right below through 479, above from 480; downward return later not an upward event."),
    ("H22-03", "right", 512, 513, "human_reported_adjacent_frame_bracket",
     "exact_bracket_reported_by_human", "Human reported 512 as the last frame with the wrist below its shoulder."),
    ("H22-04", "right", 543, 544, "human_reported_adjacent_frame_bracket",
     "exact_bracket_reported_by_human", "Human reported 543 as the last below frame."),
    ("H22-05", "left", 545, 546, "human_reported_adjacent_frame_bracket",
     "exact_bracket_reported_by_human", "Human reported 545 as the last below frame."),
    ("H22-06", "left", 572, 576, "human_reported_approximate_equality_onset",
     "approximate_onset_not_verified_last_below",
     "Human reports equality from about 576 without an above crossing; AI saw a below state at 572. Not an exact adjacent bracket."),
    ("H22-07", "right", 572, 579, "human_reported_approximate_equality_onset",
     "approximate_onset_not_verified_last_below",
     "Human reports equality from about 577; conservative window kept because equality onset is approximate."),
    ("H22-08", "right", 638, 639, "human_confirmed_adjacent_frame_bracket",
     "exact_bracket_confirmed_by_human", "Joint explicit confirmation that the next frame shows the wrist at its shoulder or above."),
    ("H22-09", "left", 640, 641, "human_confirmed_adjacent_frame_bracket",
     "exact_bracket_confirmed_by_human", "Joint explicit confirmation that the next frame shows the wrist at its shoulder or above."),
    ("H22-10", "left", 670, 671, "human_confirmed_adjacent_frame_bracket",
     "exact_bracket_confirmed_by_human", "Joint explicit confirmation that the next frame shows the wrist at its shoulder or above."),
    ("H22-11", "right", 672, 673, "human_confirmed_adjacent_frame_bracket",
     "exact_bracket_confirmed_by_human", "Joint explicit confirmation that the next frame shows the wrist at its shoulder or above."),
    ("H22-12", "left", 701, 702, "human_confirmed_adjacent_frame_bracket",
     "exact_bracket_confirmed_by_human", "Joint explicit confirmation that the next frame shows the wrist at its shoulder or above."),
    ("H22-13", "right", 703, 704, "human_confirmed_adjacent_frame_bracket",
     "exact_bracket_confirmed_by_human", "Joint explicit confirmation that the next frame shows the wrist at its shoulder or above."),
    ("H22-14", "right", 731, 734, "human_reported_last_below_with_ai_endpoint",
     "first_at_or_above_not_confirmed",
     "Human reported 731 as the last below frame; the qualifying endpoint 734 is an AI visual judgment, not human-confirmed."),
    ("H22-15", "left", 732, 734, "human_reported_last_below_with_ai_endpoint",
     "first_at_or_above_not_confirmed",
     "Human reported 732 as the last below frame; the qualifying endpoint 734 is an AI visual judgment, not human-confirmed."),
    ("A22-01", "left", 862, 868, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Bent left wrist rises across the chest during the crossed-arm movement."),
    ("A22-02", "right", 870, 877, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises near the face after the crossed-arm opening."),
    ("A22-03", "right", 894, 900, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Separate rise across the face after a visible below interval; not a continuation of the earlier hold."),
    ("A22-04", "left", 898, 902, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist rises across the chest toward the face."),
    ("A22-05", "right", 923, 926, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises into the bilateral high hold."),
    ("A22-06", "left", 926, 930, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist follows into the bilateral high hold."),
    ("A22-07", "right", 964, 970, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises after the turn back toward the camera."),
    ("A22-08", "left", 978, 1001, "ai_visibility_limited_transition",
     "broad_bracket_onset_visibility_limited",
     "Below at the early endpoint and above at the late endpoint; the crossing itself is not cleanly visible, so the bracket is broad."),
    ("A22-09", "right", 1002, 1006, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises beside the head."),
    ("A22-10", "right", 1034, 1038, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist leads the rising pair."),
    ("A22-11", "left", 1034, 1041, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist reaches its shoulder level slightly later in the same rise."),
    ("A22-12", "right", 1067, 1071, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises in the next bilateral raise."),
    ("A22-13", "left", 1067, 1073, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist follows into the same high hold."),
    ("A22-14", "right", 1133, 1140, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises toward the face while the left stays low."),
    ("A22-15", "left", 1162, 1168, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist rises into the bilateral raise."),
    ("A22-16", "right", 1162, 1168, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises into the same bilateral raise."),
    ("A22-17", "left", 1199, 1203, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist reaches its shoulder level; the raised fingers are not used as evidence."),
    ("A22-18", "left", 1338, 1344, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist rises while the right side stays ambiguous."),
    ("A22-19", "right", 1367, 1371, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises into another hold."),
    ("A22-20", "right", 1413, 1417, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises overhead."),
    ("A22-21", "left", 1413, 1417, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist rises overhead in the same motion."),
    ("A22-22", "right", 1482, 1486, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises clearly in front toward overhead."),
    ("A22-23", "left", 1482, 1486, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist rises clearly in front toward overhead."),
    ("A22-24", "right", 1556, 1560, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises while the left stays lower across the chest."),
    ("A22-25", "left", 1613, 1623, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist reaches its own lowered shoulder; the opposite shoulder is not the reference."),
    ("A22-26", "right", 1617, 1623, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises in the same overhead movement."),
    ("A22-27", "right", 1650, 1656, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Crossed right arm approaches and reaches its own shoulder level."),
    ("A22-28", "right", 1674, 1678, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises into a high hold; the left stays below."),
    ("A22-29", "right", 1726, 1738, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Torso lean contributes to the extended right wrist crossing its own shoulder height."),
    ("A22-30", "right", 1776, 1782, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Outstretched right wrist crosses its own shoulder height during the final movement."),
]

D22_EXCLUSIONS = [
    ("U22-01", "right", 608, 613,
     "Human reported an unresolved equality/below state at 609-611; conservative AI envelope retained."),
    ("U22-02", "left", 948, 963, "Turn away from the camera hides wrists and relative shoulder height."),
    ("U22-02R", "right", 948, 963, "Turn away from the camera hides wrists and relative shoulder height."),
    ("U22-03", "left", 1246, 1258, "Left wrist passes behind the torso or hip; inferred choreography is not a negative label."),
    ("U22-04", "right", 1276, 1300, "Outstretched wrist close to the covered shoulder joint; equality cannot be decided."),
    ("U22-05", "right", 1309, 1329, "Right wrist hidden behind the torso during part of the interval."),
    ("U22-06", "right", 1338, 1348, "Raised fingers visible but wrist near its own shoulder; event presence unresolved."),
    ("U22-07", "left", 1391, 1399, "Left wrist briefly passes behind the torso or hip."),
    ("U22-08", "left", 1448, 1456, "Left wrist passes behind the shoulder during the rise; crossing not directly visible."),
    ("U22-09", "right", 1448, 1456, "Right wrist passes behind the shoulder during the rise; crossing not directly visible."),
    ("U22-10", "left", 1526, 1534, "Fingers above shoulder level while wrist equality remains indistinguishable from slightly below."),
    ("U22-11", "right", 1526, 1534, "Fingers above shoulder level while wrist equality remains indistinguishable from slightly below."),
    ("U22-12", "left", 1576, 1598, "Body turn hides the left wrist or its shoulder reference."),
    ("U22-13", "right", 1576, 1598, "Body turn hides the right wrist or its shoulder reference."),
    ("U22-14", "left", 1772, 1786, "Extended left wrist remains near its shoulder height during the final movement."),
]

D23_EVENTS = [
    ("A23-01", "right", 605, 608, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Screen-left wrist rises from below to visibly above its shoulder at the analysis start."),
    ("A23-02", "left", 606, 609, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Screen-right wrist follows in the same opening raise."),
    ("A23-03", "right", 737, 741, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises through shoulder level during the second bilateral raise."),
    ("A23-04", "left", 738, 742, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left cuff reaches shoulder level slightly later in the same motion."),
    ("A23-05", "right", 1277, 1282, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist rises rapidly during the turn; motion blur prevents exact timing."),
    ("A23-06", "left", 1277, 1282, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist is visible rising to shoulder height before the turning overlap."),
    ("A23-07", "left", 1438, 1444, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist progresses from below to at/above its shoulder during a bilateral raise."),
    ("A23-08", "right", 1439, 1446, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist reaches its shoulder after a clearly lower approach."),
    ("A23-09", "right", 1500, 1506, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist leads another bilateral raise."),
    ("A23-10", "left", 1508, 1515, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist reaches its own shoulder level as the arms extend forward."),
    ("A23-11", "left", 1646, 1649, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Left wrist rises toward the chin and reaches above its shoulder height."),
    ("A23-12", "right", 1649, 1653, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Right wrist follows the left upward."),
    ("A23-13", "left", 1880, 1884, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "During the lateral lean the left wrist reaches its lowered same-side shoulder."),
    ("A23-14", "right", 1989, 1994, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Back-facing right wrist extends upward and reaches its own shoulder height."),
    ("A23-15", "left", 2023, 2029, "ai_visual_candidate_not_human_confirmed",
     "conservative_ai_bracket", "Forward-raising far arm identified as anatomical left reaches its shoulder and continues high to the analysis end."),
]

D23_EXCLUSIONS = [
    ("U23-01", "left", 768, 810, "Left wrist passes behind the torso or hip and cannot be followed reliably."),
    ("U23-02", "right", 903, 912, "Wrist versus covered shoulder joint cannot be decided; fingers are higher than the wrist."),
    ("U23-03", "left", 1282, 1285, "Left wrist overlaps or is obscured during the turn after the visible raise."),
    ("U23-04", "right", 1291, 1298, "Right wrist obscured by the head or torso without an observed below reset."),
    ("U23-05", "right", 1548, 1552, "Forward right wrist close to its covered shoulder joint; event presence unresolved."),
    ("U23-06", "left", 1710, 1714, "Left wrist approaches its shoulder band but below versus equality is indistinguishable."),
    ("U23-07", "left", 1750, 1754, "Left wrist close to and mostly below its shoulder while the elbow is lifted."),
    ("U23-08", "left", 1809, 1813, "Left wrist near its own shoulder during the lateral extension; crossing unresolved."),
    ("U23-09", "right", 1949, 1967, "Far right wrist hidden while turning; later low reappearance does not prove an absent crossing."),
]


def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def event_row(clip_id, rate, row):
    event_id, side, start, end, provenance, timing_status, note = row
    return {
        "id": event_id, "side": side,
        "start_frame": start, "end_frame": end,
        "provenance": provenance,
        "timing_status": timing_status,
        "note": note,
        "start_time_fraction_seconds": str(Fraction(start) / rate),
        "end_time_fraction_seconds": str(Fraction(end) / rate),
    }


def exclusion_row(clip_id, rate, row):
    exclusion_id, side, start, end, reason = row
    return {
        "id": exclusion_id, "side": side,
        "start_frame": start, "end_frame": end,
        "reason": reason,
        "start_time_fraction_seconds": str(Fraction(start) / rate),
        "end_time_fraction_seconds": str(Fraction(end) / rate),
    }


def main():
    protocol_path = ROOT / "configs/evaluation_protocol.json"
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    for name, digest in HUMAN_HASHES.items():
        actual = sha256_file(ROOT / "annotations" / name)
        if actual != digest:
            raise ValueError(f"Human record changed since review: {name}")
    annotation_hashes = {
        "annotations/hiphop_d22_ai_early_v2.json":
            "dd7cf740dbe726f2ad974d196d2a975f85cd20490e0be1f28b3e537bc5f605be",
        "annotations/hiphop_d22_ai_late_v2.json":
            "eb0ac9acf4bf1e24bcd53ed31faec448edc28edc1f8ebd252ca82136996ee6b7",
        "annotations/hiphop_d23_ai_review_v2.json":
            "5618ed921466d8b06023a07dbe3b9938b5f8231437bbfcda8510b419e9e27024",
    }
    for name, digest in annotation_hashes.items():
        if sha256_file(ROOT / name) != digest:
            raise ValueError(f"AI annotation changed since review: {name}")
    clips = []
    for clip_id, rows, masks in (("hiphop_d22", D22_EVENTS, D22_EXCLUSIONS),
                                 ("hiphop_d23", D23_EVENTS, D23_EXCLUSIONS)):
        source = D22_SOURCES[clip_id]
        rate = Fraction(source["frame_rate"])
        start = Fraction(source["analysis_start_seconds"])
        end = Fraction(source["analysis_end_seconds_exclusive"])
        events = sorted((event_row(clip_id, rate, r) for r in rows),
                        key=lambda r: (Fraction(r["start_frame"]) / rate, r["id"]))
        exclusions = [exclusion_row(clip_id, rate, r) for r in masks]
        ids = [r["id"] for r in events + exclusions]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Duplicate annotation id in {clip_id}")
        for row in events + exclusions:
            a = Fraction(row["start_frame"]) / rate
            b = Fraction(row["end_frame"]) / rate
            if not (start <= a <= b < end):
                raise ValueError(f"{row['id']} outside the analysis window")
            if not (source["analysis_first_frame"] <= row["start_frame"]
                    <= row["end_frame"] <= source["analysis_last_frame"]):
                raise ValueError(f"{row['id']} outside the source frame range")
        for side in ("left", "right"):
            side_events = [r for r in events if r["side"] == side]
            for previous, following in zip(side_events, side_events[1:]):
                if not previous["end_frame"] < following["start_frame"]:
                    raise ValueError(f"Overlapping same-side references: {previous['id']} {following['id']}")
        clips.append({"clip_id": clip_id, "source": source,
                      "events": events, "exclusions": exclusions})

    reference = {
        "reference_id": "hiphop_d22_d23_mixed_provenance_v1",
        "status": "exploratory_mixed_human_and_ai_assisted_reference",
        "method_description_ru": "Часть отметок подтверждена автором в запросах 01-06 (включая явные границы соседних кадров для шести событий); остальные интервалы - консервативные визуальные кандидаты ИИ без ручного подтверждения. Неразличимые участки исключены. Это не независимая слепая разметка.",
        "independent_blinded_annotation": False,
        "full_rate_timing_verified": False,
        "completeness_independently_validated": False,
        "protocol_id": protocol["protocol_id"],
        "clips": clips,
        "limitations": protocol["limitations"] + [
            "Most hip-hop intervals are AI visual candidates; only 13 d22 events include direct human statements and absolute timing brackets are partially uncertain.",
            "The d23 clip has no human-reviewed events; its whole event set is AI-only and provisional.",
            "Events near exclusion windows are removed by the fixed guard; hip-hop metrics are conditional on the retained subset.",
        ],
        "provenance_sha256": {
            "protocol": sha256_file(protocol_path),
            "human_records": {name: HUMAN_HASHES[name] for name in sorted(HUMAN_HASHES)},
            "ai_annotations": {name: annotation_hashes[name] for name in sorted(annotation_hashes)},
            "builder": sha256_file(Path(__file__)),
        },
    }
    output = ROOT / "annotations/hiphop_reference_v1.json"
    if output.exists():
        raise SystemExit("Reference already exists; choose a new version")
    with output.open("x", encoding="utf-8") as stream:
        json.dump(reference, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")
    print(f"Saved {output}: {len(D22_EVENTS)} d22 events, {len(D22_EXCLUSIONS)} d22 masks, "
          f"{len(D23_EVENTS)} d23 events, {len(D23_EXCLUSIONS)} d23 masks")


if __name__ == "__main__":
    main()
