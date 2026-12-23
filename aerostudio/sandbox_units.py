"""How the Sandbox says its numbers: in kilometres per hour and metres, or in the knots and feet of aviation."""

from typing import NamedTuple

COMPASS = ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")


class Units(NamedTuple):
    """The names of the units, and how many of each make up one SI unit."""

    speed: str
    per_m_s: float
    height: str
    per_m: float
    climb: str
    climb_per_m_s: float
    climb_digits: int

    def say_speed(self, value_m_s):
        return f"{value_m_s * self.per_m_s:,.0f} {self.speed}"

    def say_height(self, value_m):
        return f"{value_m * self.per_m:,.0f} {self.height}"

    def say_climb(self, value_m_s):
        return f"{value_m_s * self.climb_per_m_s:,.{self.climb_digits}f} {self.climb}"


UNITS = {
    "metric": Units("km/h", 3.6, "m", 1.0, "m/s", 1.0, 1),
    "aviation": Units("kt", 3600 / 1852, "ft", 1 / 0.3048, "ft/min", 60 / 0.3048, 0),
}


def say_heading(value_deg):
    whole = round(value_deg) % 360
    return f"{whole}° {COMPASS[round(whole / 45) % 8]}"


def say_side(value, unit, less, more, zero):
    """A setting that goes both ways from zero, such as a bank to the left or right."""
    size = round(abs(value))
    return f"{size}{unit} {more if value > 0 else less}" if size else zero


def say_share(value):
    return f"{100 * value:.0f} %"
