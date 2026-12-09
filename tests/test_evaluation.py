"""Offline evaluator/reference tests; all run inputs are synthetic or mocked."""

import copy
import csv
from fractions import Fraction
from itertools import combinations, combinations_with_replacement
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import build_reference as builder
import evaluate_events as evaluator


RATE = Fraction(60000, 1001)
GUARD = Fraction(1, 5)
TIME_ASSIGNMENT = "first_retained_frame_at_or_above_shoulder"


def interval(identifier, start, end=None, side="left"):
    return {"id": identifier, "side": side, "start": Fraction(start),
            "end": Fraction(start if end is None else end)}


def prediction(time):
    return {"time": Fraction(time)}


def frame_interval(identifier, start, end, side="left", rate=RATE):
    return interval(identifier, Fraction(start) / rate, Fraction(end) / rate, side)


def frame_row(identifier, start, end=None, side="left", rate=Fraction(10)):
    end = start if end is None else end
    return {"id": identifier, "side": side, "start_frame": start, "end_frame": end,
            "start_time_fraction_seconds": str(Fraction(start) / rate),
            "end_time_fraction_seconds": str(Fraction(end) / rate)}


def reference_data():
    return {"clips": [{
        "clip_id": "reviewed", "source": {
            "sha256": "a" * 64, "frame_rate": "10",
            "analysis_start_seconds": "0", "analysis_end_seconds_exclusive": "10"},
        "events": [frame_row("L2", 40), frame_row("R1", 50, side="right"),
                   frame_row("L1", 20, 22), frame_row("R2", 80, side="right"),
                   frame_row("L_masked", 50)],
        "exclusions": [frame_row("U1", 49, 51)],
    }]}


def builder_inputs():
    windows = [("U01", "left", 790, 969), ("U02", "right", 808, 969),
               ("U03", "left", 1078, 1102), ("U04", "left", 1103, 1127),
               ("U05", "right", 1103, 1127), ("U06", "right", 1447, 1457),
               ("U07", "left", 1572, 1583), ("U08", "left", 1690, 1721)]
    ai = {"clip_id": "synthetic_review", "source": {
        "sha256": "a" * 64, "frame_rate": str(RATE),
        "analysis_start_seconds": "12", "analysis_end_seconds_exclusive": "32",
        "analysis_first_frame": 720, "analysis_last_frame": 1918},
        "events": [{"id": "E12", "side": "right", "start_frame": 1432,
                    "end_frame": 1435, "note": "Synthetic candidate"},
                   {"id": "E01", "side": "left", "start_frame": 725,
                    "end_frame": 730, "note": "Synthetic boundary candidate"}],
        "uncertain_windows": [{"id": name, "side": side, "start_frame": start,
                               "end_frame": end} for name, side, start, end in windows]}
    observations = [{"window_id": f"U{i:02d}", "event_presence": "unresolved"}
                    for i in range(1, 9)]
    observations[1]["event_presence"] = "absent_per_reviewer"
    observations[2]["reported_first_crossing_frame"] = 1095
    review = {"clip_id": ai["clip_id"], "source_sha256": ai["source"]["sha256"],
              "pending": {"original_ai_positive_events_human_reviewed": True},
              "observations": observations,
              "reviewer_confirmation": {"method_description_ru": "Synthetic review"}}
    protocol = {"protocol_id": "interval_evaluation_v1",
                "reference_resolution": {row["window_id"]: "Synthetic resolution"
                                         for row in observations},
                "limitations": ["Synthetic test fixture; not validated truth."]}
    return ai, review, protocol


class IntervalErrorTests(unittest.TestCase):
    def test_closed_interval_distance_and_maximum_error(self):
        reference = interval("E", 2, 4)
        for time, expected in [(1, (1, 3)), (2, (0, 2)),
                               (Fraction(5, 2), (0, Fraction(3, 2))),
                               (3, (0, 1)), (4, (0, 2)), (5, (1, 3))]:
            with self.subTest(time=time):
                actual = evaluator.interval_errors(Fraction(time), reference)
                self.assertEqual(actual, expected)
                self.assertTrue(all(isinstance(value, Fraction) for value in actual))

    def test_point_reference_has_identical_error_bounds(self):
        self.assertEqual(evaluator.interval_errors(Fraction(9, 4), interval("E", 2)),
                         (Fraction(1, 4), Fraction(1, 4)))


