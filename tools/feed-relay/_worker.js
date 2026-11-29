// Timeleaf's feed relay (docs/proposals/0006-articles-via-rss.md).
//
// Substack refuses GitHub's runners for everything under substack.com, feeds included, and answers
// Cloudflare. This function fetches one thing only, the public feed of a `<name>.substack.com`
// publication, for a caller that knows the key. It cannot be pointed at any other host or path, it
// follows no redirects, it sends Timeleaf's honest User-Agent, and Substack's "no" (403, 429) is
// passed back as it is. It stores nothing and logs nothing.
//
// `scripts/cloudflare.py relay-build` copies this file with the two placeholders filled in: the
// SHA-256 of the key (never the key) and the User-Agent. Unfilled, the key check can never pass.

const KEY_SHA256 = "__KEY_SHA256__";
const USER_AGENT = "__USER_AGENT__";
const KEY_HEADER = "x-timeleaf-key";
const HOST = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.substack\.com$/;
const MAX_BYTES = 5 * 1024 * 1024;
const XML = /^(application\/(rss\+)?xml|text\/xml)\b/i;

const plain = (status, text) =>
  new Response(text + "\n", { status, headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "no-store" } });

async function sha256(text) {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

// Compares two hashes of equal length without stopping at the first difference.
function same(a, b) {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

export default {
  async fetch(request) {
    const url = new URL(request.url);
    const key = request.headers.get(KEY_HEADER) || "";
    // Without the key this address looks empty, whatever is asked.
    if (!/^[0-9a-f]{64}$/.test(KEY_SHA256) || !key || !same(await sha256(key), KEY_SHA256)) {
      return plain(404, "Not found");
    }
    if (request.method !== "GET" || url.pathname !== "/feed") {
      return plain(404, "Not found");
    }
    const params = [...url.searchParams.keys()];
    const host = url.searchParams.get("host") || "";
    if (params.length !== 1 || params[0] !== "host" || !HOST.test(host)) {
      return plain(400, "Only ?host=<name>.substack.com");
    }

    let answer;
    try {
      answer = await fetch(`https://${host}/feed`, {
        redirect: "manual",
        headers: { "User-Agent": USER_AGENT, Accept: "application/rss+xml, application/xml;q=0.9, text/xml;q=0.8" },
      });
    } catch {
      return plain(502, "The feed did not answer");
    }
    if (answer.status !== 200) {
      // 403, 404, 429 and the like go back unchanged; a redirect is not followed and counts as no feed.
      const status = answer.status >= 400 && answer.status <= 599 ? answer.status : 502;
      return plain(status, "The feed answered " + answer.status);
    }
    if (!XML.test(answer.headers.get("content-type") || "")) {
      return plain(502, "Not a feed");
    }
    const body = await answer.arrayBuffer();
    if (body.byteLength > MAX_BYTES) {
      return plain(502, "The feed is too large");
    }
    return new Response(body, {
      status: 200,
      headers: { "content-type": "application/rss+xml; charset=utf-8", "cache-control": "no-store" },
    });
  },
};
