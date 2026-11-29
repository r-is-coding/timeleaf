// A one-off probe: can Timeleaf reach Substack from Cloudflare's network, where GitHub's runners get
// HTTP 403? It asks a fixed list of addresses with Timeleaf's honest User-Agent and returns only the
// status codes. It takes no input, so it cannot be used to fetch anything else. The workflow
// .github/workflows/probe-substack.yml deploys it to a throwaway Pages project and deletes the project
// straight after.

const UA = "timeleaf/0.1 (+https://timeleaf.ee/about)";

const TARGETS = [
  ["profile API (substack.com)", "https://substack.com/api/v1/user/richard594526/public_profile"],
  ["post API (thezvi.substack.com)", "https://thezvi.substack.com/api/v1/posts/claude-and-levent-alpoge-prove-the"],
  ["post API (artificialintelligenceact.substack.com)", "https://artificialintelligenceact.substack.com/api/v1/posts/the-eu-ai-act-newsletter-115-global"],
  ["archive API (custom domain)", "https://www.transformernews.ai/api/v1/archive?sort=new&limit=1"],
  ["RSS feed (thezvi.substack.com)", "https://thezvi.substack.com/feed"],
];

export default {
  async fetch(request) {
    if (new URL(request.url).pathname !== "/probe") {
      return new Response("Not found\n", { status: 404 });
    }
    const results = [];
    for (const [what, url] of TARGETS) {
      try {
        const r = await fetch(url, { headers: { "User-Agent": UA, Accept: "application/json, application/rss+xml;q=0.9" } });
        results.push({ what, status: r.status, server: r.headers.get("server") || "", cfMitigated: r.headers.get("cf-mitigated") || "" });
      } catch (e) {
        results.push({ what, status: "error", error: String(e && e.name ? e.name : e) });
      }
    }
    return Response.json({ from: request.cf ? request.cf.colo : "unknown", results });
  },
};
