"""Per-parameter keyframes and interpolation."""

from bisect import bisect_right
from dataclasses import dataclass
import math


INTERPOLATIONS = ("Linear", "Hold", "Smooth")


@dataclass(frozen=True)
class Keyframe:
    frame: int
    value: float
    interpolation: str = "Linear"

    def __post_init__(self):
        if type(self.frame) is not int or not 1 <= self.frame <= 10000:
            raise ValueError("Keyframe must be between frames 1 and 10000.")
        if not math.isfinite(self.value) or self.interpolation not in INTERPOLATIONS:
            raise ValueError("Invalid keyframe value or interpolation.")


def sample_keys(keys: tuple[Keyframe, ...], frame: int | float) -> float:
    index = bisect_right(keys, frame, key=lambda key: key.frame)
    if index == 0:
        return keys[0].value
    previous = keys[index - 1]
    if index == len(keys) or previous.interpolation == "Hold":
        return previous.value
    following = keys[index]
    fraction = (frame - previous.frame) / (following.frame - previous.frame)
    if previous.interpolation == "Smooth":
        fraction = fraction * fraction * (3.0 - 2.0 * fraction)
    return previous.value + (following.value - previous.value) * fraction
