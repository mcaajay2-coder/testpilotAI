"""Target URL and outbound-endpoint policy (SSRF protection).

Rules:
- Only http and https schemes are allowed.
- Cloud metadata endpoints and link-local addresses are always blocked.
- Hostnames are resolved and every resolved address is checked, so a DNS name
  that points at a blocked address is rejected too (DNS rebinding is only
  partially covered: the browser performs its own resolution, so the browser
  worker must also run with network egress restrictions in production).
- Private/loopback addresses are allowed only when explicitly enabled, because
  testing a staging site on a LAN is a legitimate use. Local demo sites are
  allowed by default through ALLOW_PRIVATE_TARGETS.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.core.config import settings

METADATA_HOSTS = {
    "metadata.google.internal",
    "metadata",
    "instance-data",
}
METADATA_ADDRESSES = {
    ipaddress.ip_address("169.254.169.254"),
    ipaddress.ip_address("fd00:ec2::254"),
    ipaddress.ip_address("100.100.100.200"),  # Alibaba metadata
}


class URLPolicyError(ValueError):
    """Raised when a URL is not allowed by the outbound policy."""


@dataclass(frozen=True)
class CheckedURL:
    url: str
    host: str


def _resolve(host: str) -> list[ipaddress._BaseAddress]:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise URLPolicyError(f"Host '{host}' could not be resolved") from exc
    addresses = []
    for info in infos:
        raw = info[4][0].split("%")[0]
        addresses.append(ipaddress.ip_address(raw))
    return addresses


def check_url(url: str, *, resolve: bool = True) -> CheckedURL:
    """Validate a URL for use as a test target or provider endpoint."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https"):
        raise URLPolicyError("Only http and https URLs are allowed")
    if not parts.hostname:
        raise URLPolicyError("URL has no host")
    host = parts.hostname.lower()
    if host in METADATA_HOSTS or host.endswith(".internal"):
        raise URLPolicyError(f"Host '{host}' is a blocked metadata endpoint")

    literal = None
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        pass

    candidates = [literal] if literal else (_resolve(host) if resolve else [])
    for addr in candidates:
        if addr in METADATA_ADDRESSES or addr.is_link_local:
            raise URLPolicyError(f"Address {addr} is a blocked link-local/metadata address")
        if (addr.is_private or addr.is_loopback) and not settings.allow_private_targets:
            raise URLPolicyError(
                f"Private or loopback address {addr} is not allowed "
                "(set ALLOW_PRIVATE_TARGETS=true for local testing)"
            )
    return CheckedURL(url=url.strip(), host=host)


def host_allowed(host: str, allowed_domains: list[str]) -> bool:
    """Return True if host equals or is a subdomain of an allowed domain.

    An empty allowlist means the project has not restricted targets, so the
    caller must pass the target host as an allowed domain in that case.
    """
    host = host.lower()
    for domain in allowed_domains:
        domain = domain.lower().strip().lstrip(".")
        if not domain:
            continue
        if host == domain or host.endswith("." + domain):
            return True
    return False
