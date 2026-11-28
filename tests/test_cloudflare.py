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
TOKEN = "cf-token-that-must-never-be-printed"
EMAILS = "Reader.One@example.org, second@example.net"
ENV = {"CLOUDFLARE_ACCOUNT_ID": ACCOUNT, "CLOUDFLARE_API_TOKEN": TOKEN, "READER_EMAILS": EMAILS}
BASE = f"/client/v4/accounts/{ACCOUNT}"
LOGIN = "https://team.cloudflareaccess.com/cdn-cgi/access/login/timeleaf.pages.dev?kid=abc&redirect_url=%2F"


def ok(result: Any, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json={"success": True, "errors": [], "messages": [], "result": result})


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
        self.deny: tuple[str, str] | None = None
        self._n = 0

    def _id(self, kind: str) -> str:
        self._n += 1
        return f"{kind}-{self._n}"

    @property
    def writes(self) -> list[tuple[str, str]]:
        return [c for c in self.calls if c[0] != "GET"]

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.cloudflare.com"
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        assert request.url.path.startswith(BASE)
        path = request.url.path.removeprefix(BASE)
        method = request.method
        body = json.loads(request.content) if request.content else None
        self.calls.append((method, path))
        self.bodies.append(body)
        if self.deny == (method, path):
            return fail(403, 10000, f"Authentication error for {ACCOUNT} {TOKEN} reader.one@example.org")
        parts = path.strip("/").split("/")
        if parts[:2] == ["pages", "projects"]:
            return self.pages(method, parts[2:], body)
        if parts[0] == "access":
            return self.access(method, parts[1:], body, request)
        return fail(404, 7003, "no route")  # pragma: no cover

    def pages(self, method: str, rest: list[str], body: Any) -> httpx.Response:
        if not rest:
            assert method == "POST" and set(body) == {"name", "production_branch"}
            self.projects[body["name"]] = {**body, "id": self._id("project"), "subdomain": self.address}
            return ok(self.projects[body["name"]])
        if rest[0] not in self.projects:
            return fail(404, 8000007, "Project not found")
        if len(rest) == 1:
            assert method == "GET"
            return ok(self.projects[rest[0]])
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
            page, per = int(request.url.params["page"]), int(request.url.params["per_page"])
            return ok(store[(page - 1) * per : page * per])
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
    for secret in (ACCOUNT, TOKEN, "reader.one@example.org", "second@example.net", "Reader.One"):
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
    assert output.read_text(encoding="utf-8") == "host=timeleaf.pages.dev\n"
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
    empty.deny = ("POST", "/pages/projects")
    assert run(empty, "ensure-project", "--name", "timeleaf") == 1
    err = capsys.readouterr().err
    assert "POST /pages/projects: HTTP 403 10000: Authentication error for *** ***" in err
    no_secrets(err)

    fake.deny = ("GET", "/access/identity_providers")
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
    assert fake.writes == [("PUT", f"/access/policies/{policy_id}"), ("PUT", f"/access/apps/{preview['id']}")]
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
    assert fake.writes == [("PUT", f"/access/policies/{policy_id}")]
    assert fake.policies[0]["include"] == [{"email": {"email": "second@example.net"}}]
    assert "policy for 1 reader(s): corrected" in capsys.readouterr().out


def test_a_deny_policy_with_the_right_people_is_still_a_drift(fake: FakeCloudflare) -> None:
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    fake.policies[0]["decision"] = "bypass"
    assert run(fake, "ensure-access", "--project", "timeleaf") == 0
    assert fake.policies[0]["decision"] == "allow"


@pytest.mark.parametrize("emails", ["", " , ", "not-an-address", "a@b", "*@example.org", "a b@example.org"])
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
        "abc123.timeleaf.pages.dev/",
        "abc123.timeleaf.pages.dev/read/2026-11-27/1/",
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
