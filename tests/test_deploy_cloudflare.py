"""Guards on .github/workflows/deploy-cloudflare.yml, the only workflow allowed to build the reading room.

While the repository is public, captured articles must never be committed, cached, uploaded as a
workflow artifact or written to a log (docs/adr/0005-private-reading-room.md, ADR 0006). These tests
read the workflow as text, so they hold whatever a later edit does to it.
"""

from __future__ import annotations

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
    order = [
        "cloudflare.py ensure-project",
        "cloudflare.py ensure-access",
        "cloudflare.py verify",
        "timeleaf capture",
        "timeleaf build --private",
        "pages deploy _private",
    ]
    at = [body.index(o) for o in order]
    assert at == sorted(at), "Access must be in place and checked before anything is built or uploaded"
    assert body.rindex("cloudflare.py verify") > body.index("pages deploy _private")
    assert body.count("cloudflare.py verify") == 2
    # A failed check fails the job: no step may be allowed to fail quietly.
    assert "continue-on-error" not in body


def test_wrangler_is_pinned_and_deploys_only_the_private_build() -> None:
    deploy = step("pages deploy")
    assert re.search(r"npx --yes wrangler@\d+\.\d+\.\d+ pages deploy _private ", deploy)
    assert '--project-name="$PROJECT"' in deploy and "--branch=main" in deploy
    assert "_site" not in code(), "the public build has its own workflow"


def test_secrets_reach_only_the_steps_that_talk_to_cloudflare() -> None:
    """Capture parses other people's HTML, so it and the build run without any secret (ADR 0005, 8)."""
    with_secrets = [s for s in steps() if "secrets." in s]
    assert len(with_secrets) == 3
    for s in with_secrets:
        assert "cloudflare.py ensure-" in s or "wrangler@" in s
    for needle in ("timeleaf capture", "timeleaf build --private", "uv sync", "cloudflare.py verify --host"):
        for s in steps():
            if needle in s:
                assert "secrets." not in s and "TOKEN" not in s
    # READER_EMAILS goes to the one step that writes the Access policy, and nowhere else.
    assert sum("secrets.READER_EMAILS" in s for s in steps()) == 1
    assert "secrets.READER_EMAILS" in step("cloudflare.py ensure-access")
    # Never echoed: no script prints a secret-bearing variable.
    for script in run_scripts():
        assert not re.search(r"echo[^\n]*\$\{?(CLOUDFLARE_|READER_EMAILS|TOKEN|ACCOUNT|EMAILS)", script)


def test_it_does_nothing_until_the_secrets_exist() -> None:
    body = code()
    gate = body.split("\n  gate:\n", 1)[1].split("\n  deploy:\n", 1)[0]
    for name in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "READER_EMAILS"):
        assert f"secrets.{name}" in gate
    assert "::notice::" in gate and "ready=false" in gate
    assert "uses:" not in gate, "the gate checks nothing out and runs no code from the repository"
    deploy = body.split("\n  deploy:\n", 1)[1]
    assert "needs: gate" in deploy and "if: needs.gate.outputs.ready == 'true'" in deploy


def test_custom_domains_wait_for_the_switch_over() -> None:
    """Until TIMELEAF_DOMAIN_LIVE is "true", timeleaf.ee is neither given an Access rule nor checked."""
    body = code()
    assert "DOMAIN_LIVE: ${{ vars.TIMELEAF_DOMAIN_LIVE }}" in body
    for needle in ("cloudflare.py ensure-access", "after uploading"):
        s = step(needle)
        assert 'if [ "$DOMAIN_LIVE" = "true" ]; then' in s
        assert s.index('"$DOMAIN_LIVE" = "true"') < s.index("for domain in $DOMAINS")
    assert "attach-domain" not in body and "detach-domain" not in body


def test_the_existing_public_deploy_is_untouched() -> None:
    """This change adds a workflow; what GitHub Pages publishes stays `timeleaf build`, as before."""
    public = (WORKFLOWS / "deploy.yml").read_text(encoding="utf-8")
    assert "uv run timeleaf build && rm -f _site/.timeleaf-build" in public
    assert "path: _site" in public
    for word in ("--private", "_private", "cloudflare", "wrangler"):
        assert word not in public.lower()
