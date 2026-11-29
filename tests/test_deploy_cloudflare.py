"""Guards on .github/workflows/deploy-cloudflare.yml, the only workflow allowed to build the reading room.

While the repository is public, captured articles must never be committed, cached, uploaded as a
workflow artifact or written to a log (docs/adr/0005-private-reading-room.md, ADR 0006). These tests
read the workflow as text, so they hold whatever a later edit does to it.
"""

from __future__ import annotations

import json
import re

from tests.conftest import ROOT

WORKFLOWS = ROOT / ".github/workflows"
DEPLOY = WORKFLOWS / "deploy-cloudflare.yml"


def text() -> str:
    return DEPLOY.read_text(encoding="utf-8")


def code() -> str:
    """The workflow without its comments."""
    return "\n".join(line for line in text().splitlines() if not line.lstrip().startswith("#"))


def steps() -> list[str]:
    """Each step of the deploy job as its own block of text."""
    deploy = code().split("\n  deploy:\n", 1)[1]
    blocks = re.split(r"\n      - ", deploy.split("\n    steps:\n", 1)[1])
    return [b for b in blocks if b.strip()]


def step(needle: str) -> str:
    found = [s for s in steps() if needle in s]
    assert len(found) == 1, f"{len(found)} steps mention {needle!r}"
    return found[0]


def run_scripts() -> list[str]:
    """The shell of every ``run:``, inline or block."""
    scripts: list[str] = []
    lines = code().splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(\s*)(?:- )?run:\s*(.*)$", line)
        if not m:
            continue
        if m.group(2) and m.group(2)[0] not in "|>":
            scripts.append(m.group(2))
            continue
        indent = len(m.group(1))
        block = []
        for nxt in lines[i + 1 :]:
            if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent:
                break
            block.append(nxt)
        scripts.append("\n".join(block))
    return scripts


def test_nothing_leaves_the_runner_except_to_cloudflare() -> None:
    body = code()
    for banned in (
        "upload-artifact",
        "upload-pages-artifact",
        "actions/cache",
        "git push",
        "git commit",
        "git add",
        "gh pr",
        "gh release",
        "GITHUB_STEP_SUMMARY",
    ):
        assert banned not in body, f"deploy-cloudflare.yml must not use {banned!r}"
    # No cache of any kind: not the library, not _private, and no dependency cache next to a deploy token.
    assert not re.search(r"^\s*cache\S*:", body, flags=re.M)
    assert "enable-cache: true" not in body
    assert "enable-cache: false" in body


def test_least_privilege_and_pinned_actions() -> None:
    body = code()
    assert re.search(r"^permissions:\n  contents: read\n", body, flags=re.M)
    assert not re.search(r":\s*write\b", body), "no job may ask for a write permission"
    assert "persist-credentials: false" in step("actions/checkout@")
    uses = re.findall(r"uses:\s*(\S+)", body)
    assert len(uses) >= 3
    for u in uses:
        assert re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", u), f"{u} is not pinned to a commit"
    assert re.search(r"^concurrency:\n  group: \S+", body, flags=re.M)
    assert body.count("timeout-minutes:") == body.count("runs-on:") == 2
    assert re.search(r"^on:\n  push:\n    branches: \[main\]\n  workflow_dispatch:", body, flags=re.M)


def test_no_expression_is_pasted_into_a_shell_script() -> None:
    scripts = run_scripts()
    assert len(scripts) >= 10
    for script in scripts:
        assert "${{" not in script, f"use env: instead of ${{{{ }}}} inside run:\n{script}"


def test_the_lock_comes_before_the_paper() -> None:
    body = code()
    before, after = step("before uploading"), step("after uploading")
    order = [
        body.index("npm ci --ignore-scripts"),
        body.index("cloudflare.py ensure-project"),
        body.index("cloudflare.py ensure-access"),
        body.index(before),
        body.index("timeleaf capture"),
        body.index("timeleaf build --private"),
        body.index('wrangler pages deploy "$GITHUB_WORKSPACE/_private"'),
        body.index(after),
        body.index('cloudflare.py prune-deployments --project "$PROJECT"'),
    ]
    assert order == sorted(order), "Access must be in place and checked before anything is built or uploaded"
    # The paper is uploaded once. The other uploads are the empty first-run page, before the check,
    # and the feed relay, which goes to its own project.
    assert body.count("wrangler pages deploy") == 3
    assert body.count('--project-name="$PROJECT"') == 2 and body.count('--project-name="$RELAY_PROJECT"') == 1
    assert body.count('wrangler pages deploy "$GITHUB_WORKSPACE/_private"') == 1
    assert 'wrangler pages deploy "$RUNNER_TEMP/empty"' in before
    for once in (
        'cloudflare.py ensure-project --name "$PROJECT"',
        "cloudflare.py ensure-access",
        "timeleaf build --private",
    ):
        assert body.count(once) == 1, once
    # A failed check fails the job: no step may be allowed to fail quietly.
    assert "continue-on-error" not in body


