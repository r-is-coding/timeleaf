"""Cloudflare Pages + Access for the private paper (docs/adr/0006-cloudflare-pages-behind-access.md).

    python scripts/cloudflare.py ensure-project --name timeleaf
    python scripts/cloudflare.py ensure-access  --project timeleaf [--domain timeleaf.ee ...]
    python scripts/cloudflare.py verify --host timeleaf.pages.dev [--host ...]
    python scripts/cloudflare.py verify-deployment --project timeleaf
    python scripts/cloudflare.py prune-deployments --project timeleaf --keep 10
    python scripts/cloudflare.py attach-domain --project timeleaf --domain timeleaf.ee
    python scripts/cloudflare.py detach-domain --project timeleaf --domain timeleaf.ee
    python scripts/cloudflare.py relay-build --out DIR          (the feed relay, proposal 0006)
    python scripts/cloudflare.py verify-relay --project timeleaf-feeds

Reads CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN and READER_EMAILS (comma-separated) from the
environment, and FEED_RELAY_KEY for the two relay commands. It never prints any of them: API error
messages are scrubbed of them before they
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
import hashlib
import json
import math
import os
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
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
# The weather now (proposal 0008): a function of the private site, behind the same login.
SKY_PATH = "/sky.json"
PATHS = ("/", DEEP_PATH, SKY_PATH)
LOGIN_SUFFIX = ".cloudflareaccess.com"
LOGIN_PATH = "/cdn-cgi/access/login"
MAX_PAGES = 200

# The feed relay (tools/feed-relay/_worker.js): a second, tiny Pages project that is not behind Access,
# because a workflow cannot log in by email. It answers only to a key.
RELAY_TEMPLATE = Path(__file__).resolve().parent.parent / "tools/feed-relay/_worker.js"
RELAY_HASH_MARK = "__KEY_SHA256__"
RELAY_UA_MARK = "__USER_AGENT__"
RELAY_KEY_HEADER = "X-Timeleaf-Key"
MIN_RELAY_KEY = 32

HOSTNAME = re.compile(r"(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}")
EMAIL = re.compile(r"[a-z0-9.!#$%&'+/=?^_`{|}~-]+@(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,24}")

Json = dict[str, Any]


class CloudflareError(Exception):
    """Something Cloudflare said no to, or a setting that is missing. The message is safe to print."""


def scrub(text: str, secrets: Sequence[str]) -> str:
    for s in sorted({s for s in secrets if s}, key=len, reverse=True):
        text = re.sub(re.escape(s), "***", text, flags=re.IGNORECASE)
    return text


def reader_emails(raw: str) -> list[str]:
    """READER_EMAILS as a sorted list without duplicates.

    Addresses are separated by commas (spaces and new lines around them are fine). Anything else,
    such as a semicolon, a name in front of an address or a wildcard, is refused, so that a typing
    slip can never turn into a rule that lets in someone else or nobody.
    """
    emails = sorted({e for e in re.split(r"[,\s]+", raw.strip().lower()) if e})
    if not emails:
        raise CloudflareError("READER_EMAILS is empty: refusing to set up Access with nobody allowed in")
    if not all(EMAIL.fullmatch(e) for e in emails):
        raise CloudflareError(
            "READER_EMAILS must be plain email addresses separated by commas "
            "(no semicolons, names, brackets or wildcards)"
        )
    return emails


def hostname(value: str) -> str:
    host = value.strip().lower().rstrip(".")
    if not HOSTNAME.fullmatch(host):
        raise CloudflareError("a domain name is not a plain host name like timeleaf.ee")
    return host


class Api:
    """The account's corner of the Cloudflare API: one bearer token, the usual result envelope."""

    def __init__(self, account_id: str, token: str, client: httpx.Client, secrets: Sequence[str] = ()):
        self.account = f"/accounts/{quote(account_id, safe='')}"
        self.client = client
        self.headers = {"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT}
        self.secrets = [account_id, token, *secrets]

    def send(
        self,
        method: str,
        path: str,
        *,
        body: Json | None = None,
        params: Mapping[str, str | int] | None = None,
        missing_ok: bool = False,
    ) -> Json | None:
        """The whole answer of one call. With ``missing_ok``, a 404 answers None instead of raising."""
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
            return env
        errors = env.get("errors")
        said = "; ".join(
            f"{e.get('code')}: {e.get('message')}"
            for e in (errors if isinstance(errors, list) else [])
            if isinstance(e, dict)
        )
        raise CloudflareError(scrub(f"{method} {path}: HTTP {r.status_code} {said}".rstrip(), self.secrets))

    def call(
        self,
        method: str,
        path: str,
        *,
        body: Json | None = None,
        params: Mapping[str, str | int] | None = None,
        missing_ok: bool = False,
    ) -> Any:
        """The ``result`` of one call."""
        env = self.send(method, path, body=body, params=params, missing_ok=missing_ok)
        return None if env is None else env.get("result")

    def every(self, path: str, per_page: int = 100) -> list[Json]:
        """All pages of a list endpoint, as counted by Cloudflare in ``result_info.total_pages``.

        Every list used here takes ``page`` and ``per_page`` and answers with ``result_info``
        (count, page, per_page, total_count, total_pages). A short page is not taken as the end:
        a list cut off early could hide a duplicate application or a second policy. If the answer
        carries no count at all, reading goes on until a page comes back empty, or comes back the
        same as the one before (an endpoint that does not page).
        """
        out: list[Json] = []
        previous: list[Json] | None = None
        for page in range(1, MAX_PAGES + 1):
            env = self.send("GET", path, params={"page": page, "per_page": per_page}) or {}
            got = env.get("result")
            rows = [x for x in got if isinstance(x, dict)] if isinstance(got, list) else []
            info = env.get("result_info")
            info = info if isinstance(info, dict) else {}
            pages, total = info.get("total_pages"), info.get("total_count")
            if not isinstance(pages, int | float) and isinstance(total, int | float):
                pages = math.ceil(total / per_page)
            if not isinstance(pages, int | float) and (not rows or rows == previous):
                return out
            out += rows
            previous = rows
            if isinstance(pages, int | float) and page >= pages:
                return out
        raise CloudflareError(
            f"GET {path}: more than {MAX_PAGES} pages; refusing to work from a partial list"
        )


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


def attached_domains(project: Json, own: str) -> list[str]:
    """The custom domains attached to the project (``domains`` in the project, minus its own address).

    These are guarded and checked whether or not anyone remembered to pass ``--domain``: what is
    attached is what can serve the paper. A name that is not a plain host name stops the run.
    """
    found = project.get("domains")
    names = {hostname(d) for d in (found if isinstance(found, list) else []) if isinstance(d, str)}
    return sorted(d for d in names if d != own and not d.endswith(".pages.dev"))


def project_addresses(api: Api, name: str) -> tuple[str, list[str]]:
    """(the project's pages.dev address, its attached custom domains), from the API."""
    found = api.call("GET", f"/pages/projects/{quote(name, safe='')}", missing_ok=True)
    project = found if isinstance(found, dict) else None
    own = pages_host(project, name)
    return own, attached_domains(project or {}, own)


def deployments(api: Api, project: str) -> list[Json]:
    """Every deployment of the project, newest first.

    GET /accounts/{account_id}/pages/projects/{project_name}/deployments   (Pages Read or Write)
    https://developers.cloudflare.com/api/resources/pages/subresources/projects/subresources/deployments/methods/list/
    Each has ``id``, ``short_id``, ``url`` (like https://f64788e9.name.pages.dev), ``environment``
    and ``created_on``.
    """
    rows = api.every(f"/pages/projects/{quote(project, safe='')}/deployments", per_page=25)
    return sorted(rows, key=lambda d: str(d.get("created_on") or ""), reverse=True)


def delete_deployment(api: Api, project: str, deployment_id: str) -> None:
    """DELETE /accounts/{account_id}/pages/projects/{project_name}/deployments/{deployment_id}?force=true

    https://developers.cloudflare.com/api/resources/pages/subresources/projects/subresources/deployments/methods/delete/
    ``force`` allows deleting a deployment that has an alias. UNVERIFIED: whether Cloudflare lets
    the live production deployment be deleted; if it refuses, the caller is told.
    """
    path = f"/pages/projects/{quote(project, safe='')}/deployments/{quote(deployment_id, safe='')}"
    api.call("DELETE", path, params={"force": "true"})


def ensure_project(api: Api, name: str) -> tuple[str, str, list[str], bool]:
    """Create the Pages project for direct uploads if it is not there.

    Returns (what happened, its address, its attached custom domains, whether it has a deployment).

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
        own = pages_host(have, name)
        return "exists", own, attached_domains(have, own), bool(deployments(api, name))
    made = api.call("POST", "/pages/projects", body={"name": name, "production_branch": "main"})
    return "created", pages_host(made if isinstance(made, dict) else None, name), [], False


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


def prune_deployments(api: Api, project: str, keep: int) -> str:
    """Delete all but the newest ``keep`` deployments.

    Every deployment stays readable at its own address (behind the login) until it is deleted, so
    taking an article down means deleting the deployments that hold it; and a project with more
    than 100 deployments cannot be deleted at all
    (https://developers.cloudflare.com/pages/platform/known-issues/).
    """
    old = deployments(api, project)[max(0, keep) :]
    failed = 0
    for d in old:
        try:
            delete_deployment(api, project, str(d.get("id") or ""))
        except CloudflareError:
            failed += 1
    if failed:
        raise CloudflareError(f"{failed} of {len(old)} old deployment(s) could not be deleted")
    return f"deleted {len(old)} old deployment(s), kept the newest {max(0, keep)}"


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


def ensure_app(api: Api, apps: Sequence[Json], want: Json) -> tuple[str, str | None]:
    """Create the application for ``want["domain"]``, or put it back the way it should be.

    Returns (what happened, the id of an application that existed before this run).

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
        return "created", None
    app_id = found[0].get("id")
    if not isinstance(app_id, str):
        raise CloudflareError(f"the Access application for {host} has no id")
    if _shape(found[0]) == _shape(want):
        return "unchanged", app_id
    api.call("PUT", f"/access/apps/{quote(app_id, safe='')}", body=want)
    return "corrected", app_id


def revoke_sessions(api: Api, app_ids: Sequence[str]) -> int:
    """End every session of these applications, so a reader taken off the list is out now, not in a month.

    POST /accounts/{account_id}/access/apps/{app_id}/revoke_tokens   (Access: Apps and Policies Write)
    "Revokes all tokens issued for an application."
    https://developers.cloudflare.com/api/resources/zero_trust/subresources/access/subresources/applications/methods/revoke_tokens/
    Returns how many applications could not be revoked.
    """
    failed = 0
    for app_id in app_ids:
        try:
            api.call("POST", f"/access/apps/{quote(app_id, safe='')}/revoke_tokens")
        except CloudflareError:
            failed += 1
    return failed


def ensure_access(
    api: Api, project: str, domains: Sequence[str], emails: Sequence[str], *, acme_exception: bool = True
) -> list[str]:
    """Put every address of the project behind a login by one-time PIN. Returns report lines.

    Every Pages project answers on ``<project>.pages.dev`` and on ``<anything>.<project>.pages.dev``
    for previews, whether or not a custom domain is attached, so both need their own application
    (https://developers.cloudflare.com/pages/platform/known-issues/). Custom domains are the ones
    attached to the project, as the API lists them, plus any named with ``--domain``.
    """
    own, attached = project_addresses(api, project)
    custom = sorted({*attached, *(hostname(d) for d in domains)})
    idp_id, idp_did = ensure_otp(api)
    policy_id, policy_did = ensure_policy(api, emails)
    report = [f"one-time PIN login: {idp_did}", f"policy for {len(emails)} reader(s): {policy_did}"]
    apps = api.every("/access/apps")
    existing: list[str] = []
    for host in (own, f"*.{own}", *custom):
        want = app_body(host, policy_id, idp_id, acme_exception=host in custom and acme_exception)
        did, app_id = ensure_app(api, apps, want)
        report.append(f"application {host}: {did}")
        if app_id:
            existing.append(app_id)
    if policy_did == "corrected":
        # The list of readers changed: whoever was taken off it must not keep a month-long session.
        failed = revoke_sessions(api, existing)
        report.append(f"sessions ended on {len(existing) - failed} application(s)")
        if failed:
            print("\n".join(report))
            raise CloudflareError(
                f"the policy was corrected, but sessions could not be ended on {failed} application(s). "
                "End them by hand: Zero Trust → Access → Applications → the application → "
                "Revoke existing tokens"
            )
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
    paths: Sequence[str] = PATHS,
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


def deployment_host(deployment: Json, own: str) -> str:
    """The deployment's own address, which must be one label under the project's address."""
    host = (urlsplit(str(deployment.get("url") or "")).hostname or "").lower()
    if not re.fullmatch(r"[a-z0-9-]+\." + re.escape(own), host):
        raise CloudflareError("the newest deployment has no address under the project's own; cannot check it")
    return host


def verify_deployment(
    api: Api,
    client: httpx.Client,
    project: str,
    *,
    attempts: int = 1,
    wait: float = 10.0,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[list[str], list[str]]:
    """After an upload: check the project's address, the new deployment's own address and every
    attached domain from outside. Returns (addresses checked, problems).

    The deployment's address comes from the API, not from the uploader's output. If there is no
    deployment or it has no address, that is an error: an upload that cannot be checked has failed.
    If any address answers without the login, the new deployment is deleted (as far as Cloudflare
    allows) before the problems are returned.
    """
    own, domains = project_addresses(api, project)
    found = deployments(api, project)
    if not found:
        raise CloudflareError(f"Pages project {project} has no deployment to check")
    newest = found[0]
    hosts = [own, deployment_host(newest, own), *domains]
    problems = verify(client, hosts, attempts=attempts, wait=wait, sleep=sleep)
    if problems:
        try:
            delete_deployment(api, project, str(newest.get("id") or ""))
            problems.append("the new deployment was deleted")
        except CloudflareError as e:
            problems.append(f"the new deployment could NOT be deleted ({e}); take it down by hand")
    return hosts, problems


# --------------------------------------------------------------------------- the feed relay


def relay_key(env: Mapping[str, str]) -> str:
    key = env.get("FEED_RELAY_KEY", "").strip()
    if len(key) < MIN_RELAY_KEY:
        raise CloudflareError(f"FEED_RELAY_KEY must be set, and at least {MIN_RELAY_KEY} characters long")
    return key


def relay_build(template: Path, out: Path, key: str, user_agent: str) -> Path:
    """Write the relay's ``_worker.js`` into ``out`` with the key's SHA-256 and the User-Agent filled in.

    Only the hash is written, so neither the uploaded file nor Cloudflare ever holds the key itself.
    """
    source = template.read_text(encoding="utf-8")
    for mark in (RELAY_HASH_MARK, RELAY_UA_MARK):
        if source.count(f'"{mark}"') != 1:
            raise CloudflareError(f'{template.name}: expected exactly one "{mark}"')
    if '"' in user_agent or "\\" in user_agent or "\n" in user_agent:
        raise CloudflareError("the User-Agent cannot be written into the relay")
    digest = hashlib.sha256(key.encode()).hexdigest()
    out.mkdir(parents=True, exist_ok=True)
    target = out / "_worker.js"
    target.write_text(
        source.replace(RELAY_HASH_MARK, digest).replace(RELAY_UA_MARK, user_agent),
        encoding="utf-8",
        newline="\n",
    )
    return target


def verify_relay(
    client: httpx.Client,
    host: str,
    key: str,
    *,
    attempts: int = 1,
    wait: float = 10.0,
    sleep: Callable[[float], None] = time.sleep,
) -> list[str]:
    """What is wrong with the relay at ``host``, seen from outside; an empty list means it is locked.

    Without the right key every request must get 404. With it, a host that is not
    ``<name>.substack.com`` must be refused with 400, which also shows the key is the deployed one.
    No request here reaches Substack.
    """
    host = hostname(host)
    good, wrong = {RELAY_KEY_HEADER: key}, {RELAY_KEY_HEADER: "x" * len(key)}
    feed = "/feed?host=example.substack.com"
    checks: tuple[tuple[str, Mapping[str, str], int, str], ...] = (
        (feed, {}, 404, "a feed without the key"),
        (feed, wrong, 404, "a feed with a wrong key"),
        ("/", {}, 404, "the front page without the key"),
        ("/feed?host=example.com", good, 400, "another site"),
        ("/feed?host=example.substack.com.example.org", good, 400, "a look-alike host"),
        ("/feed?host=example.substack.com&path=/api", good, 400, "an extra parameter"),
        ("/api/v1/archive?host=example.substack.com", good, 404, "another path"),
    )
    problems: list[str] = []
    for attempt in range(max(1, attempts)):
        problems = []
        for path, headers, want, what in checks:
            try:
                r = client.get(
                    f"https://{host}{path}",
                    headers={"User-Agent": USER_AGENT, **headers},
                    follow_redirects=False,
                )
                if r.status_code != want:
                    problems.append(f"{host}: {what} got HTTP {r.status_code}, expected {want}")
            except httpx.HTTPError as e:
                problems.append(f"{host}: {what}: {type(e).__name__}")
        if not problems:
            break
        if attempt + 1 < max(1, attempts):
            sleep(wait)
    return problems


# --------------------------------------------------------------------------- command line


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cloudflare.py", description=(__doc__ or "").split("\n", 1)[0])
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("ensure-project", help="Create the Pages project if it is missing")
    s.add_argument("--name", required=True)

    s = sub.add_parser("ensure-access", help="Put every address of the project behind a login")
    s.add_argument("--project", required=True)
    s.add_argument(
        "--domain",
        action="append",
        default=[],
        help="A custom domain to guard as well as the attached ones; repeat for more",
    )
    s.add_argument(
        "--no-acme-exception",
        action="store_true",
        help=f"Do not leave {ACME_PATH} public on custom domains",
    )

    s = sub.add_parser("verify", help="Check that addresses show a login, not the paper")
    s.add_argument("--host", action="append", required=True)
    s.add_argument("--path", action="append", default=[], help=f"Default: {', '.join(PATHS)}")

    v = sub.add_parser("verify-deployment", help="After an upload: check every address, delete on failure")
    v.add_argument("--project", required=True)
    for each in (s, v):
        each.add_argument("--attempts", type=int, default=1)
        each.add_argument("--wait", type=float, default=10.0, help="Seconds between attempts")

    s = sub.add_parser("prune-deployments", help="Delete all but the newest deployments")
    s.add_argument("--project", required=True)
    s.add_argument("--keep", type=int, required=True)

    s = sub.add_parser("relay-build", help="Write the feed relay, with the key's hash, into a folder")
    s.add_argument("--out", required=True, type=Path)

    s = sub.add_parser("verify-relay", help="Check that the feed relay answers only to its key")
    s.add_argument("--project", required=True)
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
    # Whatever the command, an error message must not carry a reader's address or a key into a log.
    readers = [e for e in re.split(r"[,;\s]+", env.get("READER_EMAILS", "")) if e]
    relay = [k for k in (env.get("FEED_RELAY_KEY", "").strip(),) if k]
    return Api(account, token, client, [*readers, *relay])


def _report_lock(hosts: Sequence[str], problems: Sequence[str]) -> int:
    for p in problems:
        print(f"NOT LOCKED {p}", file=sys.stderr)
    if not problems:
        print(f"locked: {', '.join(hosts)} answer with the Access login")
    return 1 if problems else 0


def run(args: argparse.Namespace, env: Mapping[str, str], client: httpx.Client) -> int:
    if args.command == "verify":
        paths = args.path or PATHS
        return _report_lock(
            args.host, verify(client, args.host, paths, attempts=args.attempts, wait=args.wait)
        )
    if args.command == "relay-build":
        from timeleaf.fetch.http import HONEST_UA  # the relay introduces itself as capture does

        relay_build(RELAY_TEMPLATE, args.out, relay_key(env), HONEST_UA)
        print(f"feed relay written to {args.out}")
        return 0
    api = _api(env, client)
    if args.command == "verify-relay":
        host, _domains = project_addresses(api, args.project)
        problems = verify_relay(client, host, relay_key(env), attempts=args.attempts, wait=args.wait)
        for p in problems:
            print(f"RELAY NOT LOCKED {p}", file=sys.stderr)
        if not problems:
            print(f"feed relay locked: {host} answers only to its key, and only for <name>.substack.com")
            if env.get("GITHUB_OUTPUT"):  # the capture step is told where the relay is
                with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                    f.write(f"relay=https://{host}\n")
        return 1 if problems else 0
    if args.command == "verify-deployment":
        hosts, problems = verify_deployment(api, client, args.project, attempts=args.attempts, wait=args.wait)
        return _report_lock(hosts, problems)
    if args.command == "ensure-project":
        did, host, domains, deployed = ensure_project(api, args.name)
        print(f"Pages project {args.name}: {did}, at {host}, {len(domains)} custom domain(s) attached")
        if env.get("GITHUB_OUTPUT"):  # lets the workflow check the addresses Cloudflare really serves
            with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                f.write(f"host={host}\ndomains={' '.join(domains)}\ndeployed={str(deployed).lower()}\n")
    elif args.command == "ensure-access":
        emails = reader_emails(env.get("READER_EMAILS", ""))
        lines = ensure_access(
            api, args.project, args.domain, emails, acme_exception=not args.no_acme_exception
        )
        print("\n".join(lines))
    elif args.command == "prune-deployments":
        print(prune_deployments(api, args.project, args.keep))
    elif args.command == "attach-domain":
        print(f"{args.domain}: {attach_domain(api, args.project, hostname(args.domain))}")
    else:
        print(f"{args.domain}: {detach_domain(api, args.project, hostname(args.domain))}")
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
