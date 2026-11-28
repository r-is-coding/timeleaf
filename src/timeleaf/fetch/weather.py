"""The week's sky over the reader's city (proposal 0004, "The sky").

One request to Open-Meteo when an edition is made; the answer is stored in the edition file, so the
build never needs the network and old editions keep their sky. Any failure gives ``None``: the edition
then has the neutral tint and no sky. An edition is never blocked by weather.

Data: Open-Meteo.com, CC BY 4.0. The colophon credits it wherever the data is shown.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from typing import Any

import httpx

from timeleaf.fetch.http import HONEST_UA
from timeleaf.models import DayWeather, Place, Weather, WeatherState

URL = "https://api.open-meteo.com/v1/forecast"
DAILY = (
    "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum,"
    "sunshine_duration,sunrise,sunset,cloud_cover_mean"
)
DAYS = 8  # the edition's day and the seven before it, like the edition's range
# The forecast endpoint only reaches this far back; older editions would need the archive API.
MAX_AGE_DAYS = 90

# WMO weather interpretation codes (the daily code is the day's most severe one).
RAIN_CODES = frozenset({51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99})
SNOW_CODES = frozenset({71, 73, 75, 77, 85, 86})
CLEAR_CODES = frozenset({0, 1})
# A day counts as wet or snowy only if something measurable fell: a single drizzly hour gives the
# whole day a drizzle code, and would make every northern November day "rain".
MIN_PRECIPITATION_MM = 1.0
CLOUDY_FROM = 50.0  # mean cloud cover in percent
SUNNY_FROM = 0.5  # share of the daylight hours with sunshine
# Ties for the dominant state go to the more eventful sky.
PRIORITY: tuple[WeatherState, ...] = ("snow", "rain", "cloudy", "clear")


def quantise(
    code: int | None,
    *,
    cloud_cover: float | None = None,
    precipitation_mm: float | None = None,
    snowfall_cm: float | None = None,
    sunshine_fraction: float | None = None,
) -> WeatherState:
    """One of the four states for a day. Unknown input gives ``cloudy``, the neutral state."""
    fell = precipitation_mm is None or precipitation_mm >= MIN_PRECIPITATION_MM
    if code in SNOW_CODES and fell:
        return "snow"
    if code in RAIN_CODES and fell:
        # Sleet days carry a rain code; call them snow when most of what fell was snow.
        # (Open-Meteo: 7 cm of snow is about 10 mm of water.)
        if snowfall_cm and precipitation_mm and snowfall_cm / 0.7 >= precipitation_mm / 2:
            return "snow"
        return "rain"
    # A dry day. The mean cloud cover includes the night, so a day whose daylight was mostly sunny
    # is clear whatever the night was like: the sky strip draws that same sun.
    if sunshine_fraction is not None and sunshine_fraction >= SUNNY_FROM:
        return "clear"
    if cloud_cover is not None:
        return "cloudy" if cloud_cover >= CLOUDY_FROM else "clear"
    return "clear" if code in CLEAR_CODES else "cloudy"


def daylight_hours(sunrise: str | None, sunset: str | None) -> float | None:
    """Hours between two 'HH:MM' local times; None when either is missing or they are out of order."""
    if not sunrise or not sunset:
        return None
    up = int(sunrise[:2]) + int(sunrise[3:5]) / 60
    down = int(sunset[:2]) + int(sunset[3:5]) / 60
    return down - up if down > up else None


def dominant(states: list[WeatherState]) -> WeatherState:
    """The most common state; ``cloudy`` for no days at all."""
    if not states:
        return "cloudy"
    counts = Counter(states)
    return max(PRIORITY, key=lambda s: (counts[s], -PRIORITY.index(s)))


def _clock(value: Any) -> str | None:
    """'2026-11-27T08:23' -> '08:23'. Open-Meteo sends local time when asked for a time zone."""
    if not isinstance(value, str) or len(value) < 16 or value[10] != "T":
        return None
    return value[11:16]


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


def parse(data: Any, place: Place) -> Weather:
    """Turn Open-Meteo's answer into a ``Weather``. Raises on any shape we do not expect."""
    daily = data["daily"]
    dates = daily["time"]

    def column(name: str) -> list[Any]:
        values = daily.get(name) or [None] * len(dates)
        if len(values) != len(dates):
            raise ValueError(f"{name}: {len(values)} values for {len(dates)} days")
        return list(values)

    codes, clouds = column("weather_code"), column("cloud_cover_mean")
    rain, snow = column("precipitation_sum"), column("snowfall_sum")
    tmax, tmin = column("temperature_2m_max"), column("temperature_2m_min")
    sun, rise, sets = column("sunshine_duration"), column("sunrise"), column("sunset")
    days = []
    for k, date in enumerate(dates):
        code = _number(codes[k])
        mm = _number(rain[k])
        hours = min(max((_number(sun[k]) or 0.0) / 3600, 0.0), 24.0)
        sunrise, sunset = _clock(rise[k]), _clock(sets[k])
        light = daylight_hours(sunrise, sunset)
        days.append(
            DayWeather(
                date=dt.date.fromisoformat(date),
                state=quantise(
                    int(code) if code is not None else None,
                    cloud_cover=_number(clouds[k]),
                    precipitation_mm=mm,
                    snowfall_cm=_number(snow[k]),
                    sunshine_fraction=hours / light if light and sun[k] is not None else None,
                ),
                temp_min=_number(tmin[k]),
                temp_max=_number(tmax[k]),
                precipitation_mm=round(max(mm or 0.0, 0.0), 1),
                sunshine_hours=round(hours, 1),
                sunrise=sunrise,
                sunset=sunset,
            )
        )
    return Weather(place=place.name, days=days, dominant=dominant([d.state for d in days]))


def _client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(20.0, connect=10.0))


def fetch_week(
    place: Place,
    end: dt.date,
    client: httpx.Client | None = None,
    *,
    today: dt.date | None = None,
) -> Weather | None:
    """The eight days up to and including ``end`` at ``place``, or None if anything at all goes wrong."""
    today = today or dt.datetime.now(dt.UTC).date()
    if not -2 <= (today - end).days <= MAX_AGE_DAYS:
        return None  # further than the forecast endpoint reaches: no sky rather than a wrong one
    own = client is None
    http = client or _client()
    try:
        r = http.get(
            URL,
            params={
                "latitude": place.latitude,
                "longitude": place.longitude,
                "timezone": place.timezone,
                "start_date": (end - dt.timedelta(days=DAYS - 1)).isoformat(),
                "end_date": end.isoformat(),
                "daily": DAILY,
            },
            headers={"User-Agent": HONEST_UA, "Accept": "application/json"},
        )
        r.raise_for_status()
        return parse(r.json(), place)
    except Exception:  # whatever went wrong: no sky this week, and the edition goes ahead
        return None
    finally:
        if own:
            http.close()
