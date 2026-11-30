// Timeleaf's private paper on Cloudflare Pages: the site's files, plus one address, /sky.json, that tells
// a page what the weather over the reader's city is doing now (docs/proposals/0008, step 3).
//
// `timeleaf build --private` writes this file as `_private/_worker.js` with the reader's place filled in.
// Cloudflare Access stands in front of every address of the project, this one included, so only a
// logged-in reader reaches it. It asks Open-Meteo for the current weather at one fixed place (the
// page cannot choose another), keeps the answer for 15 minutes, and returns five numbers and words.
// It stores nothing about the reader and sends nothing about them on.

const PLACE = { name: "__NAME__", latitude: __LAT__, longitude: __LON__ };
const USER_AGENT = "__USER_AGENT__";
const MINUTES = 15;

// WMO weather codes (Open-Meteo's `weather_code`), in the words the paper uses and the kind of sky.
function describe(code, cloud) {
  if (code === 45 || code === 48) return ["fog", "fog"];
  if (code >= 51 && code <= 57) return ["drizzle", "rain"];
  if ((code >= 61 && code <= 67) || (code >= 80 && code <= 82)) return ["rain", "rain"];
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return ["snow", "snow"];
  if (code >= 95) return ["thunder", "rain"];
  if (cloud >= 0.85 || code === 3) return ["overcast", null];
  if (cloud >= 0.4 || code === 2) return ["some cloud", null];
  return ["clear", null];
}

async function sky(ctx) {
  const url =
    "https://api.open-meteo.com/v1/forecast?latitude=" + PLACE.latitude + "&longitude=" + PLACE.longitude +
    "&current=temperature_2m,cloud_cover,weather_code&timezone=UTC";
  const cache = caches.default;
  const key = new Request(url);
  let answer = await cache.match(key);
  if (!answer) {
    const got = await fetch(url, { headers: { "User-Agent": USER_AGENT }, redirect: "manual" });
    if (got.status !== 200) return null;
    answer = new Response(await got.text(), {
      headers: { "content-type": "application/json", "cache-control": "max-age=" + MINUTES * 60 },
    });
    ctx.waitUntil(cache.put(key, answer.clone()));
  }
  const now = (await answer.json()).current || {};
  const cloud = Math.min(1, Math.max(0, Number(now.cloud_cover) / 100));
  const temp = Number(now.temperature_2m);
  const code = Number(now.weather_code);
  if (!isFinite(cloud) || !isFinite(temp) || !isFinite(code)) return null;
  const [words, kind] = describe(code, cloud);
  return { place: PLACE.name, cloud: cloud, kind: kind, words: words, temp: Math.round(temp) };
}

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname !== "/sky.json") return env.ASSETS.fetch(request);
    let body = null;
    try {
      body = await sky(ctx);
    } catch {
      body = null;
    }
    return new Response(JSON.stringify(body || { error: "no weather" }), {
      status: body ? 200 : 503,
      headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
    });
  },
};
