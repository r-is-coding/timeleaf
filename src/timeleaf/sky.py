"""The week's sky in words (proposal 0004): the dateline and the sunset line.

Pure and deterministic: the same day records always give the same sentence. No model writes these
lines; they are worked out from the four states and the temperatures stored in the edition.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from collections.abc import Sequence

from timeleaf.models import DayWeather, Weather, WeatherState

# Ties for the most common state go to the more eventful sky.
PRIORITY: tuple[WeatherState, ...] = ("snow", "rain", "cloudy", "clear")
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
TINTS: dict[WeatherState, str] = {"clear": "clear", "cloudy": "cloudy", "rain": "wet", "snow": "snow"}

PLAIN: dict[WeatherState, str] = {
    "clear": "clear",
    "cloudy": "grey",
    "rain": "grey and wet",
    "snow": "snowy",
}
# With a word for the temperature after it: "clear and cold", "wet and mild".
STEM: dict[WeatherState, str] = {"clear": "clear", "cloudy": "grey", "rain": "wet", "snow": "snowy"}
# Upper bound of the mean daily maximum in °C, and the word for it.
FEEL = ((0.0, "freezing"), (8.0, "cold"), (15.0, "cool"), (23.0, "mild"), (29.0, "warm"))
BLIPS = 1  # days that may differ from the sentence before it stops being true


def dominant(states: Sequence[WeatherState]) -> WeatherState:
    """The most common state; ``cloudy``, the neutral one, for no days at all."""
    if not states:
        return "cloudy"
    counts = Counter(states)
    return max(PRIORITY, key=lambda s: (counts[s], -PRIORITY.index(s)))


def tint(weather: Weather | None) -> str:
    """The paper tint of an edition: clear, cloudy, wet or snow. No weather gives cloudy, the neutral one."""
    return TINTS[weather.dominant] if weather else "cloudy"


def daylight_hours(sunrise: str | None, sunset: str | None) -> float | None:
    """Hours between two 'HH:MM' local times; None when either is missing or they are out of order."""
    if not sunrise or not sunset:
        return None
    up = int(sunrise[:2]) + int(sunrise[3:5]) / 60
    down = int(sunset[:2]) + int(sunset[3:5]) / 60
    return down - up if down > up else None


def _feel(days: Sequence[DayWeather]) -> str | None:
    highs = [d.temp_max for d in days if d.temp_max is not None]
    if not highs:
        return None
    mean = sum(highs) / len(highs)
    return next((word for limit, word in FEEL if mean < limit), "hot")


def _phrase(state: WeatherState, days: Sequence[DayWeather]) -> str:
    """The state with the temperature of those days: 'clear and cold'. Snow already says cold."""
    feel = _feel(days)
    if state == "snow" or feel is None:
        return PLAIN[state]
    return f"{STEM[state]} and {feel}"


def week_in_words(days: Sequence[DayWeather]) -> str:
    """'grey and wet until Tuesday, then clear and cold' / 'clear and cold all week' / 'mostly grey and cool'.

    A week is told as one run of weather, or as two with the day the first one ended. One day out of
    line is ignored; a week more mixed than that is "mostly" its commonest state.
    """
    states = [d.state for d in days]
    if not states:
        return ""
    if len(set(states)) == 1:
        return f"{_phrase(states[0], days)} all week"
    best: tuple[int, int, int, int] | None = None
    for k in range(2, len(states) - 1):  # both parts at least two days long
        left, right = dominant(states[:k]), dominant(states[k:])
        if left == right:
            continue
        if 2 * states[:k].count(left) <= k or 2 * states[k:].count(right) <= len(states) - k:
            continue  # a part with no clear majority is not a run of anything
        misses = sum(s != left for s in states[:k]) + sum(s != right for s in states[k:])
        # Prefer a break where the weather really changed, then the earliest one.
        key = (misses, int(states[k - 1] != left), int(states[k] != right), k)
        if best is None or key < best:
            best = key
    if best is None or best[0] > BLIPS:
        return f"mostly {_phrase(dominant(states), days)}"
    k = best[3]
    until = WEEKDAYS[days[k - 1].date.weekday()]
    return f"{PLAIN[dominant(states[:k])]} until {until}, then {_phrase(dominant(states[k:]), days[k:])}"


def dateline(weather: Weather) -> str:
    """'Tartu · grey and wet until Tuesday, then clear and cold'."""
    return f"{weather.place} · {week_in_words(weather.days)}"


def sunset_line(weather: Weather, day: dt.date) -> str | None:
    """'Sunset in Tartu today: 15:33', for the edition's own day; None if it is not known."""
    for d in weather.days:
        if d.date == day and d.sunset:
            return f"Sunset in {weather.place} today: {d.sunset}"
    return None