class MatchingTests(unittest.TestCase):
    def test_cardinality_precedes_total_distance(self):
        refs = [interval("A", 0), interval("B", 1)]
        preds = [prediction(1), prediction(2)]
        # A single exact match B->P0 costs less, but two matches must win.
        self.assertEqual(evaluator.match_events(refs, preds, Fraction(1)), [(0, 0), (1, 1)])

    def test_minimum_interval_distance_breaks_cardinality_ties(self):
        refs = [interval("A", 0, 2), interval("B", 5, 7)]
        preds = [prediction(t) for t in (-1, 2, 4, 7)]
        self.assertEqual(evaluator.match_events(refs, preds, Fraction(1)), [(0, 1), (1, 3)])

    def test_interval_distance_not_midpoint_distance(self):
        refs = [interval("A", 0, 10)]
        # Both are zero-distance; the earlier index wins, not the midpoint.
        self.assertEqual(evaluator.match_events(refs, [prediction(1), prediction(5)], Fraction(0)),
                         [(0, 0)])

    def test_deterministic_lexicographic_ties(self):
        refs = [interval("A", 0), interval("B", 2)]
        for _ in range(3):
            self.assertEqual(evaluator.match_events(refs, [prediction(1)], Fraction(1)), [(0, 0)])
            self.assertEqual(evaluator.match_events(refs, [prediction(1)] * 3, Fraction(1)),
                             [(0, 0), (1, 1)])

    def test_duplicate_predictions_cannot_reuse_a_reference(self):
        refs, preds = [interval("A", 1)], [prediction(1), prediction(1)]
        pairs = evaluator.match_events(refs, preds, Fraction(0))
        self.assertEqual(pairs, [(0, 0)])
        score = evaluator.score_matches(refs, preds, pairs)
        self.assertEqual((score["tp"], score["fp"], score["fn"]), (1, 1, 0))

    def test_matches_are_chronological_and_one_to_one(self):
        refs = [interval(str(i), i) for i in (1, 4, 7)]
        preds = [prediction(i) for i in (2, 5, 8)]
        self.assertEqual(evaluator.match_events(refs, preds, Fraction(10)),
                         [(0, 0), (1, 1), (2, 2)])

    def test_exact_tolerance_is_inclusive_on_both_sides(self):
        refs = [interval("A", 1, 2)]
        epsilon = Fraction(1, 10**12)
        for time, expected in [(Fraction(4, 5), [(0, 0)]),
                               (Fraction(11, 5), [(0, 0)]),
                               (Fraction(4, 5) - epsilon, []),
                               (Fraction(11, 5) + epsilon, [])]:
            with self.subTest(time=time):
                self.assertEqual(evaluator.match_events(refs, [prediction(time)], GUARD), expected)

    def test_empty_inputs(self):
        for refs, preds in [([], []), ([interval("A", 1)], []), ([], [prediction(1)])]:
            self.assertEqual(evaluator.match_events(refs, preds, Fraction(0)), [])

    def test_invalid_order_overlap_and_tolerance_are_rejected(self):
        cases = [([interval("A", 2), interval("B", 1)], [prediction(1)], Fraction(1)),
                 ([interval("A", 1, 2), interval("B", 2, 3)], [prediction(2)], Fraction(1)),
                 ([interval("A", 1)], [prediction(2), prediction(1)], Fraction(1)),
                 ([], [], Fraction(-1))]
        for refs, preds, tolerance in cases:
            with self.subTest(refs=refs, preds=preds, tolerance=tolerance):
                with self.assertRaises(ValueError):
                    evaluator.match_events(refs, preds, tolerance)

    def test_small_cases_against_exhaustive_chronological_oracle(self):
        refs = [interval("A", 0, 1), interval("B", 3, 4), interval("C", 6, 7)]
        for length in range(4):
            for times in combinations_with_replacement((-1, 0, 2, 3, 5, 8), length):
                preds = [prediction(time) for time in times]
                for tolerance in map(Fraction, (0, 1, 2)):
                    candidates = []
                    for count in range(min(len(refs), len(preds)) + 1):
                        for ri in combinations(range(len(refs)), count):
                            for pi in combinations(range(len(preds)), count):
                                pairs = tuple(zip(ri, pi))
                                distances = [max(refs[i]["start"] - preds[j]["time"],
                                                 Fraction(0), preds[j]["time"] - refs[i]["end"])
                                             for i, j in pairs]
                                if all(distance <= tolerance for distance in distances):
                                    candidates.append((-count, sum(distances, Fraction(0)), pairs))
                    expected = list(min(candidates)[2])
                    with self.subTest(times=times, tolerance=tolerance):
                        self.assertEqual(evaluator.match_events(refs, preds, tolerance), expected)


