import ipaddress
import socket
from collections import defaultdict, deque
from time import monotonic
from urllib.parse import urlsplit

ALLOWED_SCHEMES = {"http", "https"}
IPV6_CLIENT_PREFIX = 64


class BadLink(ValueError):
    pass


def check_url(url: str) -> str:
    # 1) Accept only http(s) links with a host
    url = url.strip()
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        raise BadLink("That link is not valid")
    if parts.scheme not in ALLOWED_SCHEMES or not host:
        raise BadLink("Paste a full link starting with http:// or https://")

    # 2) Resolve the host
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except (socket.gaierror, UnicodeError, ValueError):
        raise BadLink("That website could not be found")

    # 3) Refuse anything that points into a private network
    if not all(ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        raise BadLink("That link points to a private address")
    return url


def client_key(ip: str) -> str:
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if address.version == 6:
        return str(ipaddress.ip_network(f"{address}/{IPV6_CLIENT_PREFIX}", strict=False))
    return ip


class RateLimiter:
    # ponytail: in-memory per-process limiter; use Redis if running several workers
    def __init__(self, limit: int, window: float, max_keys: int = 10_000):
        self.limit = limit
        self.window = window
        self.max_keys = max_keys
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def __len__(self) -> int:
        return len(self._hits)

    def _forget_idle(self, now: float) -> None:
        idle = [key for key, hits in self._hits.items() if not hits or now - hits[-1] >= self.window]
        for key in idle:
            del self._hits[key]

    def allow(self, key: str) -> bool:
        # 1) Keep memory bounded by dropping idle clients
        now = monotonic()
        if len(self._hits) >= self.max_keys:
            self._forget_idle(now)

        # 2) Drop this client's hits older than the window
        hits = self._hits[key]
        while hits and now - hits[0] >= self.window:
            hits.popleft()

        # 3) Record the hit if there is room
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        return True
