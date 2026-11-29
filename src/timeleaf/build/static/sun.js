/* Timeleaf: day or night edition by the real sun over the reader's city (docs/DESIGN.md, "The sun").
   The only script on the site. It reads two numbers from <html data-lat data-lon>, works out where
   the sun is right now, and sets data-theme. It stores nothing, requests nothing and runs once.
   Without it the page follows the device's light or dark setting (prefers-color-scheme). */
(function (root) {
  "use strict";
  var RAD = Math.PI / 180;
  /* Sunrise and sunset are when the sun's centre is 0.833 degrees below the horizon:
     its own radius plus the bending of light in the air. */
  var HORIZON = -0.833;

  /* The sun's elevation in degrees above the horizon at (lat, lon) at an instant given in
     milliseconds since 1970 UTC. The Astronomical Almanac's low-precision formulas: good to about
     0.01 degrees of the sun's position between 1950 and 2050, far finer than a day-or-night choice needs. */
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

  if (typeof module === "object" && module.exports) {
    module.exports = { sunElevation: sunElevation, edition: edition, HORIZON: HORIZON };
  }
  if (root && root.document) {
    var el = root.document.documentElement;
    var lat = parseFloat(el.getAttribute("data-lat"));
    var lon = parseFloat(el.getAttribute("data-lon"));
    if (isFinite(lat) && isFinite(lon)) {
      el.setAttribute("data-theme", edition(lat, lon, Date.now()));
    }
  }
})(typeof window === "undefined" ? null : window);