class DomainTests(unittest.TestCase):
    def test_same_side_masks_are_supplied_separately(self):
        refs = [interval("L", 5), interval("R", 5, side="right")]
        masks = [interval("U", 4, 6)]
        original = copy.deepcopy((refs, masks))
        for side, expected in [("left", []), ("right", ["R"])]:
            with self.subTest(side=side):
                domain, eligible, excluded = evaluator.make_domain(
                    [r for r in refs if r["side"] == side],
                    [r for r in masks if r["side"] == side], Fraction(0), Fraction(10), Fraction(1))
                self.assertEqual([r["id"] for r in eligible], expected)
                self.assertEqual(evaluator.eligible_interval(Fraction(5), Fraction(5), domain),
                                 side == "right")
                self.assertEqual(len(excluded), int(side == "left"))
        self.assertEqual((refs, masks), original)

    def test_censor_closure_is_transitive_and_order_independent(self):
        refs = [interval(f"E{n}", n) for n in (2, 3, 4, 7)]
        for ordered in (refs, list(reversed(refs))):
            domain, eligible, excluded = evaluator.make_domain(
                ordered, [interval("U", 1)], Fraction(0), Fraction(10), Fraction(1))
            self.assertEqual([r["id"] for r in eligible], ["E7"])
            self.assertEqual({r["id"] for r in excluded}, {"E2", "E3", "E4"})
            self.assertEqual(domain["masks"], [(Fraction(0), Fraction(5))])
            self.assertEqual(domain["duration"], Fraction(4))
            self.assertFalse(evaluator.eligible_interval(Fraction(5), Fraction(5), domain))
            self.assertTrue(evaluator.eligible_interval(Fraction(5001, 1000), Fraction(5001, 1000), domain))

    def test_original_guarded_start_inclusive_and_end_exclusive(self):
        start, end, guard = Fraction(12), Fraction(32), GUARD
        domain, _, _ = evaluator.make_domain([], [], start, end, guard)
        self.assertEqual((domain["start"], domain["end"]), (start + guard, end - guard))
        epsilon = Fraction(1, 10**9)
        for a, b, expected in [(start + guard, start + guard, True),
                               (start + guard - epsilon, start + guard, False),
                               (end - guard - epsilon, end - guard - epsilon, True),
                               (end - guard, end - guard, False),
                               (end - guard - epsilon, end - guard, False)]:
            with self.subTest(start=a, end=b):
                self.assertEqual(evaluator.eligible_interval(a, b, domain), expected)
                _, kept, removed = evaluator.make_domain([interval("E", a, b)], [], start, end, guard)
                self.assertEqual(len(kept), int(expected))
                self.assertEqual(len(removed), int(not expected))

    def test_closed_mask_endpoints_and_zero_length_mask(self):
        domain, _, _ = evaluator.make_domain([], [interval("U", 4)],
                                             Fraction(0), Fraction(10), Fraction(0))
        self.assertEqual(domain["duration"], Fraction(10))
        self.assertFalse(evaluator.eligible_interval(Fraction(4), Fraction(4), domain))
        self.assertFalse(evaluator.eligible_interval(Fraction(3), Fraction(4), domain))
        self.assertFalse(evaluator.eligible_interval(Fraction(4), Fraction(5), domain))
        self.assertTrue(evaluator.eligible_interval(Fraction(3), Fraction(3999, 1000), domain))

    def test_e12_remains_eligible_by_exact_two_tenths_of_a_millisecond(self):
        event = frame_interval("E12", 1432, 1435, "right")
        mask = frame_interval("U06", 1447, 1457, "right")
        domain, eligible, excluded = evaluator.make_domain(
            [event], [mask], Fraction(12), Fraction(32), GUARD)
        self.assertEqual(domain["masks"][0][0] - event["end"], Fraction(1, 5000))
        self.assertEqual(eligible, [event])
        self.assertEqual(excluded, [])
        self.assertTrue(evaluator.eligible_interval(event["end"], event["end"], domain))

    def test_u03_provisional_event_is_excluded_by_u04_guard(self):
        event = frame_interval("E20", 1092, 1095)
        mask = frame_interval("U04", 1103, 1127)
        domain, eligible, excluded = evaluator.make_domain(
            [event], [mask], Fraction(12), Fraction(32), GUARD)
        self.assertEqual(eligible, [])
        self.assertEqual(excluded, [event])
        self.assertEqual(domain["masks"], [(event["start"] - GUARD, mask["end"] + GUARD)])

    def test_e01_is_excluded_by_start_guard_and_censors_nearby_predictions(self):
        event = frame_interval("E01", 725, 730)
        domain, eligible, excluded = evaluator.make_domain(
            [event], [], Fraction(12), Fraction(32), GUARD)
        self.assertLess(event["end"], Fraction(12) + GUARD)
        self.assertEqual(eligible, [])
        self.assertEqual(excluded, [event])
        nearby = event["end"] + Fraction(1, 10)
        self.assertGreater(nearby, domain["start"])
        self.assertFalse(evaluator.eligible_interval(nearby, nearby, domain))

    def test_duration_clips_and_unions_masks_without_double_counting(self):
        masks = [interval("A", -2, 1), interval("B", 2, 4),
                 interval("C", 3, 5), interval("D", 9, 12), interval("duplicate", 3, 5)]
        domain, _, _ = evaluator.make_domain([], masks, Fraction(0), Fraction(10), Fraction(1))
        self.assertEqual(domain["masks"], [(Fraction(-3), Fraction(6)), (Fraction(8), Fraction(13))])
        self.assertEqual(domain["duration"], Fraction(2))
        covered, _, _ = evaluator.make_domain([], [interval("all", -10, 20)],
                                              Fraction(0), Fraction(10), Fraction(1))
        self.assertEqual(covered["duration"], Fraction(0))

    def test_invalid_guard_rejected(self):
        for guard in (Fraction(-1), Fraction(5), Fraction(6)):
            with self.subTest(guard=guard), self.assertRaises(ValueError):
                evaluator.make_domain([], [], Fraction(0), Fraction(10), guard)


