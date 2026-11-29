"""What is still worked out from an edition's stored weather (proposal 0008): the sunset line.

The colour of the paper and the one line about the weather now come from the sky at the moment a page
is opened (``build/static/sun.js``), not from the week the edition was made in. The day records stay in
the edition file; ``dominant`` and ``daylight_hours`` are used when they are fetched.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from collections.abc import Sequence

from timeleaf.models import Weather, WeatherState

# Ties for the most common state go to the more eventful sky.
PRIORITY: tuple[WeatherState, ...] = ("snow", "rain", "cloudy", "clear")


def dominant(states: Sequence[WeatherState]) -> WeatherState:
    """The most common state; ``cloudy``, the neutral one, for no days at all."""
    if not states:
        return "cloudy"
    counts = Counter(states)
    return max(PRIORITY, key=lambda s: (counts[s], -PRIORITY.index(s)))


def daylight_hours(sunrise: str | None, sunset: str | None) -> float | None:
    """Hours between two 'HH:MM' local times; None when either is missing or they are out of order."""
    if not sunrise or not sunset:
        return None
    up = int(sunrise[:2]) + int(sunrise[3:5]) / 60
    down = int(sunset[:2]) + int(sunset[3:5]) / 60
    return down - up if down > up else None


def sunset_line(weather: Weather, day: dt.date) -> str | None:
    """'Sunset in Tartu that day: 15:33', for the edition's own day; None if it is not known."""
    for d in weather.days:
        if d.date == day and d.sunset:
            return f"Sunset in {weather.place} that day: {d.sunset}"
    return None
