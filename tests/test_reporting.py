import copy
from pathlib import Path
import tempfile
import unittest

from plot_evaluation import METRICS, make_plots, summarize_phases


def record(phase, score, factor=2):
    return {"clip_id": "synthetic", "side": "both", "factor": factor, "phase": phase,
            "tolerance_seconds": 0.2, "input_fps": 60 / factor, "eligible_references": 2,
            "precision": score, "recall": score, "f1": score, "tp": 1, "fp": 1, "fn": 1,
            "mean_min_abs_error_ms": 10, "mean_max_abs_error_ms": 30}


class ReportingTests(unittest.TestCase):
    def test_complete_phases_and_descriptive_ranges(self):
        rows = [record(0, 0.5), record(1, 1.0)]
        original = copy.deepcopy(rows)
        result, = summarize_phases(rows)
        self.assertTrue(result["all_phases_present"])
        self.assertEqual(result["phase_count"], 2)
        self.assertEqual(result["phases"], "0;1")
        self.assertEqual((result["f1_min"], result["f1_median"], result["f1_max"]), (0.5, 0.75, 1.0))
        self.assertEqual(rows, original)

    def test_incomplete_phases_and_undefined_metrics_are_not_zero(self):
        row = record(1, None)
        row["mean_min_abs_error_ms"] = ""
        result, = summarize_phases([row])
        self.assertFalse(result["all_phases_present"])
        self.assertEqual(result["f1_defined_phases"], 0)
        for metric in ("precision", "recall", "f1", "mean_min_abs_error_ms"):
            self.assertIsNone(result[f"{metric}_median"])
        self.assertEqual(result["tp_median"], 1)

    def test_only_both_sides_and_each_tolerance_separately(self):
        rows = [record(0, 0.5), {**record(0, 1.0), "tolerance_seconds": 0.1},
                {**record(0, 0.25), "side": "left"}]
        result = summarize_phases(rows)
        self.assertEqual(len(result), 2)
        self.assertEqual([r["f1_median"] for r in result], [1.0, 0.5])
        self.assertTrue(all(r["phase_count"] == 1 for r in result))

    def test_repeated_conditions_rejected_even_across_runs(self):
        rows = [{**record(0, 0.5), "run_id": "first"}, {**record(0, 1), "run_id": "repeat"}]
        with self.assertRaisesRegex(ValueError, "Repeated"):
            summarize_phases(rows)

    def test_invalid_phase_or_changing_reference_count_rejected(self):
        for phase in (-1, 2):
            with self.subTest(phase=phase), self.assertRaisesRegex(ValueError, "Invalid sampling phase"):
                summarize_phases([record(phase, 0.5)])
        with self.assertRaisesRegex(ValueError, "Reference count changes"):
            summarize_phases([record(0, 0.5), {**record(1, 0.5), "eligible_references": 3}])

    def test_plotting_creates_png_and_svg_for_zero_and_undefined_scores(self):
        rows = [record(0, 0, factor=1), record(0, None)]
        rows[1].update({name: None for name in METRICS if "error" in name})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            make_plots(summarize_phases(rows), rows, 0.2, path)
            self.assertEqual({p.name for p in path.iterdir()}, {
                "synthetic_primary.png", "synthetic_primary.svg",
                "synthetic_tolerances.png", "synthetic_tolerances.svg"})
            self.assertTrue(all(p.stat().st_size > 1000 for p in path.iterdir()))


if __name__ == "__main__":
    unittest.main()
