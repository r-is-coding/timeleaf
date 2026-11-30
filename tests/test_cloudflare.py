"""scripts/cloudflare.py against an invented Cloudflare account. No network: every call is answered by
a MockTransport that keeps the account's state in memory, shaped like Cloudflare's API reference."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from scripts import cloudflare as cf

ACCOUNT = "0123456789abcdef0123456789abcdef"
BEARER = "placeholder-bearer-value"
EMAILS = "Reader.One@example.org, second@example.net"
ENV = {"CLOUDFLARE_ACCOUNT_ID": ACCOUNT, "CLOUDFLARE_API_TOKEN": BEARER, "READER_EMAILS": EMAILS}
BASE = f"/client/v4/accounts/{ACCOUNT}"
LOGIN = "https://team.cloudflareaccess.com/cdn-cgi/access/login/timeleaf.pages.dev?kid=abc&redirect_url=%2F"


def ok(result: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json={"success": True, "errors": [], "messages": [], "result": result})


PAGE_CAP = {"rows": 1000}  # a test may lower it: Cloudflare is free to send fewer rows than were asked for


def listing(rows: list[Any], request: httpx.Request) -> httpx.Response:
    """One page of a list, with the count Cloudflare sends along."""
    page, per = int(request.url.params["page"]), min(int(request.url.params["per_page"]), PAGE_CAP["rows"])
    info = {
        "page": page,
        "per_page": per,
        "total_count": len(rows),
        "total_pages": max(1, -(-len(rows) // per)),
    }
    body = {"success": True, "errors": [], "messages": [], "result": rows[(page - 1) * per : page * per]}
    return httpx.Response(200, json={**body, "result_info": info})


def fail(status: int, code: int, message: str) -> httpx.Response:
    body = {"success": False, "errors": [{"code": code, "message": message}], "messages": [], "result": None}
    return httpx.Response(status, json=body)


class FakeCloudflare:
    """Pages projects and domains, Access identity providers, reusable policies and applications."""

    def __init__(self, *, project: bool = False, address: str = "timeleaf.pages.dev") -> None:
        self.address = address
        self.projects: dict[str, dict[str, Any]] = {}
        if project:
            self.projects["timeleaf"] = {"id": "project-0", "name": "timeleaf", "subdomain": address}
        self.domains: dict[str, dict[str, Any]] = {}
        self.idps: list[dict[str, Any]] = []
        self.policies: list[dict[str, Any]] = []
        self.apps: list[dict[str, Any]] = []
        self.calls: list[tuple[str, str]] = []
        self.bodies: list[Any] = []
        self.deny: set[tuple[str, str]] = set()
        self.deployments: list[dict[str, Any]] = []
        self.revoked: list[str] = []
        self.open: set[str] = set()  # addresses that answer without a login
        self.visited: list[str] = []
        self._n = 0

    def deploy(self, short: str, created: str, url: str | None = None) -> dict[str, Any]:
        made = {
            "id": f"{short}-0000-0000",
            "short_id": short,
            "environment": "production",
            "created_on": created,
            "url": f"https://{short}.{self.address}" if url is None else url,
        }
        self.deployments.append(made)
        return made

    def visit(self, request: httpx.Request) -> httpx.Response:
        """A visitor who is not signed in."""
        assert "authorization" not in request.headers and "cookie" not in request.headers
        self.visited.append(f"{request.url.host}{request.url.path}")
        if request.url.host in self.open:
            return httpx.Response(200, text="<h1>The Loop</h1> a captured article")
        return httpx.Response(302, headers={"location": LOGIN})

    def _id(self, kind: str) -> str:
        self._n += 1
        return f"{kind}-{self._n}"

    @property
    def writes(self) -> list[tuple[str, str]]:
        return [c for c in self.calls if c[0] != "GET"]

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != "api.cloudflare.com":
            return self.visit(request)
        assert request.headers["authorization"] == f"Bearer {BEARER}"
        assert request.url.path.startswith(BASE)
        path = request.url.path.removeprefix(BASE)
        method = request.method
        body = json.loads(request.content) if request.content else None
        self.calls.append((method, path))
        self.bodies.append(body)
        if (method, path) in self.deny:
            return fail(403, 10000, f"Authentication error for {ACCOUNT} {BEARER} reader.one@example.org")
        parts = path.strip("/").split("/")
        if parts[:2] == ["pages", "projects"]:
            return self.pages(method, parts[2:], body, request)
        if parts[0] == "access":
            return self.access(method, parts[1:], body, request)
        return fail(404, 7003, "no route")  # pragma: no cover

    def pages(self, method: str, rest: list[str], body: Any, request: httpx.Request) -> httpx.Response:
        if not rest:
            assert method == "POST" and set(body) == {"name", "production_branch"}
            self.projects[body["name"]] = {**body, "id": self._id("project"), "subdomain": self.address}
            return ok(self.projects[body["name"]])
        if rest[0] not in self.projects:
            return fail(404, 8000007, "Project not found")
        if len(rest) == 1:
            assert method == "GET"
            # Cloudflare lists the project's own address among its domains.
            return ok({**self.projects[rest[0]], "domains": [self.address, *self.domains]})
        if rest[1] == "deployments":
            if len(rest) == 2:
                assert method == "GET"
                return listing(self.deployments, request)
            assert method == "DELETE" and request.url.params["force"] == "true"
            self.deployments = [d for d in self.deployments if d["id"] != rest[2]]
            return ok(None)
        assert rest[1] == "domains"
        if len(rest) == 2:
            assert method == "POST" and set(body) == {"name"}
            self.domains[body["name"]] = {"id": self._id("domain"), "name": body["name"], "status": "pending"}
            return ok(self.domains[body["name"]])
        if rest[2] not in self.domains:
            return fail(404, 8000021, "Domain not found")
        if method == "DELETE":
            del self.domains[rest[2]]
            return ok({})
        return ok(self.domains[rest[2]])

    def access(self, method: str, rest: list[str], body: Any, request: httpx.Request) -> httpx.Response:
        store = {"identity_providers": self.idps, "policies": self.policies, "apps": self.apps}[rest[0]]
        if len(rest) == 1 and method == "GET":
            return listing(store, request)
        if rest[2:] == ["revoke_tokens"]:
            assert rest[0] == "apps" and method == "POST" and body is None
            self.revoked.append(rest[1])
            return ok(True, 202)
        if len(rest) == 1:
            assert method == "POST"
            made = self.stored(rest[0], body, self._id(rest[0]))
            store.append(made)
            return ok(made, 201)
        assert method == "PUT"
        index = next(i for i, x in enumerate(store) if x["id"] == rest[1])
        store[index] = self.stored(rest[0], body, rest[1])
        return ok(store[index])

    def stored(self, kind: str, body: dict[str, Any], uid: str) -> dict[str, Any]:
        """What Cloudflare would keep and send back: extra fields, policies as whole objects."""
        if kind == "apps":
            assert body["type"] == "self_hosted" and body["domain"]
            policies = [{**p, "name": "Timeleaf readers", "decision": "allow"} for p in body["policies"]]
            return {**body, "id": uid, "aud": "a" * 16, "policies": policies, "created_at": "2026-11-29"}
        if kind == "policies":
            assert {"name", "decision", "include"} <= set(body)
            return {**body, "id": uid, "reusable": True, "app_count": 0}
        assert body == {"name": "One-time PIN", "type": "onetimepin", "config": {}}
        return {**body, "id": uid}


@pytest.fixture
def fake() -> Iterator[FakeCloudflare]:
    """An account where the Pages project already exists."""
    yield FakeCloudflare(project=True)


@pytest.fixture
def empty() -> Iterator[FakeCloudflare]:
    yield FakeCloudflare()


def run(fake: FakeCloudflare, *argv: str, env: dict[str, str] | None = None) -> int:
    with fake.client() as client:
        return cf.main(list(argv), env=ENV if env is None else env, client=client)


def no_secrets(text: str) -> None:
    for secret in (ACCOUNT, BEARER, "reader.one@example.org", "second@example.net", "Reader.One"):
        assert secret not in text


# --------------------------------------------------------------------------- ensure-project


def test_ensure_project_creates_then_finds_it(
    empty: FakeCloudflare, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    fake = empty
    assert run(fake, "ensure-project", "--name", "timeleaf") == 0
    assert fake.projects["timeleaf"]["production_branch"] == "main"
    assert fake.writes == [("POST", "/pages/projects")]
    assert "timeleaf: created, at timeleaf.pages.dev" in capsys.readouterr().out

    # In a workflow, the address is handed to the next steps.
    output = tmp_path / "github-output"
    assert run(fake, "ensure-project", "--name", "timeleaf", env={**ENV, "GITHUB_OUTPUT": str(output)}) == 0
    assert output.read_text(encoding="utf-8") == "host=timeleaf.pages.dev\ndomains=\ndeployed=false\n"
    assert len(fake.writes) == 1, "a second run must not create anything"
    out = capsys.readouterr()
    assert "timeleaf: exists, at timeleaf.pages.dev" in out.out
    no_secrets(out.out + out.err)


@pytest.mark.parametrize("address", ["", "timeleaf.pages.dev/x", "evil.example.org", "a.pages.dev\nhost=b"])
def test_an_address_that_is_not_a_pages_address_is_refused(
    address: str, capsys: pytest.CaptureFixture[str]
) -> None:
    for fake in (FakeCloudflare(address=address), FakeCloudflare(project=True, address=address)):
        assert run(fake, "ensure-project", "--name", "timeleaf") == 1
        assert run(fake, "ensure-access", "--project", "timeleaf") == 1
        assert not fake.apps and not fake.policies
    assert "gave no address" in capsys.readouterr().err


def test_access_guards_the_address_cloudflare_gave_not_the_name(capsys: pytest.CaptureFixture[str]) -> None:
    """If timeleaf.pages.dev belongs to someone else, the project lives at another address."""
    fake = FakeCloudflare(project=True, address="Timeleaf-9x2.pages.dev")
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    assert sorted(a["domain"] for a in fake.apps) == ["*.timeleaf-9x2.pages.dev", "timeleaf-9x2.pages.dev"]


def test_access_is_not_set_up_for_a_project_that_does_not_exist(
    empty: FakeCloudflare, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(empty, "ensure-access", "--project", "timeleaf") == 1
    assert empty.writes == []
    assert "Pages project timeleaf is missing" in capsys.readouterr().err


def test_api_errors_are_reported_without_secrets(
    fake: FakeCloudflare, empty: FakeCloudflare, capsys: pytest.CaptureFixture[str]
) -> None:
    empty.deny = {("POST", "/pages/projects")}
    assert run(empty, "ensure-project", "--name", "timeleaf") == 1
    err = capsys.readouterr().err
    assert "POST /pages/projects: HTTP 403 10000: Authentication error for *** ***" in err
    no_secrets(err)

    fake.deny = {("GET", "/access/identity_providers")}
    assert run(fake, "ensure-access", "--project", "timeleaf") == 1
    err = capsys.readouterr().err
    assert "HTTP 403" in err
    no_secrets(err)


def test_missing_settings_and_odd_answers(capsys: pytest.CaptureFixture[str]) -> None:
    fake = FakeCloudflare()
    assert run(fake, "ensure-project", "--name", "timeleaf", env={}) == 1
    assert "CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN must be set" in capsys.readouterr().err
    assert fake.calls == []

    def broken(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            raise httpx.ConnectError(f"cannot reach {request.url}")
        return httpx.Response(502, text="<html>bad gateway</html>")

    for argv in (
        ["ensure-project", "--name", "timeleaf"],
        ["attach-domain", "--project", "t", "--domain", "d.ee"],
    ):
        with httpx.Client(transport=httpx.MockTransport(broken)) as client:
            assert cf.main(argv, env=ENV, client=client) == 1
        assert "HTTP 502" in capsys.readouterr().err

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}")

    def not_an_envelope(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=["surprise"])

    for handler, said in ((unreachable, "ConnectError"), (not_an_envelope, "HTTP 200")):
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            assert cf.main(["ensure-project", "--name", "timeleaf"], env=ENV, client=client) == 1
        err = capsys.readouterr().err
        assert said in err
        no_secrets(err)


# --------------------------------------------------------------------------- ensure-access

HOSTS = ["timeleaf.pages.dev", "*.timeleaf.pages.dev"]


def by_host(fake: FakeCloudflare) -> dict[str, dict[str, Any]]:
    return {a["domain"]: a for a in fake.apps}


def test_ensure_access_creates_everything_once(
    fake: FakeCloudflare, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    out = capsys.readouterr()
    no_secrets(out.out + out.err)
    assert "policy for 2 reader(s): created" in out.out
    assert "application *.timeleaf.pages.dev: created" in out.out

    assert [i["type"] for i in fake.idps] == ["onetimepin"]
    [policy] = fake.policies
    assert policy["decision"] == "allow"
    assert policy["include"] == [
        {"email": {"email": "reader.one@example.org"}},
        {"email": {"email": "second@example.net"}},
    ]
    assert policy["exclude"] == [] and policy["require"] == []

    apps = by_host(fake)
    assert sorted(apps) == sorted(HOSTS)
    for host, app in apps.items():
        assert app["type"] == "self_hosted"
        assert app["session_duration"] == "730h"
        assert app["allowed_idps"] == [fake.idps[0]["id"]]
        assert app["auto_redirect_to_identity"] is True
        assert [p["id"] for p in app["policies"]] == [policy["id"]]
        assert app["destinations"] == [{"type": "public", "uri": host}]

    # A second run changes nothing and creates no duplicates.
    writes = len(fake.writes)
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    assert len(fake.writes) == writes
    assert (len(fake.idps), len(fake.policies), len(fake.apps)) == (1, 1, 2)
    out2 = capsys.readouterr().out
    assert out2.count("unchanged") == 3 and "one-time PIN login: exists" in out2


def test_ensure_access_with_custom_domains(fake: FakeCloudflare, capsys: pytest.CaptureFixture[str]) -> None:
    args = [
        "ensure-access",
        "--project",
        "timeleaf",
        "--domain",
        "timeleaf.ee",
        "--domain",
        "www.timeleaf.ee",
    ]
    assert run(fake, *args) == 0
    apps = by_host(fake)
    assert sorted(apps) == sorted([*HOSTS, "timeleaf.ee", "www.timeleaf.ee"])
    # Only custom domains leave the certificate check path open; pages.dev addresses never do.
    override = [{"path_pattern": "/.well-known/acme-challenge/*", "behavior": "public"}]
    assert apps["timeleaf.ee"]["destinations"] == [
        {"type": "public", "uri": "timeleaf.ee", "overrides": override}
    ]
    assert "overrides" not in apps["timeleaf.pages.dev"]["destinations"][0]

    # Running again without the exception is a drift, and is corrected in place.
    assert run(fake, *args, "--no-acme-exception") == 0
    apps = by_host(fake)
    assert len(apps) == 4
    assert apps["www.timeleaf.ee"]["destinations"] == [{"type": "public", "uri": "www.timeleaf.ee"}]
    assert "application timeleaf.ee: corrected" in capsys.readouterr().out


def test_drifted_policy_and_application_are_corrected(
    fake: FakeCloudflare, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    capsys.readouterr()
    policy_id = fake.policies[0]["id"]
    # Someone let a whole domain in, and gave the preview addresses a short session and a second policy.
    fake.policies[0]["include"].append({"email_domain": {"domain": "example.org"}})
    preview = by_host(fake)["*.timeleaf.pages.dev"]
    preview["session_duration"] = "24h"
    preview["policies"].append({"id": "someone-elses-policy", "precedence": 2})
    fake.calls.clear()

    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    out = capsys.readouterr().out
    assert "policy for 2 reader(s): corrected" in out
    assert "application *.timeleaf.pages.dev: corrected" in out
    assert "application timeleaf.pages.dev: unchanged" in out
    production = by_host(fake)["timeleaf.pages.dev"]
    assert fake.writes == [
        ("PUT", f"/access/policies/{policy_id}"),
        ("PUT", f"/access/apps/{preview['id']}"),
        # The reader list changed, so every existing session is ended.
        ("POST", f"/access/apps/{production['id']}/revoke_tokens"),
        ("POST", f"/access/apps/{preview['id']}/revoke_tokens"),
    ]
    assert "sessions ended on 2 application(s)" in out
    assert fake.policies[0]["id"] == policy_id
    assert fake.policies[0]["include"] == [
        {"email": {"email": "reader.one@example.org"}},
        {"email": {"email": "second@example.net"}},
    ]
    preview = by_host(fake)["*.timeleaf.pages.dev"]
    assert preview["session_duration"] == "730h"
    assert [p["id"] for p in preview["policies"]] == [policy_id]
    assert len(fake.apps) == 2

    # A reader is removed: the same policy is rewritten, not a new one made.
    fake.calls.clear()
    assert (
        run(
            fake, "ensure-access", "--project", "timeleaf", env={**ENV, "READER_EMAILS": "second@example.net"}
        )
        == 0
    )
    assert fake.writes[0] == ("PUT", f"/access/policies/{policy_id}")
    assert sorted(fake.revoked[-2:]) == sorted(a["id"] for a in fake.apps)
    assert fake.policies[0]["include"] == [{"email": {"email": "second@example.net"}}]
    assert "policy for 1 reader(s): corrected" in capsys.readouterr().out


def test_a_deny_policy_with_the_right_people_is_still_a_drift(fake: FakeCloudflare) -> None:
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    fake.policies[0]["decision"] = "bypass"
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    assert fake.policies[0]["decision"] == "allow"


@pytest.mark.parametrize(
    "emails",
    [
        "",
        " , ",
        "not-an-address",
        "a@b",
        "*@example.org",
        "a b@example.org",
        "a@example.org;b@example.org",
        "a@example.org; b@example.org",
        "Ann <a@example.org>",
        "a@@example.org",
        "a@example.org,b@exa mple.org",
    ],
)
def test_ensure_access_refuses_bad_reader_lists(
    fake: FakeCloudflare, capsys: pytest.CaptureFixture[str], emails: str
) -> None:
    assert run(fake, "ensure-access", "--project", "timeleaf", env={**ENV, "READER_EMAILS": emails}) == 1
    assert fake.calls == [], "nothing may be set up for an empty or broken reader list"
    err = capsys.readouterr().err
    assert "READER_EMAILS" in err
    if emails.strip(" ,"):
        assert emails not in err


def test_duplicates_made_by_hand_stop_the_run(
    fake: FakeCloudflare, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    fake.apps.append({**fake.apps[0], "id": "copy"})
    assert run(fake, "ensure-access", "--project", "timeleaf") == 1
    assert "2 Access applications cover timeleaf.pages.dev" in capsys.readouterr().err
    fake.policies.append({**fake.policies[0], "id": "copy"})
    assert run(fake, "ensure-access", "--project", "timeleaf") == 1
    assert "2 Access policies are named" in capsys.readouterr().err


def test_lists_are_read_to_the_last_page(fake: FakeCloudflare) -> None:
    fake.apps.extend(
        {"id": f"other-{i}", "type": "self_hosted", "domain": f"{i}.example.org"} for i in range(150)
    )
    fake.policies.extend({"id": f"p-{i}", "name": f"other {i}"} for i in range(100))
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    assert len(fake.apps) == 152 and len(fake.policies) == 101


def test_answers_without_ids_are_errors(capsys: pytest.CaptureFixture[str]) -> None:
    def no_ids(policy: dict[str, Any] | None, app: dict[str, Any] | None) -> httpx.Client:
        def handler(request: httpx.Request) -> httpx.Response:
            kind = request.url.path.rsplit("/", 1)[-1]
            if request.method == "POST":
                return ok({})
            if kind == "timeleaf":
                return ok({"name": "timeleaf", "subdomain": "timeleaf.pages.dev"})
            if kind == "identity_providers":
                return ok([{"id": "otp", "type": "onetimepin"}] if policy or app else [])
            if kind == "policies":
                return ok([policy] if policy else [])
            return ok([app] if app else [])

        return httpx.Client(transport=httpx.MockTransport(handler))

    cases = [
        (None, None, "one-time PIN login method returned no id"),
        ({"name": "x"}, None, "creating the Access policy returned no id"),
        ({"name": cf.POLICY_NAME}, None, "the Access policy has no id"),
        (
            {"name": cf.POLICY_NAME, "id": "p", **cf.policy_body(["second@example.net"])},
            {"type": "self_hosted", "domain": "timeleaf.pages.dev"},
            "the Access application for timeleaf.pages.dev has no id",
        ),
    ]
    for policy, app, said in cases:
        with no_ids(policy, app) as client:
            env = {**ENV, "READER_EMAILS": "second@example.net"}
            assert cf.main(["ensure-access", "--project", "timeleaf"], env=env, client=client) == 1
        assert said in capsys.readouterr().err


# --------------------------------------------------------------------------- domains


def test_attach_and_detach_domain(fake: FakeCloudflare, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(fake, "ensure-project", "--name", "timeleaf") == 0
    args = ["--project", "timeleaf", "--domain", "timeleaf.ee"]
    assert run(fake, "attach-domain", *args) == 0
    assert "timeleaf.ee: attached" in capsys.readouterr().out
    assert run(fake, "attach-domain", *args) == 0
    assert "timeleaf.ee: already attached, status pending" in capsys.readouterr().out
    assert list(fake.domains) == ["timeleaf.ee"]
    assert fake.writes.count(("POST", "/pages/projects/timeleaf/domains")) == 1

    assert run(fake, "detach-domain", *args) == 0
    assert "timeleaf.ee: detached" in capsys.readouterr().out
    assert fake.domains == {}
    assert run(fake, "detach-domain", *args) == 0
    assert "timeleaf.ee: not attached" in capsys.readouterr().out
    assert fake.writes.count(("DELETE", "/pages/projects/timeleaf/domains/timeleaf.ee")) == 1


# --------------------------------------------------------------------------- verify


class Site:
    """What addresses answer to a visitor who is not signed in."""

    def __init__(self, answers: dict[str, list[httpx.Response | Exception]]) -> None:
        self.answers = answers
        self.seen: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers and "cookie" not in request.headers
        assert request.headers["user-agent"].startswith("timeleaf-deploy/")
        self.seen.append(f"{request.url.host}{request.url.path}")
        queue = self.answers[request.url.host]
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


def login(location: str = LOGIN) -> httpx.Response:
    return httpx.Response(302, headers={"location": location})


def check(site: Site, *argv: str) -> int:
    with httpx.Client(transport=httpx.MockTransport(site.handle)) as client:
        return cf.main(["verify", *argv], env={}, client=client)


def test_verify_passes_when_every_address_shows_the_login(capsys: pytest.CaptureFixture[str]) -> None:
    site = Site({"timeleaf.pages.dev": [login()], "abc123.timeleaf.pages.dev": [login()]})
    assert check(site, "--host", "timeleaf.pages.dev", "--host", "abc123.timeleaf.pages.dev") == 0
    assert site.seen == [
        "timeleaf.pages.dev/",
        "timeleaf.pages.dev/read/2026-11-27/1/",
        "timeleaf.pages.dev/sky.json",
        "abc123.timeleaf.pages.dev/",
        "abc123.timeleaf.pages.dev/read/2026-11-27/1/",
        "abc123.timeleaf.pages.dev/sky.json",
    ]
    out = capsys.readouterr().out
    assert "locked: timeleaf.pages.dev, abc123.timeleaf.pages.dev" in out
    assert "team.cloudflareaccess.com" not in out


def test_verify_fails_on_a_200_and_does_not_ask_again(capsys: pytest.CaptureFixture[str]) -> None:
    page = httpx.Response(200, text="<h1>The Loop</h1> a captured article")
    site = Site({"timeleaf.pages.dev": [login()], "timeleaf.ee": [page]})
    slept: list[float] = []
    with httpx.Client(transport=httpx.MockTransport(site.handle)) as client:
        problems = cf.verify(client, ["timeleaf.pages.dev", "timeleaf.ee"], attempts=5, sleep=slept.append)
    assert problems == [
        "timeleaf.ee/: HTTP 200: served without a login",
        "timeleaf.ee/read/2026-11-27/1/: HTTP 200: served without a login",
        "timeleaf.ee/sky.json: HTTP 200: served without a login",
    ]
    assert slept == [], "content without a login is a failure at once, not something to wait out"
    assert site.seen.count("timeleaf.ee/") == 1

    assert check(site, "--host", "timeleaf.ee", "--path", "/about/") == 1
    out = capsys.readouterr()
    assert "NOT LOCKED timeleaf.ee/about/: HTTP 200" in out.err
    assert "captured article" not in out.out + out.err


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(403, text="error code: 1010"),
        httpx.Response(401),
        httpx.Response(404),
        httpx.Response(302, headers={"location": "https://example.org/cdn-cgi/access/login/x"}),
        httpx.Response(
            302, headers={"location": "https://cloudflareaccess.com.example.org/cdn-cgi/access/login"}
        ),
        httpx.Response(302, headers={"location": "http://team.cloudflareaccess.com/cdn-cgi/access/login/x"}),
        httpx.Response(302, headers={"location": "https://team.cloudflareaccess.com/somewhere-else"}),
        httpx.Response(301, headers={"location": "https://www.timeleaf.ee/"}),
        httpx.Response(302),
    ],
)
def test_verify_accepts_only_the_access_login(answer: httpx.Response) -> None:
    site = Site({"timeleaf.pages.dev": [answer]})
    assert check(site, "--host", "timeleaf.pages.dev") == 1


def test_verify_waits_for_an_address_that_is_still_being_set_up() -> None:
    site = Site({"new.pages.dev": [httpx.ConnectError("no such host"), httpx.Response(522), login()]})
    slept: list[float] = []
    with httpx.Client(transport=httpx.MockTransport(site.handle)) as client:
        assert cf.verify(client, ["new.pages.dev"], ["/"], attempts=4, wait=2.5, sleep=slept.append) == []
        assert slept == [2.5, 2.5]

        site.answers["new.pages.dev"] = [httpx.ConnectError("no such host")]
        slept.clear()
        problems = cf.verify(client, ["new.pages.dev"], ["/"], attempts=3, wait=1, sleep=slept.append)
    assert problems == ["new.pages.dev/: ConnectError"]
    assert slept == [1, 1], "no sleep after the last attempt"


def test_command_line_requires_a_command() -> None:
    with pytest.raises(SystemExit):
        cf.main([])
    with pytest.raises(SystemExit):
        cf.main(["verify"])


# --------------------------------------------------------------------------- attached means guarded


def test_an_attached_domain_is_guarded_without_being_named(
    fake: FakeCloudflare, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Protection follows the project's own list of domains, not a flag someone may forget."""
    assert run(fake, "attach-domain", "--project", "timeleaf", "--domain", "Timeleaf.ee") == 0
    assert list(fake.domains) == ["timeleaf.ee"]

    output = tmp_path / "github-output"
    assert run(fake, "ensure-project", "--name", "timeleaf", env={**ENV, "GITHUB_OUTPUT": str(output)}) == 0
    assert "domains=timeleaf.ee\n" in output.read_text(encoding="utf-8")

    assert run(fake, "ensure-access", "--project", "timeleaf") == 0  # no --domain
    apps = by_host(fake)
    assert sorted(apps) == sorted([*HOSTS, "timeleaf.ee"])
    assert apps["timeleaf.ee"]["destinations"][0]["overrides"][0]["path_pattern"].startswith("/.well-known/")
    assert "application timeleaf.ee: created" in capsys.readouterr().out

    # --domain adds to the attached ones and never replaces them.
    assert run(fake, "ensure-access", "--project", "timeleaf", "--domain", "www.timeleaf.ee") == 0
    assert sorted(by_host(fake)) == sorted([*HOSTS, "timeleaf.ee", "www.timeleaf.ee"])

    # And the check after an upload asks the attached domain too.
    fake.deploy("abc12345", "2026-11-29T10:00:00Z")
    assert run(fake, "verify-deployment", "--project", "timeleaf") == 0
    assert "timeleaf.ee/" in fake.visited and "timeleaf.ee/read/2026-11-27/1/" in fake.visited
    assert "locked: timeleaf.pages.dev, abc12345.timeleaf.pages.dev, timeleaf.ee" in capsys.readouterr().out


