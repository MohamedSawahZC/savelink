import tempfile
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.guard import BadLink, RateLimiter
from app.media import MediaInfo, TooLarge

LINK = "https://www.youtube.com/watch?v=1"
INFO = MediaInfo("Cat", "Youtube", None, False, 1, [720])


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(main, "check_url", lambda url: url)
    monkeypatch.setattr(main, "probe", lambda url: INFO)
    monkeypatch.setattr(main, "download_limiter", RateLimiter(limit=10, window=60))
    monkeypatch.setattr(main, "info_limiter", RateLimiter(limit=30, window=60))
    monkeypatch.setattr(main, "download_slots", threading.BoundedSemaphore(4))
    monkeypatch.setattr(main, "active_clients", set())
    return TestClient(main.app)


def saving_fetch(name: str, seen: list[Path]):
    def fake(url, kind, height, workdir):
        seen.append(workdir)
        path = workdir / name
        path.write_bytes(b"video-bytes")
        return path

    return fake


def test_info_returns_media_metadata(client):
    response = client.post("/api/info", json={"url": LINK})

    assert response.status_code == 200
    assert response.json() == {
        "title": "Cat",
        "site": "Youtube",
        "thumbnail": None,
        "is_playlist": False,
        "count": 1,
        "heights": [720],
    }


def test_info_rejects_bad_link_with_400(client, monkeypatch):
    def reject(url):
        raise BadLink("Unsupported URL")

    monkeypatch.setattr(main, "check_url", reject)

    response = client.post("/api/info", json={"url": "file:///etc/passwd"})

    assert response.status_code == 400
    assert response.json() == {"detail": "Unsupported URL", "code": "bad_link"}


def test_download_streams_file_and_cleans_up(client, monkeypatch):
    seen: list[Path] = []
    monkeypatch.setattr(main, "fetch", saving_fetch("قطة 🐱.mp4", seen))

    # 1) Download a video with a non-ASCII title
    response = client.get("/api/download", params={"url": LINK, "kind": "video", "height": 720})

    # 2) File arrives with a UTF-8 filename and the temp folder is gone
    assert response.status_code == 200
    assert response.content == b"video-bytes"
    assert "filename*=utf-8''" in response.headers["content-disposition"].lower()
    assert not seen[0].exists()


def test_download_too_large_returns_413_and_cleans_up(client, monkeypatch):
    seen: list[Path] = []

    def too_large(url, kind, height, workdir):
        seen.append(workdir)
        raise TooLarge("The file is over the 2 GB limit")

    monkeypatch.setattr(main, "fetch", too_large)

    response = client.get("/api/download", params={"url": LINK})

    assert response.status_code == 413
    assert response.json()["code"] == "too_large"
    assert not seen[0].exists()


def test_download_rejects_unknown_kind(client):
    response = client.get("/api/download", params={"url": LINK, "kind": "exe"})

    assert response.status_code == 422


def test_download_rate_limits_after_ten_per_minute(client, monkeypatch):
    monkeypatch.setattr(main, "fetch", saving_fetch("a.mp4", []))

    # 1) Use up the per-minute allowance
    codes = [client.get("/api/download", params={"url": LINK}).status_code for _ in range(11)]

    # 2) The eleventh request is refused
    assert codes[:10] == [200] * 10
    assert codes[10] == 429


def test_rate_limited_response_carries_code(client, monkeypatch):
    monkeypatch.setattr(main, "info_limiter", RateLimiter(limit=0, window=60))

    response = client.post("/api/info", json={"url": LINK})

    assert response.status_code == 429
    assert response.json()["code"] == "rate_limited"


def test_home_page_is_served(client):
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


def test_download_sets_done_cookie_for_token(client, monkeypatch):
    monkeypatch.setattr(main, "fetch", saving_fetch("a.mp4", []))

    response = client.get("/api/download", params={"url": LINK, "token": "abc123"})

    assert response.cookies.get("dl") == "abc123"


def test_download_rejects_malformed_token(client):
    response = client.get("/api/download", params={"url": LINK, "token": "<script>"})

    assert response.status_code == 422


def test_locale_reports_cloudflare_country(client):
    response = client.get("/api/locale", headers={"CF-IPCountry": "SA"})

    assert response.json() == {"country": "SA"}


def test_locale_ignores_missing_or_unknown_country(client):
    assert client.get("/api/locale").json() == {"country": None}
    assert client.get("/api/locale", headers={"CF-IPCountry": "XX"}).json() == {"country": None}
    assert client.get("/api/locale", headers={"CF-IPCountry": "<b>"}).json() == {"country": None}


def test_download_returns_busy_when_all_slots_are_taken(client, monkeypatch):
    full = threading.BoundedSemaphore(1)
    full.acquire()
    monkeypatch.setattr(main, "download_slots", full)

    response = client.get("/api/download", params={"url": LINK})

    assert response.status_code == 503
    assert response.json()["code"] == "busy"


def test_download_allows_one_active_download_per_client(client, monkeypatch):
    monkeypatch.setattr(main, "active_clients", {"testclient"})

    response = client.get("/api/download", params={"url": LINK})

    assert response.status_code == 429
    assert response.json()["code"] == "one_at_a_time"


def test_download_frees_slot_and_client_after_finishing(client, monkeypatch):
    monkeypatch.setattr(main, "fetch", saving_fetch("a.mp4", []))
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(main, "download_slots", slots)

    # 1) Download twice in a row from one client with one slot
    first = client.get("/api/download", params={"url": LINK})
    second = client.get("/api/download", params={"url": LINK})

    # 2) Both succeed because the slot and client lock were released
    assert (first.status_code, second.status_code) == (200, 200)
    assert main.active_clients == set()


def test_trusted_proxy_uses_rightmost_forwarded_address(client, monkeypatch):
    monkeypatch.setattr(main, "TRUST_PROXY", True)
    monkeypatch.setattr(main, "info_limiter", RateLimiter(limit=1, window=60))

    # 1) Same real client spoofs different leftmost addresses
    first = client.post("/api/info", json={"url": LINK}, headers={"X-Forwarded-For": "1.1.1.1, 9.9.9.9"})
    second = client.post("/api/info", json={"url": LINK}, headers={"X-Forwarded-For": "2.2.2.2, 9.9.9.9"})

    # 2) The proxy-added address is what gets limited
    assert (first.status_code, second.status_code) == (200, 429)


def test_clean_stale_workdirs_removes_leftovers():
    leftover = Path(tempfile.mkdtemp(prefix="savelink-"))

    main.clean_stale_workdirs()

    assert not leftover.exists()
