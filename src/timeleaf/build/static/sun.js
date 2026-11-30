/* Timeleaf: the day or night edition, and the colour of the paper, by the real sky over the reader's
   city (docs/DESIGN.md, "The sky"). The only script on the site. It reads two numbers from
   <html data-lat data-lon>, works out where the sun is right now, sets data-theme, and mixes a share of
   the sky's colour into the paper. On the private paper (<html data-sky>) it then asks the site's own
   /sky.json, once, for the weather now: the colour greys for cloud, rain, snow or fog, and one line
   says what the sky is doing. It stores nothing and asks no other site.
   Without it the page is on neutral paper and follows the device's light or dark setting. */
(function (root) {
  "use strict";
  var RAD = Math.PI / 180;
  /* Sunrise and sunset are when the sun's centre is 0.833 degrees below the horizon:
     its own radius plus the bending of light in the air. */
  var HORIZON = -0.833;

  /* The sun's elevation in degrees above the horizon at (lat, lon) at an instant given in
     milliseconds since 1970 UTC. The Astronomical Almanac's low-precision formulas: good to about
     0.01 degrees of the sun's position between 1950 and 2050, far finer than a colour needs. */
  function sunElevation(lat, lon, ms) {
    var d = ms / 86400000 - 10957.5; /* days since 2000-01-01 12:00 UTC */
    var g = (357.529 + 0.98560028 * d) * RAD; /* mean anomaly */
    var q = 280.459 + 0.98564736 * d; /* mean longitude */
    var l = (q + 1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * RAD; /* ecliptic longitude */
    var e = (23.439 - 0.00000036 * d) * RAD; /* tilt of the Earth's axis */
    var ra = Math.atan2(Math.cos(e) * Math.sin(l), Math.cos(l)); /* right ascension */
    var dec = Math.asin(Math.sin(e) * Math.sin(l)); /* declination */
    var gmst = 18.697374558 + 24.06570982441908 * d; /* Greenwich sidereal time, hours */
    var h = (gmst * 15 + lon) * RAD - ra; /* local hour angle */
    var f = lat * RAD;
    return Math.asin(Math.sin(f) * Math.sin(dec) + Math.cos(f) * Math.cos(dec) * Math.cos(h)) / RAD;
  }

  function edition(lat, lon, ms) {
    return sunElevation(lat, lon, ms) < HORIZON ? "dark" : "light";
  }

  /* The colour of a clear sky by the sun's height in degrees: night, the blue hour, the rose and
     peach of sunrise and sunset, the pale low sun, the full blue of a high one. */
  var CLEAR = [
    [-18, [9, 13, 28]], [-12, [14, 20, 44]], [-6, [32, 42, 82]], [-3, [78, 74, 120]], [-0.8, [176, 140, 160]],
    [1.5, [226, 184, 160]], [4, [186, 206, 228]], [10, [140, 184, 228]], [30, [98, 158, 224]], [60, [80, 146, 222]]
  ];
  /* What cloud, rain, snow and fog turn the sky into, by night and by day, and how far. */
  var VEIL = {
    cloud: [[34, 37, 44], [196, 201, 206], 0.92],
    rain: [[24, 27, 33], [128, 138, 147], 0.6],
    snow: [[58, 62, 72], [228, 232, 236], 0.6],
    fog: [[46, 48, 52], [208, 210, 208], 0.75]
  };
  /* The two editions' own colours, as in style.css, and the share of sky their paper takes. */
  var EDITIONS = {
    light: { paper: [238, 238, 234], ink: [23, 20, 15], accent: [185, 45, 20], share: 0.2 },
    dark: { paper: [18, 21, 28], ink: [236, 229, 213], accent: [255, 138, 107], share: 0.32 }
  };

  function mix(a, b, k) {
    return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
  }
  function smooth(a, b, x) {
    var t = Math.min(1, Math.max(0, (x - a) / (b - a)));
    return t * t * (3 - 2 * t);
  }
  function clearSky(elev) {
    var i;
    if (elev <= CLEAR[0][0]) return CLEAR[0][1];
    for (i = 1; i < CLEAR.length; i++) {
      if (elev <= CLEAR[i][0]) {
        return mix(CLEAR[i - 1][1], CLEAR[i][1], (elev - CLEAR[i - 1][0]) / (CLEAR[i][0] - CLEAR[i - 1][0]));
      }
    }
    return CLEAR[CLEAR.length - 1][1];
  }

  /* The colour of the sky, [r, g, b], for the sun's elevation and the weather, if it is known:
     { cloud: 0 to 1, kind: "rain" | "snow" | "fog" | anything else }. No weather means a clear sky. */
  function skyColour(elev, weather) {
    var day = smooth(-6, 6, elev);
    var k = weather && weather.kind;
    var kind = k === "rain" || k === "snow" || k === "fog" ? k : null;
    var cloud = weather && isFinite(weather.cloud) ? Math.min(1, Math.max(0, weather.cloud)) : 0;
    var v = VEIL.cloud;
    if (kind) cloud = Math.max(cloud, 0.85); /* it does not rain from a clear sky */
    var c = mix(clearSky(elev), mix(v[0], v[1], day), Math.pow(cloud, 1.3) * v[2]);
    if (kind) {
      v = VEIL[kind];
      c = mix(c, mix(v[0], v[1], day), v[2]);
    }
    return c;
  }

  function luminance(c) {
    function f(v) {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    }
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]);
  }
  function contrast(a, b) {
    var x = luminance(a), y = luminance(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
  }
  function hex(c) {
    var i, s = "#";
    for (i = 0; i < 3; i++) s += ("0" + Math.round(c[i]).toString(16)).slice(-2);
    return s;
  }

  /* Everything the page wears for one sky. The paper takes the edition's share of the sky's colour,
     less wherever that would bring the text under 7.5 to 1 or the accent under 4.6 to 1 (WCAG asks
     7 and 4.5). The muted ink is then the lightest one that still reads at 7.1 to 1. */
  function palette(elev, weather) {
    var theme = elev < HORIZON ? "dark" : "light";
    var ed = EDITIONS[theme], sky = skyColour(elev, weather);
    var share = ed.share, paper, wash, muted, t, w, i;
    for (i = 0; i < 24; i++) {
      paper = mix(ed.paper, sky, share);
      if (contrast(ed.ink, paper) >= 7.5 && contrast(ed.accent, paper) >= 4.6) break;
      share *= 0.85;
    }
    for (t = 0.32; t >= 0; t -= 0.02) {
      muted = mix(ed.ink, paper, t);
      if (contrast(muted, paper) >= 7.1) break;
    }
    /* Form fields and preformatted text sit on a wash: the paper, a little toward the ink, but
       never so far that the accent or the muted ink would be hard to read on it. */
    for (w = 0.06; w > 0; w -= 0.01) {
      wash = mix(paper, ed.ink, w);
      if (contrast(ed.accent, wash) >= 4.55 && contrast(muted, wash) >= 4.55) break;
    }
    if (!(w > 0)) wash = paper;
    return {
      theme: theme,
      sky: hex(sky),
      paper: hex(paper),
      wash: hex(wash),
      muted: hex(muted),
      rule: hex(mix(paper, ed.ink, 0.17))
    };
  }

  if (typeof module === "object" && module.exports) {
    module.exports = {
      sunElevation: sunElevation, edition: edition, HORIZON: HORIZON,
      skyColour: skyColour, palette: palette, contrast: contrast, EDITIONS: EDITIONS
    };
  }
  /* "Tartu · overcast, 2 °C", from /sky.json's answer; null when it is not usable. */
  function nowLine(w) {
    if (!w || typeof w.place !== "string" || typeof w.words !== "string" || !isFinite(w.temp)) return null;
    var t = Math.round(w.temp);
    return w.place + " \u00b7 " + w.words + ", " + (t < 0 ? "\u2212" + -t : t) + "\u00a0\u00b0C";
  }

  function wear(el, p) {
    el.setAttribute("data-theme", p.theme);
    if (el.style && el.style.setProperty) {
      el.style.setProperty("--sky", p.sky);
      el.style.setProperty("--paper", p.paper);
      el.style.setProperty("--wash", p.wash);
      el.style.setProperty("--muted", p.muted);
      el.style.setProperty("--rule", p.rule);
    }
  }

  if (typeof module === "object" && module.exports) {
    module.exports.nowLine = nowLine;
  }
  if (root && root.document) {
    var doc = root.document, el = doc.documentElement;
    var lat = parseFloat(el.getAttribute("data-lat"));
    var lon = parseFloat(el.getAttribute("data-lon"));
    if (isFinite(lat) && isFinite(lon)) {
      var elev = sunElevation(lat, lon, Date.now());
      wear(el, palette(elev));
      if (el.getAttribute("data-sky") === "/sky.json" && root.fetch) {
        root.fetch("/sky.json", { credentials: "same-origin" })
          .then(function (r) { return r.ok ? r.json() : null; })
          .then(function (w) {
            if (!w || !isFinite(w.cloud)) return;
            wear(el, palette(elev, { cloud: w.cloud, kind: w.kind }));
            var line = nowLine(w), spots = doc.querySelectorAll(".now"), i;
            for (i = 0; line && i < spots.length; i++) {
              spots[i].textContent = line;
              spots[i].hidden = false;
            }
          })
          .catch(function () {});
      }
    }
  }
})(typeof window === "undefined" ? null : window);