class ScoreTests(unittest.TestCase):
    def test_undefined_metrics_and_json_null_semantics(self):
        cases = [(0, 0, None, None, None), (1, 0, None, 0.0, 0.0),
                 (0, 1, 0.0, None, 0.0), (1, 1, 0.0, 0.0, 0.0)]
        for nr, np, precision, recall, f1 in cases:
            with self.subTest(references=nr, predictions=np):
                score = evaluator.score_matches([interval("E", 1)] * nr, [prediction(2)] * np, [])
                self.assertEqual((score["tp"], score["fp"], score["fn"]), (0, np, nr))
                self.assertEqual((score["precision"], score["recall"], score["f1"]),
                                 (precision, recall, f1))
                for key in score:
                    if "error_ms" in key:
                        self.assertIsNone(score[key])
                encoded = json.dumps(score, allow_nan=False)
                self.assertIn('"mean_min_abs_error_ms": null', encoded)
                self.assertEqual(json.loads(encoded), score)

    def test_counts_precision_recall_and_f1(self):
        score = evaluator.score_matches([interval("A", 1), interval("B", 3)],
                                        [prediction(1), prediction(5), prediction(6)], [(0, 0)])
        self.assertEqual((score["tp"], score["fp"], score["fn"]), (1, 2, 1))
        self.assertEqual(score["precision"], 1 / 3)
        self.assertEqual(score["recall"], 1 / 2)
        self.assertEqual(score["f1"], 2 / 5)

    def test_mean_and_median_error_bounds_use_only_matched_pairs(self):
        refs = [interval("A", 1, 2), interval("B", 4, 5), interval("C", 7, 9), interval("FN", 20)]
        preds = [prediction("3/2"), prediction("21/4"), prediction(10), prediction(100)]
        score = evaluator.score_matches(refs, preds, [(0, 0), (1, 1), (2, 2)])
        self.assertAlmostEqual(score["mean_min_abs_error_ms"], 1250 / 3)
        self.assertAlmostEqual(score["mean_max_abs_error_ms"], 4750 / 3)
        self.assertEqual(score["median_min_abs_error_ms"], 250)
        self.assertEqual(score["median_max_abs_error_ms"], 1250)

    def test_undefined_metrics_are_empty_csv_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "metrics.csv"
            evaluator.write_csv(path, [evaluator.score_matches([], [], [])])
            with path.open(newline="", encoding="utf-8") as stream:
                row = next(csv.DictReader(stream))
            self.assertEqual(row["tp"], "0")
            for name in ("precision", "recall", "f1", "mean_min_abs_error_ms", "mean_max_abs_error_ms"):
                self.assertEqual(row[name], "")


