"""The week's weather: one Open-Meteo call, four states, and nothing at all when it fails.

The fixture is the real answer for Tartu, 20-27 November 2026 (weather data by Open-Meteo.com, CC BY 4.0).
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from tests.conftest import EDITION1, FIXTURE_READERS, FIXTURES, READERS, REAL_WEATHER_CLIENT, ROOT
from timeleaf.cli import app
from timeleaf.fetch import weather as wx
from timeleaf.fetch.weather import fetch_week, parse, quantise
from timeleaf.models import Candidates, DayWeather, Edition, Place, Weather
from timeleaf.sky import dominant

TARTU = Place(name="Tartu", latitude=58.378, longitude=26.729, timezone="Europe/Tallinn")
DAY = dt.date(2026, 11, 27)
runner = CliRunner()


def answer() -> dict[str, Any]:
    return json.loads((FIXTURES / "weather/tartu-2026-11-27.json").read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def client(handler: Any) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_one_request_with_the_documented_parameters() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=answer())

    w = fetch_week(TARTU, DAY, client(handler), today=DAY)
    assert w is not None and len(seen) == 1
    q = dict(seen[0].url.params)
    assert seen[0].url.host == "api.open-meteo.com" and seen[0].url.path == "/v1/forecast"
    assert q["latitude"] == "58.378" and q["longitude"] == "26.729" and q["timezone"] == "Europe/Tallinn"
    assert q["start_date"] == "2026-11-20" and q["end_date"] == "2026-11-27"
    assert q["daily"] == wx.DAILY and "weather_code" in wx.DAILY and "cloud_cover_mean" in wx.DAILY
    assert seen[0].headers["user-agent"].startswith("timeleaf/")


def test_tartus_week_is_parsed_into_eight_days() -> None:
    w = parse(answer(), TARTU)
    assert w.place == "Tartu" and w.source == "open-meteo"
    assert [d.state for d in w.days] == ["rain"] * 5 + ["cloudy", "clear", "clear"]
    assert w.dominant == "rain"
    assert [d.date for d in w.days] == [dt.date(2026, 11, 20) + dt.timedelta(days=k) for k in range(8)]
    last = w.days[-1]
    assert (last.sunrise, last.sunset) == ("08:27", "15:33")
    assert (last.temp_min, last.temp_max, last.precipitation_mm, last.sunshine_hours) == (-4.1, -0.2, 0, 5.4)
    # 52% mean cloud over 24 hours, but 5 of 7 daylight hours in the sun: a clear day
    assert w.days[6].state == "clear" and w.days[6].sunshine_hours == 5.0


def test_the_committed_edition_carries_that_week(edition1: Edition) -> None:
    assert edition1.weather == parse(answer(), TARTU)


@pytest.mark.parametrize(
    ("code", "kw", "state"),
    [
        (0, {}, "clear"),
        (1, {}, "clear"),
        (2, {}, "cloudy"),
        (3, {}, "cloudy"),
        (45, {}, "cloudy"),
        (None, {}, "cloudy"),
        (999, {}, "cloudy"),
        (2, {"cloud_cover": 30}, "clear"),
        (2, {"cloud_cover": 50}, "cloudy"),
        (3, {"cloud_cover": 80, "sunshine_fraction": 0.6}, "clear"),
        (3, {"cloud_cover": 20, "sunshine_fraction": 0.1}, "clear"),
        (61, {}, "rain"),
        (51, {"precipitation_mm": 0.2, "cloud_cover": 90}, "cloudy"),  # a trace is not a wet day
        (51, {"precipitation_mm": 0.2, "cloud_cover": 10}, "clear"),
        (63, {"precipitation_mm": 6.0}, "rain"),
        (82, {"precipitation_mm": 20.0}, "rain"),
        (95, {"precipitation_mm": 4.0}, "rain"),
        (73, {}, "snow"),
        (85, {"precipitation_mm": 3.0}, "snow"),
        (71, {"precipitation_mm": 0.1, "cloud_cover": 70}, "cloudy"),
        (67, {"precipitation_mm": 4.0, "snowfall_cm": 2.5}, "snow"),  # sleet that was mostly snow
        (67, {"precipitation_mm": 8.0, "snowfall_cm": 0.5}, "rain"),
    ],
)
def test_quantiser(code: int | None, kw: dict[str, float], state: str) -> None:
    assert quantise(code, **kw) == state


def test_dominant_state_and_its_tie_break() -> None:
    assert dominant([]) == "cloudy"
    assert dominant(["clear", "clear", "rain"]) == "clear"
    assert dominant(["clear", "rain", "cloudy", "rain"]) == "rain"
    assert dominant(["clear", "cloudy"]) == "cloudy"  # ties go to the more eventful sky
    assert dominant(["rain", "snow", "clear", "clear", "snow", "rain"]) == "snow"


@pytest.mark.parametrize(
    "handler",
    [
        lambda _r: httpx.Response(500),
        lambda _r: httpx.Response(429, json={"error": True, "reason": "too many"}),
        lambda _r: httpx.Response(200, text="not json"),
        lambda _r: httpx.Response(200, json={"daily": {"time": ["2026-11-27"]}}),  # one day is not a week
        lambda _r: httpx.Response(200, json={"hourly": {}}),
        lambda _r: httpx.Response(200, json=[]),
        lambda _r: (_ for _ in ()).throw(httpx.ConnectTimeout("slow")),
    ],
)
def test_any_failure_gives_no_weather(handler: Any) -> None:
    assert fetch_week(TARTU, DAY, client(handler), today=DAY) is None


def test_ragged_or_partial_answers() -> None:
    data = answer()
    data["daily"]["sunset"] = data["daily"]["sunset"][:3]
    assert fetch_week(TARTU, DAY, client(lambda _r: httpx.Response(200, json=data)), today=DAY) is None
    data = answer()
    for name in ("sunrise", "sunset", "cloud_cover_mean", "sunshine_duration", "snowfall_sum"):
        del data["daily"][name]
    data["daily"]["temperature_2m_max"][0] = None
    data["daily"]["sunshine_duration"] = [None] * 8
    w = parse(data, TARTU)  # polar night, or a variable the API dropped: still a week
    assert w.days[0].sunrise is None and w.days[0].temp_max is None and w.days[0].sunshine_hours == 0
    assert [d.state for d in w.days] == ["rain"] * 5 + ["cloudy"] * 3


def test_weeks_out_of_reach_are_not_asked_for() -> None:
    def handler(_r: httpx.Request) -> httpx.Response:  # pragma: no cover - must not be called
        raise AssertionError("no request expected")

    assert fetch_week(TARTU, DAY, client(handler), today=DAY + dt.timedelta(days=200)) is None
    assert fetch_week(TARTU, DAY, client(handler), today=DAY - dt.timedelta(days=30)) is None


def test_fetch_week_makes_and_closes_its_own_client(monkeypatch: pytest.MonkeyPatch) -> None:
    made = client(lambda _r: httpx.Response(200, json=answer()))
    monkeypatch.setattr(wx, "_client", lambda: made)
    assert fetch_week(TARTU, DAY, today=DAY) is not None
    assert made.is_closed


def test_real_client_has_a_short_timeout() -> None:
    c = REAL_WEATHER_CLIENT()
    assert c.timeout.connect == 10.0 and c.timeout.read == 20.0
    c.close()


def test_weather_model_needs_a_week() -> None:
    day = DayWeather(date=DAY, state="clear")
    with pytest.raises(ValidationError):
        Weather(place="Tartu", days=[day] * 6, dominant="clear")
    with pytest.raises(ValidationError):
        Weather(place="Tartu", days=[day] * 9, dominant="clear")
    with pytest.raises(ValidationError):
        DayWeather(date=DAY, state="clear", sunset="25:00")
    with pytest.raises(ValidationError):
        DayWeather.model_validate({"date": "2026-11-27", "state": "fog"})
    assert Weather(place="Tartu", days=[day] * 7, dominant="clear").days[0].sunshine_hours == 0


# --------------------------------------------------------------------------- command line


def _readers(tmp_path: Path) -> Path:
    root = tmp_path / "readers"
    shutil.copytree(READERS / "richard", root / "richard", ignore=shutil.ignore_patterns("library"))
    return root


def _strip_weather(path: Path) -> None:
    data = json.loads(path.read_text(encoding="utf-8"))
    data.pop("weather", None)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_weather_command_writes_the_edition(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _readers(tmp_path)
    target = root / "richard/editions/2026-11-27.json"
    for later in target.parent.glob("*.json"):  # the command picks the newest edition: keep only edition 1
        if later != target:
            later.unlink()
    _strip_weather(target)
    assert Edition.model_validate_json(target.read_text(encoding="utf-8")).weather is None
    calls: list[tuple[Place, dt.date]] = []

    def fake(place: Place, end: dt.date) -> Weather:
        calls.append((place, end))
        return parse(answer(), place)

    monkeypatch.setattr(wx, "fetch_week", fake)
    r = runner.invoke(app, ["weather", "--reader", "richard", "--readers", str(root)])
    assert r.exit_code == 0, r.output
    assert "Weather over Tartu: Fri:rain" in r.output and "mostly rain" in r.output
    assert calls == [(TARTU, DAY)]
    assert target.read_bytes() == EDITION1.read_bytes()  # exactly the committed file, weather included
    # naming the file works too, and finds its reader from the path
    _strip_weather(target)
    r = runner.invoke(app, ["weather", str(target), "--readers", str(root)])
    assert r.exit_code == 0 and target.read_bytes() == EDITION1.read_bytes()


def test_weather_command_never_fails_an_edition(tmp_path: Path) -> None:
    """The autouse fixture in conftest makes every request fail, as a dead network would."""
    root = _readers(tmp_path)
    target = root / "richard/editions/2026-11-27.json"
    before = target.read_bytes()
    r = runner.invoke(app, ["weather", "--readers", str(root)])
    assert r.exit_code == 0 and "is unchanged" in r.output
    assert target.read_bytes() == before


def test_weather_command_needs_a_place_and_an_edition(tmp_path: Path) -> None:
    root = _readers(tmp_path)
    shutil.copytree(FIXTURE_READERS / "juniper", root / "juniper")
    r = runner.invoke(app, ["weather", "--reader", "juniper", "--readers", str(root)])
    assert r.exit_code == 1 and "no editions" in r.output
    reader = root / "richard/reader.json"
    data = json.loads(reader.read_text(encoding="utf-8"))
    del data["place"]
    reader.write_text(json.dumps(data), encoding="utf-8")
    r = runner.invoke(app, ["weather", "--reader", "richard", "--readers", str(root)])
    assert r.exit_code == 2 and "no place" in r.output


def test_edit_fetches_the_weather_for_a_new_edition(
    tmp_path: Path, candidates: Candidates, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_cli import _setup_edit
    from tests.test_editor import FakeModel, good_draft, reply
    from timeleaf.edit import editor

    args = _setup_edit(tmp_path, candidates, monkeypatch)
    monkeypatch.setattr(editor, "anthropic_call", lambda _client: FakeModel(reply(good_draft())))
    target = tmp_path / "readers/juniper/editions/2026-12-04.json"
    # no network: the edition is written anyway, without weather
    r = runner.invoke(app, args)
    assert r.exit_code == 0 and "Weather: none" in r.output
    assert "weather" not in json.loads(target.read_text(encoding="utf-8"))
    asked: list[tuple[str, dt.date]] = []

    def fake(place: Place, end: dt.date) -> Weather:
        asked.append((place.name, end))
        return parse(answer(), place)

    monkeypatch.setattr(wx, "fetch_week", fake)
    r = runner.invoke(app, [*args, "--force"])
    assert r.exit_code == 0 and "Weather over Sintra" in r.output
    assert asked == [("Sintra", dt.date(2026, 12, 4))]
    e = Edition.model_validate_json(target.read_text(encoding="utf-8"))
    assert e.weather is not None and e.weather.place == "Sintra" and len(e.weather.days) == 8


def test_no_test_can_reach_open_meteo() -> None:
    assert fetch_week(TARTU, DAY, today=DAY) is None


def test_reader_place_is_validated() -> None:
    with pytest.raises(ValidationError):
        Place(name="Nowhere", latitude=91, longitude=0, timezone="UTC")
    with pytest.raises(ValidationError):
        Place(name="", latitude=0, longitude=0, timezone="UTC")
    assert json.loads((ROOT / "readers/richard/reader.json").read_text(encoding="utf-8"))["place"] == {
        "name": "Tartu",
        "latitude": 58.378,
        "longitude": 26.729,
        "timezone": "Europe/Tallinn",
    }
