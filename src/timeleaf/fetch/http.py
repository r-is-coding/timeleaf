"""One HTTP client for every source: timeouts, retries, politeness and a health ledger.

The ledger feeds the colophon, so what the edition says it checked is what was actually requested.
"""

from __future__ import annotations

import ipaddress
import random
import socket
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from timeleaf import __version__
from timeleaf.models import Health

HONEST_UA = f"timeleaf/{__version__} (+https://timeleaf.ee/about)"
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36"
)

RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}


@dataclass(frozen=True)
class Fetched:
    content: bytes
    content_type: str  # as the server sent it, e.g. "text/html; charset=utf-8"
    url: str  # after redirects

    @property
    def mime(self) -> str:
        return self.content_type.split(";")[0].strip().lower()


def _read_capped(r: httpx.Response, max_bytes: int | None, seconds: float | None) -> bytes | str:
    """The body, or why it was abandoned: "too large" or "too slow"."""
    declared = r.headers.get("content-length", "")
    if max_bytes is not None and declared.isdigit() and int(declared) > max_bytes:
        return "too large"
    deadline = time.monotonic() + seconds if seconds is not None else None
    buf = bytearray()
    for chunk in r.iter_bytes():
        buf += chunk
        if max_bytes is not None and len(buf) > max_bytes:
            return "too large"
        if deadline is not None and time.monotonic() > deadline:
            return "too slow"
    return bytes(buf)


class RefusedAddress(Exception):
    """A request to a private, loopback, link-local or otherwise non-public address, or an unusual port."""


DEFAULT_PORTS = {"http": 80, "https": 443}


def guard_public(request: httpx.Request) -> None:
    """httpx request hook (it runs for every redirect hop too): only public hosts on default ports.

    Captured pages choose the URLs we fetch (pictures, redirects), so without this a page could make
    the capture step read from the machine it runs on (SSRF). A name is resolved and every address it
    resolves to must be global. (DNS can still change between this check and the connection; the
    check is a guard, not a sandbox.)
    """
    url = request.url
    if url.scheme not in DEFAULT_PORTS or (url.port is not None and url.port != DEFAULT_PORTS[url.scheme]):
        raise RefusedAddress(f"port or scheme not allowed: {url.scheme}:{url.port}")
    host = url.host
    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, None)
        except OSError as e:
            raise RefusedAddress(f"cannot resolve {host}") from e
        addresses = {ipaddress.ip_address(str(i[4][0]).split("%")[0]) for i in infos}
    if not addresses or not all(a.is_global for a in addresses):
        raise RefusedAddress(f"not a public address: {host}")


def public_client() -> httpx.Client:
    """A client for fetching URLs that third-party pages chose (the reading room's capture)."""
    return httpx.Client(
        timeout=httpx.Timeout(30.0, connect=10.0),
        follow_redirects=True,
        max_redirects=5,
        event_hooks={"request": [guard_public]},
    )


class Http:
    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        retries: int = 3,
        min_interval: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
        ua_fallback: bool = True,
    ) -> None:
        """``ua_fallback``: after a 403, try once more as a browser. The reading room passes False: a
        site that refuses our honest User-Agent has said no to being copied (PRINCIPLES value 11)."""
        self.client = client or httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=True)
        self.retries = retries
        self.min_interval = min_interval
        self.sleep = sleep
        self.ua_fallback = ua_fallback
        self.health = Health()
        self._ua = HONEST_UA
        self._last: float = 0.0
        self.last_error: str | None = None  # why the newest request failed ("HTTP 403"); None after a success

    def _fall_back(self, status: int) -> bool:
        """Switch to a browser User-Agent after a first 403, if allowed. True means: try again."""
        if status == 403 and self.ua_fallback and self._ua == HONEST_UA:
            # Some hosts refuse non-browser agents. Fall back once and say so in the run summary.
            self._ua = BROWSER_UA
            self.health.user_agent_fallback = True
            return True
        return False

    def _throttle(self) -> None:
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            self.sleep(wait)
        self._last = time.monotonic()

    def json(self, url: str, body: dict[str, Any] | None = None) -> Any | None:
        """GET (or POST ``body`` as JSON) and decode. Returns None after retries are exhausted."""
        err = "no attempt"
        for attempt in range(self.retries):
            self._throttle()
            headers = {"User-Agent": self._ua, "Accept": "application/json"}
            try:
                if body is None:
                    r = self.client.get(url, headers=headers)
                else:
                    r = self.client.post(url, headers=headers, json=body)
                if self._fall_back(r.status_code):
                    err = "HTTP 403"
                    continue
                if r.status_code in RETRY_STATUS:
                    err = f"HTTP {r.status_code}"
                elif r.is_error:
                    err = f"HTTP {r.status_code}"
                    break
                else:
                    data = r.json()
                    self.health.ok += 1
                    self.last_error = None
                    return data
            except RefusedAddress:
                err = "refused address"
                break
            except Exception as e:  # one bad request (a malformed URL, a broken body) never stops a run
                err = type(e).__name__
            self.sleep(min(2**attempt + random.random(), 20))  # noqa: S311 - jitter, not crypto
        self.health.failed.append(f"{url[:90]} ({err})")
        self.last_error = err
        return None

    def get(
        self,
        url: str,
        *,
        accept: str = "*/*",
        max_bytes: int | None = None,
        seconds: float | None = None,
        retries: int | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Fetched | None:
        """GET raw bytes (a web page, an image). Returns None after retries, or when the body is too big
        or takes longer than ``seconds`` to read. Those two are abandoned at once and not retried.
        ``headers`` are sent as well as the User-Agent and Accept, and never logged.
        """
        extra = dict(headers or {})
        err = "no attempt"
        for attempt in range(self.retries if retries is None else retries):
            self._throttle()
            try:
                with self.client.stream(
                    "GET", url, headers={**extra, "User-Agent": self._ua, "Accept": accept}
                ) as r:
                    if self._fall_back(r.status_code):
                        err = "HTTP 403"
                        continue
                    if r.status_code in RETRY_STATUS:
                        err = f"HTTP {r.status_code}"
                    elif r.is_error:
                        err = f"HTTP {r.status_code}"
                        break
                    else:
                        body = _read_capped(r, max_bytes, seconds)
                        if isinstance(body, str):
                            err = body
                            break
                        self.health.ok += 1
                        self.last_error = None
                        return Fetched(body, r.headers.get("content-type", ""), str(r.url))
            except RefusedAddress:
                err = "refused address"
                break
            except Exception as e:  # one bad request (a malformed URL, a broken stream) never stops a run
                err = type(e).__name__
            self.sleep(min(2**attempt + random.random(), 20))  # noqa: S311 - jitter, not crypto
        self.health.failed.append(f"{url[:90]} ({err})")
        self.last_error = err
        return None

    def close(self) -> None:
        self.client.close()
