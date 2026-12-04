"""Source link recheck.

The crawler ticket owns the real network probe; this service only needs a
verdict. The default RuleBasedLinkProbe validates the URL shape and a host
denylist, which is what CI and the acceptance tests exercise. HttpLinkProbe
is the production wiring and is injected through get_link_probe() when
LINK_PROBE_MODE=http.
"""

import os
from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass(frozen=True)
class LinkCheckResult:
    status: str
    detail: str


class RuleBasedLinkProbe:
    name = "rule"

    def __init__(self, broken_hosts: set[str] | None = None):
        self.broken_hosts = broken_hosts or set()

    def check(self, url: str) -> LinkCheckResult:
        parsed = urlparse(url or "")
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            return LinkCheckResult("broken", "url_not_absolute")
        if not parsed.path or parsed.path == "/":
            return LinkCheckResult("broken", "url_without_article_path")
        if parsed.hostname and parsed.hostname in self.broken_hosts:
            return LinkCheckResult("broken", "host_in_denylist")
        return LinkCheckResult("ok", "ok")


class HttpLinkProbe:
    name = "http"

    def __init__(self, timeout: float = 5.0):
        self.timeout = timeout

    def check(self, url: str) -> LinkCheckResult:
        import httpx

        try:
            response = httpx.head(url, follow_redirects=True, timeout=self.timeout)
            if response.status_code >= 400:
                return LinkCheckResult("broken", "http_%d" % response.status_code)
            return LinkCheckResult("ok", "ok")
        except httpx.HTTPError as exc:
            return LinkCheckResult("broken", type(exc).__name__)


def get_link_probe():
    mode = os.environ.get("LINK_PROBE_MODE", "rule").strip().lower()
    if mode == "http":
        return HttpLinkProbe()
    hosts = {host.strip() for host in os.environ.get("LINK_BROKEN_HOSTS", "").split(",") if host.strip()}
    return RuleBasedLinkProbe(hosts)
