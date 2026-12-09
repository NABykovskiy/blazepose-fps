import unittest
from fractions import Fraction

from events import CrossingDetector, selected_frame, timestamp_ms


CONFIG = {
    "min_visibility": 0.5,
    "min_presence": 0.5,
    "rearm_margin_torso_fraction": 0.05,
    "minimum_interval_seconds": 0.2,
    "time_assignment": "first_retained_frame_at_or_above_shoulder",
}


def pose(left_y=0.6, right_y=0.6):
    points = [dict(x=0.5, y=0.5, visibility=1.0, presence=1.0) for _ in range(33)]
    points[11]["y"] = points[12]["y"] = 0.4
    points[23]["y"] = points[24]["y"] = 0.7
    points[15]["y"] = left_y
    points[16]["y"] = right_y
    return points


class SamplingTests(unittest.TestCase):
    def test_exact_source_rate(self):
        rate = Fraction(60000, 1001)
        self.assertEqual(Fraction(12, 1) / rate, Fraction(1001, 5000))
        self.assertEqual(timestamp_ms(Fraction(1, 1) / rate), 17)
        self.assertEqual(timestamp_ms(Fraction(600, 1) / rate), 10010)

    def test_phases_partition_frames(self):
        for factor in (1, 2, 3, 4, 6, 12):
            for index in range(120):
                self.assertEqual(sum(selected_frame(index, factor, p)
                                     for p in range(factor)), 1)

    def test_invalid_phase(self):
        with self.assertRaises(ValueError):
            selected_frame(0, 2, 2)


class DetectorTests(unittest.TestCase):
    def test_crossing_and_plateau(self):
        detector = CrossingDetector(CONFIG)
        self.assertEqual(detector.update(0, 0.0, pose())[0], [])
        events, _ = detector.update(1, 0.1, pose(left_y=0.4))
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["side"], "left")
        self.assertEqual(events[0]["crossing_interval_start_seconds"], 0.0)
        self.assertEqual(events[0]["time_seconds"], 0.1)
        self.assertEqual(detector.update(2, 0.2, pose(left_y=0.4))[0], [])
        self.assertEqual(detector.update(3, 0.3, pose(left_y=0.3))[0], [])

    def test_both_sides_are_separate(self):
        detector = CrossingDetector(CONFIG)
        detector.update(0, 0.0, pose())
        events, _ = detector.update(1, 0.1, pose(0.3, 0.3))
        self.assertEqual({e["side"] for e in events}, {"left", "right"})

    def test_gap_does_not_create_event(self):
        detector = CrossingDetector(CONFIG)
        detector.update(0, 0.0, pose())
        detector.update(1, 0.1, None)
        self.assertEqual(detector.update(2, 0.2, pose(left_y=0.3))[0], [])

    def test_low_confidence_resets_side(self):
        detector = CrossingDetector(CONFIG)
        detector.update(0, 0.0, pose())
        hidden = pose()
        hidden[15]["visibility"] = 0.1
        _, valid = detector.update(1, 0.1, hidden)
        self.assertFalse(valid["left"])
        self.assertTrue(valid["right"])
        self.assertEqual(detector.update(2, 0.2, pose(left_y=0.3))[0], [])

    def test_hysteresis_suppresses_small_recrossings(self):
        detector = CrossingDetector(CONFIG)
        detector.update(0, 0.0, pose())
        self.assertEqual(len(detector.update(1, 0.1, pose(left_y=0.3))[0]), 1)
        detector.update(2, 0.5, pose(left_y=0.401))
        self.assertEqual(detector.update(3, 0.6, pose(left_y=0.39))[0], [])
        detector.update(4, 0.7, pose(left_y=0.6))
        self.assertEqual(len(detector.update(5, 0.8, pose(left_y=0.3))[0]), 1)

    def test_minimum_interval_uses_seconds(self):
        detector = CrossingDetector(CONFIG)
        detector.update(0, 0.0, pose())
        detector.update(1, 0.1, pose(left_y=0.3))
        detector.update(2, 0.15, pose())
        self.assertEqual(detector.update(3, 0.2, pose(left_y=0.3))[0], [])

    def test_no_event_from_initial_above_position(self):
        detector = CrossingDetector(CONFIG)
        self.assertEqual(detector.update(0, 0.0, pose(left_y=0.3))[0], [])


if __name__ == "__main__":
    unittest.main()