class LoadReferenceTests(unittest.TestCase):
    def test_exact_conversion_sorting_opposite_side_overlap_and_no_mutation(self):
        data = reference_data()
        original = copy.deepcopy(data)
        loaded = evaluator.load_reference(data)["reviewed"]
        self.assertEqual([r["id"] for r in loaded["events"]], ["L1", "L2", "L_masked", "R1", "R2"])
        self.assertEqual(loaded["events"][0]["end"], Fraction(11, 5))
        self.assertEqual((loaded["rate"], loaded["start"], loaded["end"]),
                         (Fraction(10), Fraction(0), Fraction(10)))
        self.assertEqual(data, original)

    def test_duplicate_clips_rejected(self):
        data = reference_data()
        data["clips"].append(copy.deepcopy(data["clips"][0]))
        with self.assertRaisesRegex(ValueError, "Duplicate reference clip"):
            evaluator.load_reference(data)

    def test_duplicate_ids_rejected_within_and_across_groups(self):
        for group in ("events", "exclusions"):
            with self.subTest(group=group):
                data = reference_data()
                clip = data["clips"][0]
                clip[group].append(copy.deepcopy(clip["events"][0]))
                with self.assertRaisesRegex(ValueError, "Duplicate ID"):
                    evaluator.load_reference(data)

    def test_invalid_side_rejected_in_both_groups(self):
        for group in ("events", "exclusions"):
            with self.subTest(group=group):
                data = reference_data()
                data["clips"][0][group][0]["side"] = "both"
                with self.assertRaisesRegex(ValueError, "invalid side"):
                    evaluator.load_reference(data)

    def test_reversed_and_out_of_window_frames_rejected(self):
        for start, end in ((25, 20), (-1, 1), (99, 100)):
            with self.subTest(start=start, end=end):
                data = reference_data()
                data["clips"][0]["events"] = [frame_row("bad", start, end)]
                with self.assertRaisesRegex(ValueError, "outside analysis window"):
                    evaluator.load_reference(data)

    def test_frame_time_mismatch_rejected_for_start_and_end(self):
        for group in ("events", "exclusions"):
            for field in ("start_time_fraction_seconds", "end_time_fraction_seconds"):
                with self.subTest(group=group, field=field):
                    data = reference_data()
                    data["clips"][0][group][0][field] = "999/10"
                    with self.assertRaisesRegex(ValueError, "frame/time mismatch"):
                        evaluator.load_reference(data)

    def test_non_integer_and_boolean_frame_bounds_rejected(self):
        for field in ("start_frame", "end_frame"):
            for value in (True, 40.0, "40"):
                with self.subTest(field=field, value=value):
                    data = reference_data()
                    data["clips"][0]["events"][0][field] = value
                    with self.assertRaisesRegex(ValueError, "must be integers"):
                        evaluator.load_reference(data)

    def test_same_side_overlap_rejected(self):
        data = reference_data()
        data["clips"][0]["events"].append(frame_row("overlap", 22, 25))
        with self.assertRaisesRegex(ValueError, "Overlapping same-side"):
            evaluator.load_reference(data)

    def test_invalid_timeline_rejected(self):
        for field, value in (("frame_rate", "0"), ("frame_rate", "-10"),
                             ("analysis_start_seconds", "-1"),
                             ("analysis_end_seconds_exclusive", "0")):
            with self.subTest(field=field, value=value):
                data = reference_data()
                data["clips"][0]["source"][field] = value
                with self.assertRaisesRegex(ValueError, "Invalid reference timeline"):
                    evaluator.load_reference(data)


