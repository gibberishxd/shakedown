"""Safety rule 6.1: never let the worker's browser reach private or internal addresses (SSRF).

The worker runs inside our infrastructure. Without this guard, a user could submit
http://169.254.169.254/ (the cloud metadata service, which hands out credentials) or an
internal admin page, and our browser would fetch it for them. This is server-side request
forgery (SSRF).

`NetworkGuard` decides: resolve the host, and every resulting IP must be a public (global)
address. `GuardProxy` (proxy.py) enforces it: the browser sends every request through it,
including each redirect hop, and the proxy connects to the exact IP it checked.
"""

import ipaddress
import socket
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from worker.urls import is_same_site

# Cloud metadata endpoints. Most are already non-global addresses, but list them explicitly.
METADATA_IPS = {"169.254.169.254", "fd00:ec2::254", "100.100.100.200"}
METADATA_HOSTS = {"metadata", "metadata.google.internal"}

# Schemes that never leave the browser, so there's nothing to guard.
LOCAL_SCHEMES = {"data", "blob", "about"}

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}

# A5: the methods read-only mode lets through; everything else sends data.
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
# How Chrome reports a request a route aborted with "blockedbyclient". From the debugging
# protocol (our routes) it adds ".Inspector", so compare the start, never the whole text.
BLOCKED_BY_CLIENT = "net::ERR_BLOCKED_BY_CLIENT"

Resolver = Callable[[str], list[str]]


def resolve(host: str) -> list[str]:
    """All IP addresses `host` resolves to (IPv4 and IPv6)."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return []
    return sorted({info[4][0] for info in infos})


def is_public_ip(ip: str) -> bool:
    """True only for globally routable addresses that aren't a metadata endpoint."""
    address = ipaddress.ip_address(ip.split("%")[0])  # drop an IPv6 zone like %en0
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped  # ::ffff:10.0.0.1 is really 10.0.0.1
    return address.is_global and str(address) not in METADATA_IPS


class BlockedError(Exception):
    pass


@dataclass
class BlockedRequest:
    url: str
    reason: str


@dataclass
class RefusedSend:
    """A5: a request read-only mode kept from the site (method "WEBSOCKET" for a socket)."""

    page_url: str
    method: str
    url: str

    @property
    def line(self) -> str:
        return f"{self.method} {self.url}"


@dataclass
class NetworkGuard:
    """Decides which URLs the browser may load.

    allowed_local: (host, port) pairs exempt from the private-address rule. In dev mode these
    are our own demo shops on localhost; in production the set is empty.
    target_url: if set, main-frame navigations must stay on its origin (rule 6.1, last line).
    read_only: A5, a live site: never send data. The browser contexts opened for it refuse
    every method but GET/HEAD/OPTIONS (safety/read_only.py); each refusal is in
    `refused_sends`, so a failure it causes is ours, not the site's (`caused`).
    """

    allowed_local: set[tuple[str, int]] = field(default_factory=set)
    target_url: str | None = None
    resolver: Resolver = resolve
    blocked: list[BlockedRequest] = field(default_factory=list)
    read_only: bool = False
    refused_sends: list[RefusedSend] = field(default_factory=list)
    _cache: dict[str, list[str]] = field(default_factory=dict)
    _ours: set[tuple[str, str]] = field(default_factory=set)  # (METHOD, url) we aborted
    _sending_allowed: int = 0

    # --- A5: read-only mode, and which failures are ours ---------------------------------------

    def refuses_send(self, method: str) -> bool:
        """Read-only mode refuses this method (signing in is let through: allow_sending)."""
        return self.read_only and not self._sending_allowed and method.upper() not in SAFE_METHODS

    @contextmanager
    def allow_sending(self) -> Iterator[None]:
        """Signing in sends a form even on a live site: the owner gave us the account for it."""
        self._sending_allowed += 1
        try:
            yield
        finally:
            self._sending_allowed -= 1

    def note_refused(self, page_url: str, method: str, url: str) -> None:
        """Read-only mode kept this request from the site."""
        self.refused_sends.append(RefusedSend(page_url, method.upper(), url))
        self.note_ours(method, url)

    def note_ours(self, method: str, url: str) -> None:
        """We aborted this request (read-only mode, or deep mode's measurements)."""
        self._ours.add((method.upper(), url))

    def caused(self, method: str, url: str, failure: str | None) -> bool:
        """Is this failed request ours? Only when Chrome says a client blocked it AND we aborted
        that exact method and URL. Anything else (a 401, "Failed to fetch") is the site's."""
        return bool(failure and failure.startswith(BLOCKED_BY_CLIENT)) and self.aborted(method, url)

    def aborted(self, method: str, url: str) -> bool:
        """Did we abort a request with this method and URL? (Before Chrome reports it failed.)"""
        return (method.upper(), url) in self._ours

    def check(self, url: str) -> str | None:
        """None if `url` may be loaded, otherwise the reason it's refused."""
        parts = urlsplit(url)
        scheme = parts.scheme.lower()
        if scheme in LOCAL_SCHEMES:
            return None
        if scheme not in ("http", "https"):
            return f"scheme '{scheme}' is not allowed"
        port = parts.port or (443 if scheme == "https" else 80)
        try:
            self.vet(parts.hostname or "", port)
        except BlockedError as error:
            return str(error)
        return None

    def vet(self, host: str, port: int) -> str:
        """Return the address to connect to for host:port, or raise BlockedError.

        Returning the checked IP (not the name) matters: the proxy connects to exactly this
        address, so DNS can't answer "public" for the check and "private" for the connection.
        """
        host = host.lower().strip("[]")
        if not host:
            raise BlockedError("no host in URL")
        if (host, port) in self.allowed_local:
            return host
        if host in METADATA_HOSTS:
            raise BlockedError(f"{host} is a cloud metadata host")
        if host not in self._cache:
            self._cache[host] = self.resolver(host)
        ips = self._cache[host]
        if not ips:
            raise BlockedError(f"could not resolve {host}")
        for ip in ips:
            if not is_public_ip(ip):
                raise BlockedError(f"{host} resolves to a private or internal address ({ip})")
        return ips[0]

    def check_navigation(self, url: str) -> str | None:
        """Like `check`, plus: top-level page loads must stay on the target's origin."""
        reason = self.check(url)
        if reason is None and self.target_url and not is_same_site(url, self.target_url):
            if urlsplit(url).scheme.lower() not in LOCAL_SCHEMES:
                return "navigation leaves the target's origin"
        return reason


def dev_allowed_local(urls: list[str]) -> set[tuple[str, int]]:
    """(host, port) pairs for our own localhost apps, e.g. the demo shops in dev mode."""
    allowed: set[tuple[str, int]] = set()
    for url in urls:
        parts = urlsplit(url)
        if parts.hostname and parts.port:
            for host in (*LOCAL_HOSTS, parts.hostname.lower()):
                allowed.add((host, parts.port))
    return allowed