def test_every_kind_of_address_is_checked_before_the_paper_is_uploaded() -> None:
    """The project's address, a real deployment address (the wildcard rule) and attached domains.

    Cloudflare serves no made-up deployment address (the first live run got a connection error for
    one), so the check uses the newest deployment; on the first run an empty page is uploaded first."""
    before = step("before uploading")
    assert "cloudflare.py verify-deployment" in before
    assert "DEPLOYED: ${{ steps.project.outputs.deployed }}" in before
    assert 'if [ "$DEPLOYED" != "true" ]; then' in before
    # The first-run page holds no articles: it is written here, not taken from the build.
    assert "<p>Timeleaf</p>" in before and "_private" not in before
    assert "lockcheck" not in code() and "skip_first_check" not in code().lower()
    assert not any("if:" in s for s in steps()), "no step is skipped conditionally"


def test_the_check_after_uploading_fails_closed() -> None:
    """The deployment's address comes from Cloudflare's API, never from the uploader's output, and a
    deployment that cannot be checked fails the job (scripts/cloudflare.py verify_deployment)."""
    body = code()
    after = step("after uploading")
    assert "cloudflare.py verify-deployment" in after and "exit 1" in after
    assert "::warning::" not in after and "|| true" not in after
    for scraping in ("tee ", "wrangler.log", "grep "):
        assert scraping not in body
    assert body.count("::warning::") == 1 and "::warning::Capture failed" in step("timeleaf capture")


def test_the_uploader_is_installed_from_a_lockfile_without_scripts_or_secrets() -> None:
    body = code()
    install = step("npm ci")
    assert "working-directory: tools/wrangler" in install
    assert "run: npm ci --ignore-scripts" in install
    assert "secrets." not in install
    deploy = step('pages deploy "$GITHUB_WORKSPACE/_private"')
    assert "working-directory: tools/wrangler" in deploy
    assert '(cd tools/wrangler && npx --no-install wrangler pages deploy "$RUNNER_TEMP/empty"' in step(
        "before uploading"
    )
    assert 'npx --no-install wrangler pages deploy "$GITHUB_WORKSPACE/_private" ' in deploy
    assert '--project-name="$PROJECT"' in deploy and "--branch=main" in deploy
    assert "npx --yes" not in body and "wrangler@" not in body and "npm install" not in body
    assert "_site" not in body, "the public build has its own workflow"

    package = json.loads((ROOT / "tools/wrangler/package.json").read_text(encoding="utf-8"))
    assert re.fullmatch(r"\d+\.\d+\.\d+", package["dependencies"]["wrangler"]), "an exact version, no range"
    assert list(package["dependencies"]) == ["wrangler"] and "devDependencies" not in package
    lock = json.loads((ROOT / "tools/wrangler/package-lock.json").read_text(encoding="utf-8"))
    assert lock["lockfileVersion"] >= 2
    packages = {k: v for k, v in lock["packages"].items() if k}
    assert packages["node_modules/wrangler"]["version"] == package["dependencies"]["wrangler"]
    assert len(packages) > 10, "the whole dependency tree is locked"
    for name, entry in packages.items():
        assert entry["resolved"].startswith("https://registry.npmjs.org/"), name
        assert entry["integrity"].startswith("sha512-"), name


def test_secrets_reach_only_the_steps_that_talk_to_cloudflare() -> None:
    """Capture parses other people's HTML, so it and the build run without any secret (ADR 0005, 8;
    ADR 0007). The relay key goes only to the step that fetches feeds with curl and parses nothing."""
    with_secrets = [s for s in steps() if "secrets." in s]
    # project, access, check before, relay, feeds (the relay key only), deploy, check after, prune
    assert len(with_secrets) == 8
    feeds = step("Fetch Substack feeds through the relay")
    for s in with_secrets:
        if s == feeds:
            continue
        assert re.search(
            r"cloudflare\.py (ensure-|verify-deployment|prune-deployments)|wrangler pages deploy", s
        )
    assert re.findall(r"secrets\.(\w+)", feeds) == ["FEED_RELAY_KEY"]
    for needle in (
        "timeleaf capture",
        "timeleaf build --private",
        "uv sync",
        "cloudflare.py verify ",
        "npm ci",
    ):
        for s in steps():
            if needle in s:
                assert "secrets." not in s and "TOKEN" not in s
    # READER_EMAILS goes to the one step that writes the Access policy, and nowhere else.
    assert sum("secrets.READER_EMAILS" in s for s in steps()) == 1
    assert "secrets.READER_EMAILS" in step("cloudflare.py ensure-access")
    # Never echoed: no script prints a secret-bearing variable.
    for script in run_scripts():
        assert not re.search(
            r"echo[^\n]*\$\{?(CLOUDFLARE_|READER_EMAILS|TOKEN|ACCOUNT|EMAILS|FEED_RELAY|TIMELEAF_FEED)",
            script,
        )