class BuilderTests(unittest.TestCase):
    def test_inputs_are_unchanged_and_source_is_copied(self):
        inputs = builder_inputs()
        original = copy.deepcopy(inputs)
        result = builder.build_reference(*inputs)
        self.assertEqual(inputs, original)
        result["clips"][0]["source"]["frame_rate"] = "1"
        self.assertEqual(inputs, original)

    def test_u02_removed_u03_added_provisionally_and_u01_u06_retained(self):
        ai, review, protocol = builder_inputs()
        result = builder.build_reference(ai, review, protocol)
        clip = result["clips"][0]
        events = {row["id"]: row for row in clip["events"]}
        exclusions = {row["id"]: row for row in clip["exclusions"]}
        self.assertEqual(set(events), {"E01", "E12", "E20"})
        self.assertEqual(set(exclusions), {"U01", "U04", "U05", "U06", "U07", "U08"})
        provisional = events["E20"]
        self.assertEqual((provisional["side"], provisional["start_frame"], provisional["end_frame"]),
                         ("left", 1092, 1095))
        self.assertEqual(provisional["provenance"], "human_report_U03")
        self.assertEqual(provisional["timing_status"], "provisional_preview_resolution_not_verified_last_below")
        for name in ("U01", "U06"):
            original = next(row for row in ai["uncertain_windows"] if row["id"] == name)
            for field in ("side", "start_frame", "end_frame"):
                self.assertEqual(exclusions[name][field], original[field])
        for field in ("independent_blinded_annotation", "full_rate_timing_verified", "completeness_independently_validated"):
            self.assertIs(result[field], False)
        self.assertIn("exploratory", result["status"])

    def test_exact_timing_sorting_and_loader_compatibility(self):
        result = builder.build_reference(*builder_inputs())
        clip = result["clips"][0]
        self.assertEqual([r["id"] for r in clip["events"]], ["E01", "E20", "E12"])
        for row in clip["events"] + clip["exclusions"]:
            self.assertEqual(row["start_time_fraction_seconds"], str(Fraction(row["start_frame"]) / RATE))
            self.assertEqual(row["end_time_fraction_seconds"], str(Fraction(row["end_frame"]) / RATE))
        loaded = evaluator.load_reference(result)[clip["clip_id"]]
        self.assertEqual(loaded["rate"], RATE)
        self.assertEqual(len(loaded["events"]), 3)

    def test_human_confirmation_is_required(self):
        ai, review, protocol = builder_inputs()
        review["pending"]["original_ai_positive_events_human_reviewed"] = False
        original = copy.deepcopy((ai, review, protocol))
        with self.assertRaisesRegex(ValueError, "Human confirmation"):
            builder.build_reference(ai, review, protocol)
        self.assertEqual((ai, review, protocol), original)

    def test_source_identity_must_match_review(self):
        for field in ("clip_id", "source_sha256"):
            with self.subTest(field=field):
                ai, review, protocol = builder_inputs()
                review[field] = "different"
                with self.assertRaisesRegex(ValueError, "different sources"):
                    builder.build_reference(ai, review, protocol)

    def test_missing_or_changed_decisions_require_explicit_recipe_update(self):
        for change in ("missing", "U02", "U03", "protocol"):
            with self.subTest(change=change):
                ai, review, protocol = builder_inputs()
                if change == "missing":
                    review["observations"].pop()
                elif change == "U02":
                    review["observations"][1]["event_presence"] = "present"
                elif change == "U03":
                    review["observations"][2]["reported_first_crossing_frame"] = 1096
                else:
                    protocol["protocol_id"] = "unknown"
                with self.assertRaises(ValueError):
                    builder.build_reference(ai, review, protocol)


class EvaluateRunTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run = Path(temporary.name)
        self.protocol = {"primary_tolerance_seconds": "1/5",
                         "sensitivity_tolerances_seconds": ["1/20"],
                         "guard_seconds": "1/5", "time_assignment": TIME_ASSIGNMENT}
        self.manifest = {"run_id": "synthetic_run", "effective_config": {
            "source_rate": "10", "event_detector": {"time_assignment": TIME_ASSIGNMENT}},
            "source_videos": {"reviewed": {"sha256": "a" * 64}},
            "completed_conditions": [self.condition("reviewed"), self.condition("unreviewed")]}
        self.raw = [{"side": side, "frame_index": str(frame), "time_seconds": str(frame / 10)}
                    for side, frame in [("right", 51), ("left", 50), ("left", 21),
                                        ("right", 60), ("left", 70)]]
        self.references = evaluator.load_reference(reference_data())
        self.audit_result = {"run_id": "synthetic_run", "status": "passed"}
        self.audit = self.enterContext(patch.object(evaluator, "audit_run", return_value=self.audit_result))
        self.hashes = self.enterContext(patch.object(evaluator, "sha256_file", return_value="synthetic_hash"))
        self.rows = self.enterContext(patch.object(evaluator, "rows", side_effect=self.synthetic_rows))

    @staticmethod
    def condition(clip_id):
        return {"clip_id": clip_id, "factor": 1, "phase": 0, "input_fps": 10.0,
                "input_fps_fraction": "10", "analysis_start_seconds": 0,
                "analysis_end_seconds": 10}

    def synthetic_rows(self, path):
        self.assertEqual(path, self.run / "reviewed_k01_p00" / "events.csv")
        return copy.deepcopy(self.raw)

    def evaluate(self):
        # Only a disposable manifest is written; no prediction or video files exist.
        (self.run / "manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        return evaluator.evaluate_run(self.run, self.references, self.protocol)

    def test_side_specific_censoring_matching_aggregation_and_fixed_domain(self):
        original = copy.deepcopy((self.references, self.protocol, self.raw))
        result = self.evaluate()
        self.audit.assert_called_once_with(self.run)
        self.rows.assert_called_once()
        self.assertEqual(result["audit"], self.audit_result)
        self.assertEqual(len(result["metrics"]), 6)
        primary = {row["side"]: row for row in result["metrics"] if row["primary"]}
        for side in ("left", "right"):
            self.assertEqual(tuple(primary[side][key] for key in ("tp", "fp", "fn")), (1, 1, 1))
            self.assertEqual(primary[side]["f1"], 0.5)
        self.assertEqual(tuple(primary["both"][key] for key in ("tp", "fp", "fn")), (2, 2, 2))
        self.assertEqual(primary["left"]["excluded_references"], 1)
        self.assertEqual(primary["left"]["excluded_predictions"], 1)
        self.assertEqual(primary["right"]["excluded_references"], 0)
        self.assertEqual(primary["right"]["excluded_predictions"], 0)
        self.assertEqual(primary["left"]["evaluated_side_seconds"], 9.0)
        self.assertEqual(primary["right"]["evaluated_side_seconds"], 9.6)
        self.assertAlmostEqual(primary["both"]["evaluated_side_seconds"], 18.6)
        secondary = {row["side"]: row for row in result["metrics"] if not row["primary"]}
        self.assertEqual(tuple(secondary["both"][key] for key in ("tp", "fp", "fn")), (1, 3, 3))
        for side in primary:
            for key in ("eligible_references", "eligible_predictions", "excluded_references",
                        "excluded_predictions", "evaluated_side_seconds"):
                self.assertEqual(primary[side][key], secondary[side][key])
        self.assertEqual({(row["side"], row["kind"], row["id"]) for row in result["exclusions"]},
                         {("left", "reference", "L_masked"), ("left", "prediction", "P002")})
        matched = [row for row in result["details"] if row["primary"] and row["outcome"] == "TP"]
        self.assertEqual({(row["side"], row["reference_id"], row["prediction_id"]) for row in matched},
                         {("left", "L1", "P003"), ("right", "R1", "P001")})
        left_match = next(row for row in matched if row["side"] == "left")
        self.assertEqual((left_match["min_abs_error_ms"], left_match["max_abs_error_ms"]), (0.0, 100.0))
        eligible = {row["side"]: row for row in result["eligibility"] if "side" in row}
        self.assertEqual(eligible["left"]["eligible_reference_ids"], ["L1", "L2"])
        self.assertEqual(eligible["left"]["excluded_reference_ids"], ["L_masked"])
        self.assertEqual(eligible["right"]["eligible_reference_ids"], ["R1", "R2"])
        self.assertEqual(eligible["left"]["evaluated_duration_fraction_seconds"], "9")
        self.assertEqual(eligible["right"]["evaluated_duration_fraction_seconds"], "48/5")
        self.assertTrue(all(row["clip_id"] == "reviewed" for row in result["metrics"]))
        self.assertEqual(len(result["input_sha256"]), 14)
        self.assertIn("reviewed_k01_p00/landmarks.csv", result["input_sha256"])
        self.assertIn("reviewed_k01_p00/source_metadata.json", result["input_sha256"])
        self.assertEqual((self.references, self.protocol, self.raw), original)
        json.dumps(result, allow_nan=False)

    def test_missing_reference_is_explicitly_not_evaluated_not_zero_scored(self):
        self.manifest["completed_conditions"] = [self.condition("unreviewed")]
        result = self.evaluate()
        self.rows.assert_not_called()
        for key in ("metrics", "details", "exclusions"):
            self.assertEqual(result[key], [])
        self.assertEqual(len(result["eligibility"]), 1)
        row = result["eligibility"][0]
        self.assertEqual(row["clip_id"], "unreviewed")
        self.assertEqual(row["status"], "not_evaluated_no_reviewed_reference")
        for key in ("tp", "fp", "fn", "precision", "recall", "f1"):
            self.assertNotIn(key, row)

    def test_duplicate_same_side_predictions_rejected(self):
        self.raw.append(copy.deepcopy(self.raw[0]))
        with self.assertRaisesRegex(ValueError, "Duplicate prediction"):
            self.evaluate()

    def test_prediction_frame_time_mismatch_rejected(self):
        self.raw[0]["time_seconds"] = "5.2"
        with self.assertRaisesRegex(ValueError, "Prediction frame/time mismatch"):
            self.evaluate()

    def test_source_hash_mismatch_rejected(self):
        self.manifest["source_videos"]["reviewed"]["sha256"] = "different"
        with self.assertRaisesRegex(ValueError, "video hash"):
            self.evaluate()
        self.rows.assert_not_called()


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run = Path(temporary.name)
        (self.run / "source").mkdir()
        (self.run / "source/events.py").write_text("DETECTOR = 1\n", encoding="utf-8")
        self.runner = "FIELDS = ['x']\ndef run_condition():\n    return 1\ndef csv_output():\n    return 2\ndef write_json():\n    return 3\n"
        (self.run / "source/run_pilot.py").write_text(self.runner, encoding="utf-8")
        (self.run / "requirements-lock.txt").write_text("mediapipe==1.3.0\nav==19.0.2\n", encoding="utf-8")
        self.manifest = {"model": {"sha256": "a" * 64}, "python": "3.15.2", "platform": "Windows",
                         "machine": "AMD64", "implementation": {"api": "synthetic"}, "effective_config": {
                             "source_rate": "60000/1001", "model": {"delegate": "CPU"},
                             "event_detector": {"min_visibility": 0.5, "parameters_status": "pilot"},
                             "sampling": {"warmup_seconds": 1, "phase_anchor": "original_video_frame_zero"}}}

    def signature(self):
        (self.run / "manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        return evaluator.inference_signature(self.run)

    def test_identical_runs_and_different_clips_are_accepted(self):
        known = {}
        signature = self.signature()
        evaluator.register_compatibility(known, {"clip"}, signature)
        evaluator.register_compatibility(known, {"clip"}, copy.deepcopy(signature))
        evaluator.register_compatibility(known, {"other"}, {**signature, "python": "3.14"})
        self.assertEqual(len(known), 2)

    def test_changed_detector_or_warmup_rejected(self):
        original = self.signature()
        for section, key, value in (("event_detector", "min_visibility", 0.9),
                                     ("sampling", "warmup_seconds", 2), ("model", "delegate", "GPU")):
            with self.subTest(section=section):
                saved = copy.deepcopy(self.manifest)
                self.manifest["effective_config"][section][key] = value
                with self.assertRaisesRegex(ValueError, "Incompatible"):
                    evaluator.register_compatibility({"clip": original}, {"clip"}, self.signature())
                self.manifest = saved

    def test_changed_code_or_packages_change_signature(self):
        original = self.signature()
        path = self.run / "source/run_pilot.py"
        path.write_text(self.runner.replace("return 1", "return 10"), encoding="utf-8")
        self.assertNotEqual(original, self.signature())
        path.write_text(self.runner, encoding="utf-8")
        (self.run / "requirements-lock.txt").write_text("mediapipe==other\n", encoding="utf-8")
        self.assertNotEqual(original, self.signature())

    def test_relocated_project_root_does_not_change_signature(self):
        path = self.run / "source/run_pilot.py"
        path.write_text("ROOT = Path(__file__).resolve().parent\n" + self.runner, encoding="utf-8")
        original = self.signature()
        path.write_text("ROOT = Path(__file__).resolve().parents[1]\n" + self.runner, encoding="utf-8")
        self.assertEqual(original, self.signature())

    def test_changed_output_fields_change_signature(self):
        original = self.signature()
        (self.run / "source/run_pilot.py").write_text(self.runner.replace("['x']", "['y']"), encoding="utf-8")
        self.assertNotEqual(original, self.signature())

    def test_descriptive_metadata_and_json_writer_do_not_change_signature(self):
        original = self.signature()
        self.manifest["effective_config"]["event_detector"]["parameters_status"] = "unchanged_extension"
        (self.run / "source/run_pilot.py").write_text(self.runner.replace("return 3", "return 30"), encoding="utf-8")
        self.assertEqual(original, self.signature())


if __name__ == "__main__":
    unittest.main()
