"""Cloudflare Pages + Access for the private paper (docs/adr/0006-cloudflare-pages-behind-access.md).

    python scripts/cloudflare.py ensure-project --name timeleaf
    python scripts/cloudflare.py ensure-access  --project timeleaf [--domain timeleaf.ee ...]
    python scripts/cloudflare.py verify --host timeleaf.pages.dev [--host ...]
    python scripts/cloudflare.py attach-domain --project timeleaf --domain timeleaf.ee
    python scripts/cloudflare.py detach-domain --project timeleaf --domain timeleaf.ee

Reads CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN and READER_EMAILS (comma-separated) from the
environment. It never prints any of them: API error messages are scrubbed of all three before they
are shown, and readers are reported as a count.

API token permissions (dashboard names; the API reference calls "Edit" "Write"):
    Account · Cloudflare Pages · Edit                                    ("Pages Write")
    Account · Access: Apps and Policies · Edit                           ("Access: Apps and Policies Write")
    Account · Access: Organizations, Identity Providers, and Groups · Edit
https://developers.cloudflare.com/fundamentals/api/reference/permissions/

Every endpoint and field below was checked on 2026-11-29 against Cloudflare's API reference and the
OpenAPI schema it is generated from (https://github.com/cloudflare/api-schemas). Anything that could
not be confirmed there is marked UNVERIFIED.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

API = "https://api.cloudflare.com/client/v4"
USER_AGENT = "timeleaf-deploy/1 (+https://timeleaf.ee/about)"

POLICY_NAME = "Timeleaf readers"
OTP_NAME = "One-time PIN"
# 730 hours is the dashboard's "1 month". Format per the API reference: "300ms" or "2h45m".
SESSION = "730h"
# Pages validates a custom domain over HTTP, and Cloudflare's guide says a redirect to Access blocks
# it (https://developers.cloudflare.com/pages/configuration/debugging-pages/). The static site has
# nothing under this path, so leaving it public shows nobody anything. The ``overrides`` field is in
# the API reference; UNVERIFIED: that this exception is enough for validation to pass with Access on.
ACME_PATH = "/.well-known/acme-challenge/*"
# The first edition's first reading-room page: the kind of page that must never be public.
DEEP_PATH = "/read/2026-11-27/1/"
LOGIN_SUFFIX = ".cloudflareaccess.com"
LOGIN_PATH = "/cdn-cgi/access/login"

Json = dict[str, Any]


class CloudflareError(Exception):
    """Something Cloudflare said no to, or a setting that is missing. The message is safe to print."""


def scrub(text: str, secrets: Sequence[str]) -> str:
    for s in sorted({s for s in secrets if s}, key=len, reverse=True):
        text = re.sub(re.escape(s), "***", text, flags=re.IGNORECASE)
    return text


def reader_emails(raw: str) -> list[str]:
    """READER_EMAILS as a sorted list without duplicates. Raises if it is empty or not addresses."""
    emails = sorted({e.strip().lower() for e in raw.split(",") if e.strip()})
    if not emails:
        raise CloudflareError("READER_EMAILS is empty: refusing to set up Access with nobody allowed in")
    for e in emails:
        name, at, host = e.partition("@")
        if not (name and at and "." in host) or any(c.isspace() or c == "*" for c in e):
            raise CloudflareError("READER_EMAILS has an entry that is not one email address")
    return emails


class Api:
    """The account's corner of the Cloudflare API: one bearer token, the usual result envelope."""

    def __init__(self, account_id: str, token: str, client: httpx.Client, secrets: Sequence[str] = ()):
        self.account = f"/accounts/{quote(account_id, safe='')}"
        self.client = client
        self.headers = {"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT}
        self.secrets = [account_id, token, *secrets]

    def call(
        self,
        method: str,
        path: str,
        *,
        body: Json | None = None,
        params: Mapping[str, str | int] | None = None,
        missing_ok: bool = False,
    ) -> Any:
        """The ``result`` of one call. With ``missing_ok``, a 404 answers None instead of raising."""
        try:
            r = self.client.request(
                method, API + self.account + path, json=body, params=params, headers=self.headers
            )
        except httpx.HTTPError as e:
            raise CloudflareError(f"{method} {path}: {type(e).__name__}") from None
        if r.status_code == 404 and missing_ok:
            return None
        try:
            env = r.json()
        except ValueError:
            env = {}
        if not isinstance(env, dict):
            env = {}
        if r.is_success and env.get("success") is True:
            return env.get("result")
        errors = env.get("errors")
        said = "; ".join(
            f"{e.get('code')}: {e.get('message')}"
            for e in (errors if isinstance(errors, list) else [])
            if isinstance(e, dict)
        )
        raise CloudflareError(scrub(f"{method} {path}: HTTP {r.status_code} {said}".rstrip(), self.secrets))

    def every(self, path: str, per_page: int = 100) -> list[Json]:
        """All pages of a list endpoint (``page`` and ``per_page`` are common to every list used here)."""
        out: list[Json] = []
        for page in range(1, 51):
            got = self.call("GET", path, params={"page": page, "per_page": per_page})
            rows = [x for x in got if isinstance(x, dict)] if isinstance(got, list) else []
            out += rows
            if len(rows) < per_page:
                break
        return out


# --------------------------------------------------------------------------- Pages


def pages_host(project: Json | None, name: str) -> str:
    """The project's own address, as Cloudflare reports it in ``subdomain`` (like "name.pages.dev").

    It is read from the API and never guessed from the name: when ``<name>.pages.dev`` is already
    someone else's, Cloudflare gives the project a different address, and the login has to guard
    that one.
    """
    host = project.get("subdomain") if project else None
    if not (isinstance(host, str) and re.fullmatch(r"[a-z0-9-]+\.pages\.dev", host.lower())):
        raise CloudflareError(f"Pages project {name} is missing, or Cloudflare gave no address for it")
    return host.lower()


def ensure_project(api: Api, name: str) -> tuple[str, str]:
    """Create the Pages project for direct uploads if it is not there. Returns (what happened, address).

    GET  /accounts/{account_id}/pages/projects/{project_name}   (Pages Read or Write)
    https://developers.cloudflare.com/api/resources/pages/subresources/projects/methods/get/
    POST /accounts/{account_id}/pages/projects                  (Pages Write)
    https://developers.cloudflare.com/api/resources/pages/subresources/projects/methods/create/
    Required body fields are ``name`` and ``production_branch``; leaving ``source`` out makes it a
    direct-upload project. UNVERIFIED: the reference documents a missing project only as "4XX"; a
    404 is taken to mean "not there", and any other failure stops the run.
    """
    have = api.call("GET", f"/pages/projects/{quote(name, safe='')}", missing_ok=True)
    if isinstance(have, dict):
        return "exists", pages_host(have, name)
    made = api.call("POST", "/pages/projects", body={"name": name, "production_branch": "main"})
    return "created", pages_host(made if isinstance(made, dict) else None, name)


def attach_domain(api: Api, project: str, domain: str) -> str:
    """Add a custom domain to the project if it is not attached. Returns "attached" or its status.

    GET  /accounts/{account_id}/pages/projects/{project_name}/domains/{domain_name}
    POST /accounts/{account_id}/pages/projects/{project_name}/domains   body {"name": "<fqdn>"}
    https://developers.cloudflare.com/api/resources/pages/subresources/projects/subresources/domains/methods/create/
    ``status`` is one of initializing, pending, active, deactivated, blocked, error.
    UNVERIFIED: whether a domain added through the API gets its DNS record created for it, as the
    dashboard does (https://developers.cloudflare.com/pages/configuration/custom-domains/). The
    runbook therefore checks the records by hand.
    """
    base = f"/pages/projects/{quote(project, safe='')}/domains"
    got = api.call("GET", f"{base}/{quote(domain, safe='')}", missing_ok=True)
    if isinstance(got, dict):
        return f"already attached, status {got.get('status', 'unknown')}"
    api.call("POST", base, body={"name": domain})
    return "attached"


def detach_domain(api: Api, project: str, domain: str) -> str:
    """Remove a custom domain from the project.

    DELETE /accounts/{account_id}/pages/projects/{project_name}/domains/{domain_name}   (Pages Write)
    https://developers.cloudflare.com/api/resources/pages/subresources/projects/subresources/domains/methods/delete/
    """
    path = f"/pages/projects/{quote(project, safe='')}/domains/{quote(domain, safe='')}"
    if api.call("GET", path, missing_ok=True) is None:
        return "not attached"
    api.call("DELETE", path)
    return "detached"


# --------------------------------------------------------------------------- Access


def ensure_otp(api: Api) -> tuple[str, str]:
    """The id of the account's one-time PIN login method, adding it if it is missing.

    GET  /accounts/{account_id}/access/identity_providers
    POST /accounts/{account_id}/access/identity_providers   body {"name", "type": "onetimepin", "config": {}}
    (Access: Organizations, Identity Providers, and Groups Read / Write)
    https://developers.cloudflare.com/cloudflare-one/integrations/identity-providers/one-time-pin/
    A new Zero Trust organisation no longer has one-time PIN turned on, so it has to be added.
    """
    for idp in api.every("/access/identity_providers"):
        if idp.get("type") == "onetimepin" and isinstance(idp.get("id"), str):
            return idp["id"], "exists"
    made = api.call(
        "POST", "/access/identity_providers", body={"name": OTP_NAME, "type": "onetimepin", "config": {}}
    )
    if not (isinstance(made, dict) and isinstance(made.get("id"), str)):
        raise CloudflareError("adding the one-time PIN login method returned no id")
    return made["id"], "created"


def policy_body(emails: Sequence[str]) -> Json:
    return {
        "name": POLICY_NAME,
        "decision": "allow",
        "include": [{"email": {"email": e}} for e in emails],
        "exclude": [],
        "require": [],
    }


def _rules(rules: Any) -> list[str]:
    return sorted(json.dumps(r, sort_keys=True) for r in (rules if isinstance(rules, list) else []))


def _same_policy(have: Json, want: Json) -> bool:
    return (
        have.get("name") == want["name"]
        and have.get("decision") == want["decision"]
        and all(_rules(have.get(k)) == _rules(want[k]) for k in ("include", "exclude", "require"))
    )


def ensure_policy(api: Api, emails: Sequence[str]) -> tuple[str, str]:
    """One reusable Allow policy for exactly these addresses, shared by every application.

    GET  /accounts/{account_id}/access/policies
    POST /accounts/{account_id}/access/policies              required: name, decision, include
    PUT  /accounts/{account_id}/access/policies/{policy_id}
    (Access: Apps and Policies Read / Write)
    https://developers.cloudflare.com/api/resources/zero_trust/subresources/access/subresources/policies/methods/create/
    An include rule for one address is ``{"email": {"email": "<address>"}}``.
    """
    want = policy_body(emails)
    found = [p for p in api.every("/access/policies") if p.get("name") == POLICY_NAME]
    if len(found) > 1:
        raise CloudflareError(f"{len(found)} Access policies are named {POLICY_NAME!r}; keep one")
    if not found:
        made = api.call("POST", "/access/policies", body=want)
        if not (isinstance(made, dict) and isinstance(made.get("id"), str)):
            raise CloudflareError("creating the Access policy returned no id")
        return made["id"], "created"
    have = found[0]
    pid = have.get("id")
    if not isinstance(pid, str):
        raise CloudflareError("the Access policy has no id")
    if _same_policy(have, want):
        return pid, "unchanged"
    api.call("PUT", f"/access/policies/{quote(pid, safe='')}", body=want)
    return pid, "corrected"


def app_body(host: str, policy_id: str, idp_id: str, *, acme_exception: bool) -> Json:
    """A self-hosted application for one hostname (``*`` matches one subdomain level).

    Fields per https://developers.cloudflare.com/api/resources/zero_trust/subresources/access/subresources/applications/methods/create/
    ``type`` and ``domain`` are required; ``destinations`` supersedes ``self_hosted_domains``;
    ``auto_redirect_to_identity`` needs exactly one entry in ``allowed_idps``; ``policies`` takes
    links to reusable policies. Wildcards:
    https://developers.cloudflare.com/cloudflare-one/access-controls/policies/app-paths/
    """
    destination: Json = {"type": "public", "uri": host}
    if acme_exception:
        destination["overrides"] = [{"path_pattern": ACME_PATH, "behavior": "public"}]
    return {
        "type": "self_hosted",
        "name": f"Timeleaf ({host})",
        "domain": host,
        "destinations": [destination],
        "session_duration": SESSION,
        "allowed_idps": [idp_id],
        "auto_redirect_to_identity": True,
        "app_launcher_visible": False,
        "policies": [{"id": policy_id, "precedence": 1}],
    }


def _shape(app: Json) -> Json:
    """The settings of an application that this script decides, in one comparable form."""
    destinations = []
    for d in app.get("destinations") or []:
        if isinstance(d, dict):
            overrides = [
                (o.get("path_pattern"), o.get("behavior"))
                for o in d.get("overrides") or []
                if isinstance(o, dict)
            ]
            destinations.append((d.get("type"), d.get("uri"), overrides))
    policies = [p.get("id") if isinstance(p, dict) else p for p in app.get("policies") or []]
    keys = ("type", "name", "domain", "session_duration", "auto_redirect_to_identity", "app_launcher_visible")
    return {
        **{k: app.get(k) for k in keys},
        "allowed_idps": list(app.get("allowed_idps") or []),
        "destinations": destinations,
        "policies": policies,
    }


def ensure_app(api: Api, apps: Sequence[Json], want: Json) -> str:
    """Create the application for ``want["domain"]``, or put it back the way it should be.

    GET  /accounts/{account_id}/access/apps
    POST /accounts/{account_id}/access/apps
    PUT  /accounts/{account_id}/access/apps/{app_id}
    (Access: Apps and Policies Read / Write)
    https://developers.cloudflare.com/api/resources/zero_trust/subresources/access/subresources/applications/methods/update/
    """
    host = want["domain"]
    found = [a for a in apps if a.get("type") == "self_hosted" and a.get("domain") == host]
    if len(found) > 1:
        raise CloudflareError(f"{len(found)} Access applications cover {host}; keep one")
    if not found:
        api.call("POST", "/access/apps", body=want)
        return "created"
    if _shape(found[0]) == _shape(want):
        return "unchanged"
    app_id = found[0].get("id")
    if not isinstance(app_id, str):
        raise CloudflareError(f"the Access application for {host} has no id")
    api.call("PUT", f"/access/apps/{quote(app_id, safe='')}", body=want)
    return "corrected"


def ensure_access(
    api: Api, project: str, domains: Sequence[str], emails: Sequence[str], *, acme_exception: bool = True
) -> list[str]:
    """Put every address of the project behind a login by one-time PIN. Returns report lines.

    Every Pages project answers on ``<project>.pages.dev`` and on ``<anything>.<project>.pages.dev``
    for previews, whether or not a custom domain is attached, so both need their own application
    (https://developers.cloudflare.com/pages/platform/known-issues/).
    """
    found = api.call("GET", f"/pages/projects/{quote(project, safe='')}", missing_ok=True)
    own = pages_host(found if isinstance(found, dict) else None, project)
    idp_id, idp_did = ensure_otp(api)
    policy_id, policy_did = ensure_policy(api, emails)
    report = [f"one-time PIN login: {idp_did}", f"policy for {len(emails)} reader(s): {policy_did}"]
    apps = api.every("/access/apps")
    for host in (own, f"*.{own}", *domains):
        custom = host in domains
        want = app_body(host, policy_id, idp_id, acme_exception=custom and acme_exception)
        report.append(f"application {host}: {ensure_app(api, apps, want)}")
    return report


# --------------------------------------------------------------------------- verify


def locked(r: httpx.Response) -> bool:
    """True only for a redirect to the Access login of some Zero Trust team.

    An address behind Access answers a visitor who is not signed in with a 302 to
    ``https://<team>.cloudflareaccess.com/cdn-cgi/access/login/<host>?kid=...``
    (https://developers.cloudflare.com/pages/configuration/debugging-pages/). Nothing else counts:
    a 403 can be Cloudflare's Browser Integrity Check refusing a script, which says nothing about
    what a browser would be shown, so a block page is not accepted as proof.
    """
    if r.status_code not in (301, 302, 303, 307, 308):
        return False
    to = urlsplit(r.headers.get("location", ""))
    host = (to.hostname or "").lower()
    return to.scheme == "https" and host.endswith(LOGIN_SUFFIX) and to.path.startswith(LOGIN_PATH)


def verify(
    client: httpx.Client,
    hosts: Sequence[str],
    paths: Sequence[str] = ("/", DEEP_PATH),
    *,
    attempts: int = 1,
    wait: float = 10.0,
    sleep: Callable[[float], None] = time.sleep,
) -> list[str]:
    """Ask each address for each path without signing in. Returns the problems; none means locked.

    A 2xx answer is content, and fails at once. Anything else that is not the login redirect (a
    network error, a 404 or 5xx from an address that is still being set up) is tried again.
    """
    problems: list[str] = []
    for host in hosts:
        for path in paths:
            last = "no answer"
            for attempt in range(1, max(1, attempts) + 1):
                try:
                    r = client.get(
                        f"https://{host}{path}", headers={"User-Agent": USER_AGENT}, follow_redirects=False
                    )
                except httpx.HTTPError as e:
                    last = type(e).__name__
                else:
                    if locked(r):
                        last = ""
                        break
                    last = f"HTTP {r.status_code}, not the Access login"
                    if r.is_success:
                        last = f"HTTP {r.status_code}: served without a login"
                        break
                if attempt < attempts:
                    sleep(wait)
            if last:
                problems.append(f"{host}{path}: {last}")
    return problems


# --------------------------------------------------------------------------- command line


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cloudflare.py", description=(__doc__ or "").split("\n", 1)[0])
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("ensure-project", help="Create the Pages project if it is missing")
    s.add_argument("--name", required=True)

    s = sub.add_parser("ensure-access", help="Put every address of the project behind a login")
    s.add_argument("--project", required=True)
    s.add_argument("--domain", action="append", default=[], help="A custom domain; repeat for more")
    s.add_argument(
        "--no-acme-exception",
        action="store_true",
        help=f"Do not leave {ACME_PATH} public on custom domains",
    )

    s = sub.add_parser("verify", help="Check that addresses show a login, not the paper")
    s.add_argument("--host", action="append", required=True)
    s.add_argument("--path", action="append", default=[], help=f"Default: / and {DEEP_PATH}")
    s.add_argument("--attempts", type=int, default=1)
    s.add_argument("--wait", type=float, default=10.0, help="Seconds between attempts")

    for name, text in (("attach-domain", "Add a custom domain"), ("detach-domain", "Remove one")):
        s = sub.add_parser(name, help=f"{text} (switch-over only; see docs/runbook.md)")
        s.add_argument("--project", required=True)
        s.add_argument("--domain", required=True)
    return p


def _api(env: Mapping[str, str], client: httpx.Client) -> Api:
    account, token = env.get("CLOUDFLARE_ACCOUNT_ID", "").strip(), env.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not (account and token):
        raise CloudflareError("CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN must be set")
    # Whatever the command, an error message must not carry a reader's address into a log.
    readers = [e.strip() for e in env.get("READER_EMAILS", "").split(",")]
    return Api(account, token, client, readers)


def run(args: argparse.Namespace, env: Mapping[str, str], client: httpx.Client) -> int:
    if args.command == "verify":
        problems = verify(
            client, args.host, args.path or ("/", DEEP_PATH), attempts=args.attempts, wait=args.wait
        )
        for p in problems:
            print(f"NOT LOCKED {p}", file=sys.stderr)
        if not problems:
            print(f"locked: {', '.join(args.host)} answer with the Access login")
        return 1 if problems else 0
    if args.command == "ensure-project":
        did, host = ensure_project(_api(env, client), args.name)
        print(f"Pages project {args.name}: {did}, at {host}")
        if env.get("GITHUB_OUTPUT"):  # lets the workflow check the address Cloudflare really gave it
            with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                f.write(f"host={host}\n")
    elif args.command == "ensure-access":
        emails = reader_emails(env.get("READER_EMAILS", ""))
        api = _api(env, client)
        lines = ensure_access(
            api, args.project, args.domain, emails, acme_exception=not args.no_acme_exception
        )
        print("\n".join(lines))
    elif args.command == "attach-domain":
        print(f"{args.domain}: {attach_domain(_api(env, client), args.project, args.domain)}")
    else:
        print(f"{args.domain}: {detach_domain(_api(env, client), args.project, args.domain)}")
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    client: httpx.Client | None = None,
) -> int:
    args = parser().parse_args(argv)
    own = client is None
    http = client or httpx.Client(timeout=30.0)
    try:
        return run(args, os.environ if env is None else env, http)
    except CloudflareError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        if own:
            http.close()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
