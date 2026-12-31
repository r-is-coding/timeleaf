"""Write the time-zone table into static/sun.js: each zone's main city and where it is.

    uv run --with tzdata python scripts/places.py

Whole degrees: that moves the sun by about two minutes at most.

Source: zone.tab and tzdata.zi of the IANA time zone database (public domain), from the ``tzdata``
package. Run it again when the database gains or renames a zone; nothing breaks if you do not, a
device in a zone the table does not know simply keeps the reader's own city.
"""

from __future__ import annotations

import re
from importlib.resources import files
from pathlib import Path

SUN_JS = Path(__file__).resolve().parents[1] / "src/timeleaf/build/static/sun.js"
BLOCK = re.compile(r"(  /\* ZONES:begin.*?\*/\n).*?(  /\* ZONES:end \*/\n)", re.DOTALL)


def degrees(text: str) -> float:
    """ISO 6709 as zone.tab writes it: +DDMM, +DDDMM, +DDMMSS or +DDDMMSS."""
    sign, digits = (-1 if text[0] == "-" else 1), text[1:]
    d = 2 if len(digits) in (4, 6) else 3
    seconds = int(digits[d + 2 :] or 0)
    return sign * (int(digits[:d]) + int(digits[d : d + 2]) / 60 + seconds / 3600)


def table() -> list[str]:
    root = files("tzdata") / "zoneinfo"
    places: dict[str, str] = {}
    for line in (root / "zone.tab").read_text(encoding="utf-8").splitlines():
        if line.startswith("#"):
            continue
        _, where, zone, *_ = line.split("\t")
        m = re.fullmatch(r"([+-]\d+)([+-]\d+)", where)
        if m is None:
            raise ValueError(line)
        places[zone] = f"{round(degrees(m[1]))} {round(degrees(m[2]))}"
    out = [f"{zone} {at}" for zone, at in sorted(places.items())]
    # Older names that browsers still report, such as Asia/Calcutta: "old>new". The aliases of
    # whole countries (US/Eastern, Australia/NSW) are left out: devices report the city.
    countries = ("Australia/", "Brazil/", "Canada/", "Chile/", "Mexico/", "US/")
    for line in (root / "tzdata.zi").read_text(encoding="utf-8").splitlines():
        if line.startswith("L "):
            _, target, old = line.split()
            if old not in places and target in places and "/" in old and not old.startswith(countries):
                out.append(f"{old}>{target}")
    return out


def main() -> None:
    lines: list[str] = []
    line = ""
    for entry in table():
        if len(line) + len(entry) > 2000:
            lines.append(line)
            line = ""
        line += entry + ";"
    lines.append(line)
    body = '  var ZONES = ";" +\n' + " +\n".join(f'    "{x}"' for x in lines) + ";\n"
    js = SUN_JS.read_text(encoding="utf-8")
    new, n = BLOCK.subn(lambda m: m[1] + body + m[2], js)
    if n != 1:
        raise SystemExit("sun.js has no ZONES block")
    SUN_JS.write_text(new, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
