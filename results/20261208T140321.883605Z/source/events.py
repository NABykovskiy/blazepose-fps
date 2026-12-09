from dataclasses import dataclass
from fractions import Fraction
import math


SIDES = {"left": (11, 15, 23), "right": (12, 16, 24)}


def selected_frame(index, factor, phase):
    if factor < 1 or not 0 <= phase < factor:
        raise ValueError("Require factor >= 1 and 0 <= phase < factor")
    return index % factor == phase


def timestamp_ms(seconds):
    value = Fraction(seconds) * 1000
    return (2 * value.numerator + value.denominator) // (2 * value.denominator)


@dataclass
class SideState:
    previous: tuple | None = None
    armed: bool = False
    last_event_time: float | None = None


class CrossingDetector:
    def __init__(self, config, image_aspect_ratio=1.0):
        self.config = config
        self.image_aspect_ratio = image_aspect_ratio
        self.states = {side: SideState() for side in SIDES}

    def update(self, frame_index, time_seconds, landmarks):
        events = []
        validity = {}
        for side, indices in SIDES.items():
            state = self.states[side]
            points = [landmarks[i] for i in indices] if landmarks else []
            valid = bool(points) and all(
                all(math.isfinite(p[k]) for k in ("x", "y", "visibility", "presence"))
                and p["visibility"] >= self.config["min_visibility"]
                and p["presence"] >= self.config["min_presence"]
                for p in points
            )
            scale = math.hypot((points[0]["x"] - points[2]["x"]) * self.image_aspect_ratio,
                               points[0]["y"] - points[2]["y"]) if valid else 0
            valid = valid and scale > 0
            validity[side] = valid
            if not valid:
                state.previous = None
                state.armed = False
                continue
            shoulder, wrist, _ = points
            displacement = shoulder["y"] - wrist["y"]
            if displacement <= -self.config["rearm_margin_torso_fraction"] * scale:
                state.armed = True
            if state.previous is not None:
                previous_index, previous_time, previous_displacement = state.previous
                crosses = previous_displacement < 0 <= displacement
                if state.armed and crosses:
                    interval_ok = (state.last_event_time is None or
                                   time_seconds - state.last_event_time >=
                                   self.config["minimum_interval_seconds"])
                    state.armed = False
                    if interval_ok:
                        events.append({
                            "side": side,
                            "frame_index": frame_index,
                            "time_seconds": time_seconds,
                            "previous_frame_index": previous_index,
                            "crossing_interval_start_seconds": previous_time,
                            "crossing_interval_end_seconds": time_seconds,
                            "time_assignment": self.config["time_assignment"],
                            "reference_status": "automatic_candidate_not_ground_truth",
                        })
                        state.last_event_time = time_seconds
            state.previous = (frame_index, time_seconds, displacement)
        return events, validity