def test_the_feed_relay_is_locked_and_checked_before_capture_uses_it() -> None:
    """Proposal 0006: its own project, deployed from a file that holds the key's hash, checked from
    outside, and only then handed to capture. Without the secret the step does nothing."""
    body = code()
    relay = step("cloudflare.py verify-relay")
    assert "id: relay" in relay
    assert re.findall(r"secrets\.(\w+)", relay) == [
        "CLOUDFLARE_ACCOUNT_ID",
        "CLOUDFLARE_API_TOKEN",
        "FEED_RELAY_KEY",
    ]
    assert 'if [ -z "$FEED_RELAY_KEY" ]; then' in relay and "exit 0" in relay
    order = [
        relay.index('cloudflare.py ensure-project --name "$RELAY_PROJECT"'),
        relay.index('cloudflare.py relay-build --out "$RUNNER_TEMP/relay"'),
        relay.index('wrangler pages deploy "$RUNNER_TEMP/relay" --project-name="$RELAY_PROJECT"'),
        relay.index('cloudflare.py verify-relay --project "$RELAY_PROJECT"'),
        relay.index('cloudflare.py prune-deployments --project "$RELAY_PROJECT"'),
    ]
    assert order == sorted(order)
    assert "--no-bundle" in relay and "npx --no-install wrangler" in relay
    # The relay is a different project from the paper, and the paper's build never goes to it.
    assert "RELAY_PROJECT: timeleaf-feeds" in body and "PROJECT: timeleaf\n" in body
    assert "_private" not in relay and "tools/feed-relay" not in body, "only the built copy is uploaded"
    # Its project's outputs do not replace the paper's (host, domains, deployed).
    assert "GITHUB_OUTPUT=/dev/null uv run python scripts/cloudflare.py ensure-project" in relay
    # The feeds are fetched from the address the check gave: a relay that failed is never asked.
    feeds, capture = step("Fetch Substack feeds through the relay"), step("timeleaf capture")
    assert "RELAY: ${{ steps.relay.outputs.relay }}" in feeds
    assert 'if [ -z "$RELAY" ] || [ -z "$FEED_RELAY_KEY" ]; then' in feeds
    # with curl, honest, https only, no redirects, a size cap; the files are only read by capture
    for flag in ("curl --silent --fail", "--proto =https", "--max-redirs 0", "--max-filesize 5242880"):
        assert flag in feeds, flag
    assert '--user-agent "$ua"' in feeds and "HONEST_UA" in feeds and "Mozilla" not in body
    assert "uv run timeleaf feed-hosts" in feeds
    assert "timeleaf capture" not in feeds and "python -c" in feeds  # it reads only the User-Agent
    assert "TIMELEAF_FEED_DIR: ${{ runner.temp }}/feeds" in capture and "secrets." not in capture
    assert body.index(relay) < body.index(feeds) < body.index(capture)
    assert body.index(step("before uploading")) < body.index(relay), "the paper's lock is settled first"


def test_it_does_nothing_until_the_secrets_exist() -> None:
    body = code()
    gate = body.split("\n  gate:\n", 1)[1].split("\n  deploy:\n", 1)[0]
    for name in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "READER_EMAILS"):
        assert f"secrets.{name}" in gate
    assert "::notice::" in gate and "ready=false" in gate
    assert "uses:" not in gate, "the gate checks nothing out and runs no code from the repository"
    deploy = body.split("\n  deploy:\n", 1)[1]
    assert "needs: gate" in deploy and "if: needs.gate.outputs.ready == 'true'" in deploy


def test_nothing_in_the_workflow_can_switch_protection_off() -> None:
    """Which domains are guarded and checked comes from the project itself (what is attached), not from
    a variable or a list in this file. No workflow attaches or detaches a domain."""
    body = code()
    for word in (
        "vars.",
        "TIMELEAF_DOMAIN_LIVE",
        "DOMAIN_LIVE",
        "--domain",
        "timeleaf.ee",
        "--no-acme-exception",
    ):
        assert word not in body, word
    assert 'run: uv run python scripts/cloudflare.py ensure-access --project "$PROJECT"' in body
    assert "attach-domain" not in body and "detach-domain" not in body


def test_the_existing_public_deploy_is_untouched() -> None:
    """This change adds a workflow; what GitHub Pages publishes stays `timeleaf build`, as before."""
    public = (WORKFLOWS / "deploy.yml").read_text(encoding="utf-8")
    assert "uv run timeleaf build && rm -f _site/.timeleaf-build" in public
    assert "path: _site" in public
    for word in ("--private", "_private", "cloudflare", "wrangler"):
        assert word not in public.lower()
