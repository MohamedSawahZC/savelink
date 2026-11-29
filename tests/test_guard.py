import socket

import pytest

from app.guard import BadLink, RateLimiter, check_url, client_key


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch):
    table = {
        "www.youtube.com": "142.250.1.1",
        "localhost": "127.0.0.1",
        "internal.example": "10.0.0.5",
    }

    def resolve(host, *args, **kwargs):
        if host.count(":") > 1:
            return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", (host, 0, 0, 0))]
        if host[0].isdigit():
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (host, 0))]
        if host not in table:
            raise socket.gaierror("unknown host")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (table[host], 0))]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://127.0.0.1/x",
        "http://10.0.0.5",
        "http://localhost",
        "http://internal.example/video",
        "http://[::1]/",
        "https://no-such-host.invalid/",
        "not a url",
        "",
    ],
)
def test_rejects_non_public_links(url):
    with pytest.raises(BadLink):
        check_url(url)


def test_accepts_public_link_and_strips_spaces():
    assert check_url("  https://www.youtube.com/watch?v=x ") == "https://www.youtube.com/watch?v=x"


def test_rate_limiter_blocks_after_limit_per_key():
    limiter = RateLimiter(limit=2, window=60)

    # 1) Use up the allowance for one client
    first, second, third = (limiter.allow("a") for _ in range(3))

    # 2) Third call is blocked, other clients are unaffected
    assert (first, second, third) == (True, True, False)
    assert limiter.allow("b") is True


def test_rate_limiter_frees_slots_after_window(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.guard.monotonic", lambda: now[0])
    limiter = RateLimiter(limit=1, window=60)

    # 1) Fill the window
    assert limiter.allow("a") is True
    assert limiter.allow("a") is False

    # 2) Move past the window
    now[0] += 61

    # 3) Slot is free again
    assert limiter.allow("a") is True


@pytest.mark.parametrize("url", ["http://[::1", "http://a..b/", "http://" + "a" * 64 + ".com/"])
def test_rejects_malformed_hosts_without_crashing(url):
    with pytest.raises(BadLink):
        check_url(url)


def test_client_key_groups_ipv6_by_64_prefix():
    assert client_key("2001:db8:1:2::1") == client_key("2001:db8:1:2:ffff::9")
    assert client_key("2001:db8:1:3::1") != client_key("2001:db8:1:2::1")
    assert client_key("203.0.113.7") == "203.0.113.7"
    assert client_key("not-an-ip") == "not-an-ip"


def test_rate_limiter_forgets_idle_clients(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("app.guard.monotonic", lambda: now[0])
    limiter = RateLimiter(limit=1, window=60, max_keys=2)

    # 1) Two clients hit once
    limiter.allow("a")
    limiter.allow("b")

    # 2) A third client arrives after the window
    now[0] += 61
    limiter.allow("c")

    # 3) Only the active client is kept
    assert len(limiter) == 1