@pytest.mark.parametrize(
    "bad", ["not a host", "https://timeleaf.ee", "timeleaf.ee/path", "localhost", "*.timeleaf.ee"]
)
def test_domain_names_must_be_plain_host_names(
    fake: FakeCloudflare, capsys: pytest.CaptureFixture[str], bad: str
) -> None:
    assert run(fake, "ensure-access", "--project", "timeleaf", "--domain", bad) == 1
    assert run(fake, "attach-domain", "--project", "timeleaf", "--domain", bad) == 1
    assert fake.writes == []
    fake.domains[bad] = {"name": bad}  # however it got there, a strange name stops the run
    assert run(fake, "ensure-access", "--project", "timeleaf") == 1
    assert run(fake, "ensure-project", "--name", "timeleaf") == 1
    assert fake.writes == []
    assert "plain host name" in capsys.readouterr().err


# --------------------------------------------------------------------------- sessions


def test_sessions_are_not_ended_when_nothing_about_the_readers_changed(fake: FakeCloudflare) -> None:
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0  # everything created
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0  # everything unchanged
    by_host(fake)["timeleaf.pages.dev"]["session_duration"] = "1h"
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0  # an application corrected
    assert fake.revoked == []


def test_a_failed_revoke_fails_the_run_and_says_what_to_do(
    fake: FakeCloudflare, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    first, second = (a["id"] for a in fake.apps)
    fake.deny = {("POST", f"/access/apps/{first}/revoke_tokens")}
    capsys.readouterr()
    assert (
        run(
            fake, "ensure-access", "--project", "timeleaf", env={**ENV, "READER_EMAILS": "second@example.net"}
        )
        == 1
    )
    out = capsys.readouterr()
    assert fake.revoked == [second], "the other application is still revoked"
    assert "sessions ended on 1 application(s)" in out.out
    assert (
        "sessions could not be ended on 1 application(s)" in out.err and "Revoke existing tokens" in out.err
    )
    assert fake.policies[0]["include"] == [{"email": {"email": "second@example.net"}}]
    no_secrets(out.out + out.err)


def test_ensure_access_failing_partway_exits_1_and_the_next_run_finishes(
    fake: FakeCloudflare, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.deny = {("POST", "/access/apps")}
    assert run(fake, "ensure-access", "--project", "timeleaf") == 1
    out = capsys.readouterr()
    assert "POST /access/apps: HTTP 403" in out.err
    assert "application" not in out.out, "a run that failed must not look like it set anything up"
    assert len(fake.policies) == 1 and fake.apps == []

    fake.deny = set()
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    assert (len(fake.idps), len(fake.policies), len(fake.apps)) == (1, 1, 2)


# --------------------------------------------------------------------------- paging


def test_lists_follow_total_pages_not_short_pages(
    fake: FakeCloudflare, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cloudflare may send fewer rows than asked for; only its own page count says where a list ends."""
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    fake.apps[:0] = [
        {"id": f"other-{i}", "type": "self_hosted", "domain": f"{i}.example.org"} for i in range(7)
    ]
    fake.policies[:0] = [{"id": f"p-{i}", "name": f"other {i}"} for i in range(5)]
    monkeypatch.setitem(PAGE_CAP, "rows", 2)
    fake.calls.clear()
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    assert fake.writes == [], "ours are on the last pages; missing them would create duplicates"
    assert (
        fake.calls.count(("GET", "/access/apps")) == 5 and fake.calls.count(("GET", "/access/policies")) == 3
    )


def test_a_list_that_never_ends_is_an_error(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cf, "MAX_PAGES", 3)

    def endless(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/timeleaf"):
            return ok({"subdomain": "timeleaf.pages.dev"})
        body = {"success": True, "result": [{"id": "x"}], "result_info": {"total_pages": 10**6}}
        return httpx.Response(200, json=body)

    with httpx.Client(transport=httpx.MockTransport(endless)) as client:
        assert cf.main(["ensure-access", "--project", "timeleaf"], env=ENV, client=client) == 1
    assert "more than 3 pages" in capsys.readouterr().err


def test_total_count_is_used_when_total_pages_is_missing() -> None:
    def counted(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        rows = [{"id": f"row-{page}"}] if page <= 3 else []
        return httpx.Response(
            200, json={"success": True, "result": rows, "result_info": {"total_count": 250}}
        )

    with httpx.Client(transport=httpx.MockTransport(counted)) as client:
        rows = cf.Api(ACCOUNT, BEARER, client).every("/access/apps", per_page=100)
    assert [r["id"] for r in rows] == ["row-1", "row-2", "row-3"]


# --------------------------------------------------------------------------- deployments


def test_verify_deployment_checks_the_newest_deployments_own_address(
    fake: FakeCloudflare, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.deploy("old00001", "2026-11-28T10:00:00Z")
    fake.deploy("new00002", "2026-11-29T10:00:00Z")
    fake.deploy("mid00003", "2026-11-28T22:00:00Z")
    assert run(fake, "verify-deployment", "--project", "timeleaf") == 0
    assert fake.visited == [
        "timeleaf.pages.dev/",
        "timeleaf.pages.dev/read/2026-11-27/1/",
        "timeleaf.pages.dev/sky.json",
        "new00002.timeleaf.pages.dev/",
        "new00002.timeleaf.pages.dev/read/2026-11-27/1/",
        "new00002.timeleaf.pages.dev/sky.json",
    ]
    assert len(fake.deployments) == 3
    assert "locked: timeleaf.pages.dev, new00002.timeleaf.pages.dev" in capsys.readouterr().out


@pytest.mark.parametrize(
    "url", ["", "https://example.org/", "https://timeleaf.pages.dev", "https://a.b.timeleaf.pages.dev"]
)
def test_a_missing_deployment_address_is_a_hard_failure(
    fake: FakeCloudflare, capsys: pytest.CaptureFixture[str], url: str
) -> None:
    assert run(fake, "verify-deployment", "--project", "timeleaf") == 1
    assert "has no deployment to check" in capsys.readouterr().err

    fake.deploy("new00002", "2026-11-29T10:00:00Z", url=url)
    assert run(fake, "verify-deployment", "--project", "timeleaf") == 1
    assert "has no address under the project's own" in capsys.readouterr().err
    assert fake.visited == [], "nothing is reported as locked when the new deployment cannot be checked"


def test_an_open_deployment_is_deleted_and_the_run_fails(
    fake: FakeCloudflare, capsys: pytest.CaptureFixture[str]
) -> None:
    fake.deploy("old00001", "2026-11-28T10:00:00Z")
    new = fake.deploy("new00002", "2026-11-29T10:00:00Z")
    fake.open = {"new00002.timeleaf.pages.dev"}  # the wildcard rule is not doing its job
    assert run(fake, "verify-deployment", "--project", "timeleaf") == 1
    err = capsys.readouterr().err
    assert "NOT LOCKED new00002.timeleaf.pages.dev/: HTTP 200: served without a login" in err
    assert "NOT LOCKED the new deployment was deleted" in err
    assert [d["short_id"] for d in fake.deployments] == ["old00001"]
    assert "captured article" not in err

    # If Cloudflare will not delete it, say so loudly; the run still fails.
    fake.deployments.append(new)
    fake.deny = {("DELETE", f"/pages/projects/timeleaf/deployments/{new['id']}")}
    assert run(fake, "verify-deployment", "--project", "timeleaf") == 1
    err = capsys.readouterr().err
    assert "could NOT be deleted" in err and "take it down by hand" in err
    no_secrets(err)


def test_prune_deployments_keeps_the_newest(fake: FakeCloudflare, capsys: pytest.CaptureFixture[str]) -> None:
    for i in range(30):
        fake.deploy(f"dep{i:05d}", f"2026-11-{i + 1:02d}T10:00:00Z")
    assert run(fake, "prune-deployments", "--project", "timeleaf", "--keep", "3") == 0
    assert sorted(d["short_id"] for d in fake.deployments) == ["dep00027", "dep00028", "dep00029"]
    assert "deleted 27 old deployment(s), kept the newest 3" in capsys.readouterr().out

    fake.deny = {("DELETE", "/pages/projects/timeleaf/deployments/dep00027-0000-0000")}
    assert run(fake, "prune-deployments", "--project", "timeleaf", "--keep", "1") == 1
    assert "1 of 2 old deployment(s) could not be deleted" in capsys.readouterr().err
    assert sorted(d["short_id"] for d in fake.deployments) == ["dep00027", "dep00029"]


def test_ensure_project_says_whether_anything_was_ever_deployed(fake: FakeCloudflare, tmp_path: Path) -> None:
    output = tmp_path / "github-output"
    env = {**ENV, "GITHUB_OUTPUT": str(output)}
    assert run(fake, "ensure-project", "--name", "timeleaf", env=env) == 0
    fake.deploy("abc12345", "2026-11-29T10:00:00Z")
    assert run(fake, "ensure-project", "--name", "timeleaf", env=env) == 0
    assert output.read_text(encoding="utf-8").splitlines()[2::3] == ["deployed=false", "deployed=true"]


# --------------------------------------------------------------------------- the feed relay

RELAY_KEY = "placeholder-relay-value-" * 2  # not a secret: an invented value, long enough to be accepted
RELAY_ENV = {**ENV, "FEED_RELAY_KEY": RELAY_KEY}


class FakeRelay(FakeCloudflare):
    """The deployed relay, as tools/feed-relay/_worker.js answers. ``flaw`` breaks one rule."""

    def __init__(self, flaw: str = "", not_ready: int = 0) -> None:
        super().__init__(project=True, address="timeleaf-feeds.pages.dev")
        self.flaw, self.not_ready = flaw, not_ready

    def visit(self, request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers, "the Cloudflare token never goes to the relay"
        self.visited.append(f"{request.url.host}{request.url.raw_path.decode()}")
        if self.not_ready > 0:
            self.not_ready -= 1
            raise httpx.ConnectError("not there yet")
        key = request.headers.get(cf.RELAY_KEY_HEADER, "")
        if key != RELAY_KEY and self.flaw != ("open" if not key else "any key"):
            return httpx.Response(404)
        if request.url.path != "/feed" and self.flaw != "any path":
            return httpx.Response(404)
        host = request.url.params.get("host", "")
        good = host.endswith(".substack.com") and list(request.url.params.keys()) == ["host"]
        if self.flaw == "any host" or (self.flaw == "extra parameters" and host.endswith(".substack.com")):
            good = True
        return httpx.Response(200, text="<rss/>") if good else httpx.Response(400)


def test_relay_build_writes_the_hash_of_the_key_and_never_the_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import hashlib

    out = tmp_path / "relay"
    assert cf.main(["relay-build", "--out", str(out)], env={"FEED_RELAY_KEY": RELAY_KEY}) == 0
    assert RELAY_KEY not in capsys.readouterr().out
    assert [p.name for p in out.iterdir()] == ["_worker.js"]
    built = (out / "_worker.js").read_text(encoding="utf-8")
    assert RELAY_KEY not in built and hashlib.sha256(RELAY_KEY.encode()).hexdigest() in built
    assert "__" not in built.replace("__proto__", "")
    assert 'const USER_AGENT = "timeleaf/' in built and "(+https://timeleaf.ee/about)" in built
    assert "Mozilla" not in built

    for env in ({}, {"FEED_RELAY_KEY": "too-short"}):
        assert cf.main(["relay-build", "--out", str(tmp_path / "no")], env=env) == 1
        assert "FEED_RELAY_KEY must be set" in capsys.readouterr().err
    assert not (tmp_path / "no").exists()

    template = tmp_path / "t.js"
    template.write_text('const A = "__KEY_SHA256__"; const B = "__KEY_SHA256__";', encoding="utf-8")
    with pytest.raises(cf.CloudflareError, match="exactly one"):
        cf.relay_build(template, tmp_path / "x", RELAY_KEY, "timeleaf/1")
    with pytest.raises(cf.CloudflareError, match="User-Agent"):
        cf.relay_build(cf.RELAY_TEMPLATE, tmp_path / "x", RELAY_KEY, 'a"; evil(); "')


def test_the_relay_template_fetches_substack_feeds_and_nothing_else() -> None:
    """The rules, read from the file that is deployed (it was also run under Node on 2026-11-29)."""
    js = cf.RELAY_TEMPLATE.read_text(encoding="utf-8")
    assert r"const HOST = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.substack\.com$/;" in js
    assert js.count("fetch(`https://${host}/feed`") == 1 and js.count("await fetch(") == 1
    assert 'redirect: "manual"' in js
    assert 'params.length !== 1 || params[0] !== "host" || !HOST.test(host)' in js
    assert '"User-Agent": USER_AGENT' in js and "Mozilla" not in js
    assert js.index("return plain(404") < js.index("url.searchParams.get"), "the key is checked first"
    for never in ("console.", "caches", "KV", "env.", "request.cf", "eval(", "import "):
        assert never not in js, never


def test_verify_relay_passes_and_tells_the_capture_step_where_it_is(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake, output = FakeRelay(not_ready=2), tmp_path / "github-output"
    env = {**RELAY_ENV, "GITHUB_OUTPUT": str(output)}
    assert run(fake, "verify-relay", "--project", "timeleaf", "--attempts", "3", "--wait", "0", env=env) == 0
    said = capsys.readouterr()
    assert "feed relay locked: timeleaf-feeds.pages.dev" in said.out and RELAY_KEY not in said.out + said.err
    assert output.read_text(encoding="utf-8") == "relay=https://timeleaf-feeds.pages.dev\n"
    assert not any("substack.com" in v.split("/")[0] for v in fake.visited), "no request goes to Substack"
    assert fake.writes == []


@pytest.mark.parametrize(
    ("flaw", "said"),
    [
        ("open", "a feed without the key got HTTP 200, expected 404"),
        ("any key", "a feed with a wrong key got HTTP 200, expected 404"),
        ("any host", "another site got HTTP 200, expected 400"),
        ("extra parameters", "an extra parameter got HTTP 200, expected 400"),
        ("any path", "another path got HTTP 200, expected 404"),
    ],
)
def test_verify_relay_fails_on_every_broken_rule(
    flaw: str, said: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "github-output"
    env = {**RELAY_ENV, "GITHUB_OUTPUT": str(output)}
    assert run(FakeRelay(flaw), "verify-relay", "--project", "timeleaf", "--wait", "0", env=env) == 1
    err = capsys.readouterr().err
    assert f"RELAY NOT LOCKED timeleaf-feeds.pages.dev: {said}" in err and RELAY_KEY not in err
    assert not output.exists(), "capture is not pointed at a relay that failed its check"


def test_verify_relay_needs_the_key_and_a_relay_that_answers(capsys: pytest.CaptureFixture[str]) -> None:
    assert run(FakeRelay(), "verify-relay", "--project", "timeleaf") == 1
    assert "FEED_RELAY_KEY must be set" in capsys.readouterr().err
    down = FakeRelay(not_ready=100)
    assert (
        run(down, "verify-relay", "--project", "timeleaf", "--attempts", "2", "--wait", "0", env=RELAY_ENV)
        == 1
    )
    assert "ConnectError" in capsys.readouterr().err and len(down.visited) == 14
    assert run(FakeCloudflare(), "verify-relay", "--project", "timeleaf", env=RELAY_ENV) == 1
    assert "missing" in capsys.readouterr().err


def test_the_relay_key_is_scrubbed_from_api_errors(capsys: pytest.CaptureFixture[str]) -> None:
    def leaky(request: httpx.Request) -> httpx.Response:
        return fail(403, 10000, f"denied for {RELAY_KEY}")

    with httpx.Client(transport=httpx.MockTransport(leaky)) as client:
        assert cf.main(["verify-relay", "--project", "timeleaf"], env=RELAY_ENV, client=client) == 1
    assert RELAY_KEY not in capsys.readouterr().err
